import os
import re
import json
import logging
import math
import concurrent.futures
import httpx
import asyncio
from typing import Dict, Any, Optional, List
from dotenv import load_dotenv
from core.resilience import AsyncCircuitBreaker
from core.telemetry import LLM_FALLBACK_TOTAL

logger = logging.getLogger("sre.llm")

load_dotenv()

llm_breaker = AsyncCircuitBreaker("nvidia_nim", fail_max=5, reset_timeout=20.0)


def _parse_clamped_score(
    val: Any,
    default: float,
    min_val: float = 0.0,
    max_val: float = 10.0,
) -> float:
    """Safely parses an LLM score and clamps it to [min_val, max_val]."""
    try:
        parsed = float(val)
        if not math.isfinite(parsed):
            raise ValueError("Non-finite score")
    except (TypeError, ValueError):
        parsed = float(default)
        if not math.isfinite(parsed):
            parsed = min_val
    return round(max(min_val, min(max_val, parsed)), 1)

class NvidiaLLMService:
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None
    ):
        self.api_key = api_key or os.getenv("NVIDIA_NIM_API_KEY", "")
        self.model = model or os.getenv("NVIDIA_MODEL", "meta/llama-3.1-70b-instruct")
        self.base_url = (base_url or os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")).rstrip("/")

    async def a_call_chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 800,
        timeout_secs: Optional[float] = None
    ) -> str:
        # Check circuit state
        if llm_breaker.is_open:
            LLM_FALLBACK_TOTAL.labels(reason="circuit_open").inc()
            return ""

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens
        }
        read_timeout = timeout_secs if timeout_secs is not None else 25.0
        timeout_cfg = httpx.Timeout(connect=5.0, read=read_timeout, write=5.0, pool=5.0)
        try:
            async with httpx.AsyncClient(timeout=timeout_cfg) as client:
                resp = await client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
                await llm_breaker.record_success()
                return data["choices"][0]["message"]["content"].strip()
        except httpx.HTTPStatusError as e:
            await llm_breaker.record_failure(e)
            status_code = str(e.response.status_code)
            LLM_FALLBACK_TOTAL.labels(reason=f"http_{status_code}").inc()
            return ""
        except Exception as e:
            await llm_breaker.record_failure(e)
            error_name = type(e).__name__
            LLM_FALLBACK_TOTAL.labels(reason=error_name).inc()
            return ""

    async def a_stream_chat(self, messages: List[Dict[str, str]], temperature: float = 0.2, max_tokens: int = 800):
        if llm_breaker.is_open:
            LLM_FALLBACK_TOTAL.labels(reason="circuit_open").inc()
            raise RuntimeError("NVIDIA NIM circuit breaker is open")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True
        }
        timeout_cfg = httpx.Timeout(connect=5.0, read=30.0, write=5.0, pool=5.0)
        try:
            async with httpx.AsyncClient(timeout=timeout_cfg) as client:
                async with client.stream("POST", f"{self.base_url}/chat/completions", headers=headers, json=payload) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if line.startswith("data: ") and line != "data: [DONE]":
                            try:
                                data = json.loads(line[6:])
                                content = data["choices"][0]["delta"].get("content")
                                if content:
                                    yield content
                            except Exception as exc:
                                logger.debug(f"[LLMStream] Skipping non-JSON chunk line: {exc}")
                                continue
            await llm_breaker.record_success()
        except httpx.HTTPStatusError as exc:
            await llm_breaker.record_failure(exc)
            LLM_FALLBACK_TOTAL.labels(reason=f"http_{exc.response.status_code}").inc()
            raise
        except Exception as exc:
            await llm_breaker.record_failure(exc)
            LLM_FALLBACK_TOTAL.labels(reason=type(exc).__name__).inc()
            raise

    def call_chat_sync(self, messages: List[Dict[str, str]], temperature: float = 0.2, max_tokens: int = 800) -> str:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens
        }
        with httpx.Client(timeout=45.0) as client:
            resp = client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"].strip()

    async def a_evaluate_candidate_match(
        self,
        resume_text: str,
        job_title: str,
        company: str,
        job_description: str,
        workplace_preference: Optional[str] = None,
        location_preference: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Async Llama 3.1 70B 5-Dimensional candidate evaluation engine.
        Computes granular per-dimension scores across:
        1. Skills Match (30% weight)
        2. Experience Alignment (25% weight)
        3. Culture & Workplace Fit (15% weight)
        4. Location Synergy (15% weight)
        5. Career Growth Trajectory (15% weight)
        """
        pref_context = ""
        if workplace_preference or location_preference:
            pref_context = f"\nCANDIDATE PREFERENCES: Workplace: {workplace_preference or 'Any'}, Location: {location_preference or 'Flexible'}"

        prompt = f"""You are an elite technical recruiter and AI talent screener for getArole.
Objectively evaluate this candidate against the job description using a 5-Dimensional Match Matrix.
Be strict, realistic, and insightful.

JOB: {job_title} at {company}
DESCRIPTION:
{job_description[:1200]}

RESUME:
{resume_text[:2000]}{pref_context}

Respond ONLY in valid JSON:
{{
  "verdict": "<Shortlisted | Review | Rejected>",
  "rubric_breakdown": {{
    "skills_match": <float 1.0-10.0 (exact tech stack, tooling, and technical skill overlap)>,
    "experience_alignment": <float 1.0-10.0 (seniority, production experience, leadership, scale)>,
    "culture_workplace_fit": <float 1.0-10.0 (remote/hybrid/onsite synergy, collaboration style)>,
    "location_synergy": <float 1.0-10.0 (geographic proximity, relocation, timezone alignment)>,
    "career_growth": <float 1.0-10.0 (trajectory velocity, growth headroom, upside potential)>
  }},
  "strengths": ["<strength 1>", "<strength 2>", "<strength 3>"],
  "missing_skills": ["<missing skill 1>", "<missing skill 2>"],
  "improvement_roadmap": [
    "<Actionable step 1 to bridge skill or experience gaps for this exact role>",
    "<Actionable step 2 to improve interview positioning>"
  ],
  "justification": "<2-3 sentence clear recruiter justification explaining the 5D score and verdict>"
}}"""

        last_err = None
        for attempt in range(2):
            try:
                content = await self.a_call_chat(
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.1,
                    max_tokens=850,
                    timeout_secs=45.0
                )
                if not content:
                    raise RuntimeError("Empty response received from LLM service (circuit breaker or timeout)")

                parsed = self.extract_json_payload(content)
                if not parsed or not isinstance(parsed, dict):
                    # Search for JSON object within markdown or surrounding text
                    json_match = re.search(r'(\{[\s\S]*\})', content)
                    if json_match:
                        try:
                            parsed = json.loads(json_match.group(1), strict=False)
                        except (json.JSONDecodeError, ValueError) as json_err:
                            logger.debug(f"Regex JSON fallback parse error: {json_err}")
                if not parsed or not isinstance(parsed, dict):
                    raise ValueError(f"Could not parse valid JSON from LLM output: {content[:150]}")
                break
            except Exception as e:
                last_err = e
                if attempt == 0:
                    await asyncio.sleep(1.0)
                    continue
                parsed = None

        try:
            if not parsed or not isinstance(parsed, dict):
                raise last_err or ValueError("Failed to obtain valid LLM evaluation")

            # Calculate deterministic algorithmic baseline for any missing rubric dimensions
            baseline = self._calculate_algorithmic_ats_score(
                resume_text=resume_text,
                job_title=job_title,
                company=company,
                job_description=job_description,
                workplace_preference=workplace_preference,
                location_preference=location_preference
            )
            base_rubric = baseline["rubric_breakdown"]

            rubric = parsed.get("rubric_breakdown") or {}
            if not isinstance(rubric, dict):
                rubric = {}
            skills_val = _parse_clamped_score(rubric.get("skills_match", rubric.get("technical_skills")), base_rubric["skills_match"], 0.0, 10.0)
            exp_val = _parse_clamped_score(rubric.get("experience_alignment", rubric.get("experience_relevance")), base_rubric["experience_alignment"], 0.0, 10.0)
            cult_val = _parse_clamped_score(rubric.get("culture_workplace_fit", rubric.get("domain_knowledge")), base_rubric["culture_workplace_fit"], 0.0, 10.0)
            loc_val = _parse_clamped_score(rubric.get("location_synergy", rubric.get("prerequisites_met")), base_rubric["location_synergy"], 0.0, 10.0)
            growth_val = _parse_clamped_score(rubric.get("career_growth"), base_rubric["career_growth"], 0.0, 10.0)

            # Calibrated 5D weighted composite score
            composite = _parse_clamped_score(
                (0.30 * skills_val) +
                (0.25 * exp_val) +
                (0.15 * cult_val) +
                (0.15 * loc_val) +
                (0.15 * growth_val),
                base_rubric["skills_match"],
                0.0,
                10.0,
            )

            # Ensure backward compatibility keys
            rubric["skills_match"] = skills_val
            rubric["experience_alignment"] = exp_val
            rubric["culture_workplace_fit"] = cult_val
            rubric["location_synergy"] = loc_val
            rubric["career_growth"] = growth_val
            rubric["technical_skills"] = skills_val
            rubric["experience_relevance"] = exp_val
            rubric["domain_knowledge"] = cult_val
            rubric["prerequisites_met"] = loc_val

            parsed["rubric_breakdown"] = rubric
            parsed["composite_score"] = composite
            parsed["score_10"] = composite
            parsed["scoring_method"] = "llm_5d_matrix"
            parsed["improvement_roadmap"] = parsed.get("improvement_roadmap") or baseline.get("improvement_roadmap")
            return parsed

        except Exception as e:
            logger.warning(f"Evaluating resume via algorithmic ATS fallback: {e}")
            return self._calculate_algorithmic_ats_score(
                resume_text=resume_text,
                job_title=job_title,
                company=company,
                job_description=job_description,
                workplace_preference=workplace_preference,
                location_preference=location_preference,
                fallback_reason=str(e)
            )

    def _calculate_algorithmic_ats_score(
        self,
        resume_text: str,
        job_title: str,
        company: str,
        job_description: str,
        workplace_preference: Optional[str] = None,
        location_preference: Optional[str] = None,
        fallback_reason: str = ""
    ) -> Dict[str, Any]:
        """
        Deterministic, algorithmic ATS keyword & lexical matching engine.
        Evaluates candidate match across:
        1. Skills match (Jaccard + tech catalog overlap)
        2. Experience alignment (seniority keyword presence & work history density)
        3. Culture/workplace fit (remote/hybrid preferences vs job posting)
        4. Location synergy (geographic/timezone matching)
        5. Career growth (seniority progression headroom)
        """
        resume_lower = resume_text.lower()
        jd_lower = f"{job_title} {job_description}".lower()

        tech_catalog = [
            "python", "javascript", "typescript", "react", "next.js", "vue", "angular", "node.js", "nodejs",
            "go", "golang", "rust", "java", "kotlin", "scala", "c++", "c#", ".net", "ruby", "rails",
            "fastapi", "django", "flask", "express", "spring", "spring boot", "graphql", "rest api", "grpc",
            "postgresql", "postgres", "mysql", "mongodb", "redis", "elasticsearch", "cassandra", "sqlite",
            "docker", "kubernetes", "k8s", "aws", "gcp", "azure", "terraform", "ansible", "ci/cd",
            "kafka", "rabbitmq", "sqs", "distributed systems", "microservices", "system design",
            "pytorch", "tensorflow", "machine learning", "deep learning", "llm", "nlp", "rag", "langchain",
            "linux", "git", "sql", "nosql", "pandas", "numpy", "airflow", "spark"
        ]

        required_skills = [s for s in tech_catalog if re.search(r'\b' + re.escape(s) + r'\b', jd_lower)]
        
        # Fallback to general tokens if no standard tech catalog items were identified
        if not required_skills:
            tokens = set(re.findall(r'[a-z]{3,}', jd_lower))
            common_stopwords = {"and", "the", "for", "with", "this", "that", "from", "have", "will", "your", "team", "role", "work", "join", "help", "build"}
            required_skills = list(tokens - common_stopwords)[:12]

        matched_skills = [s for s in required_skills if re.search(r'\b' + re.escape(s) + r'\b', resume_lower)]
        missing_skills = [s for s in required_skills if s not in matched_skills]

        # Calculate skills match (scale 2.5 - 9.8)
        match_ratio = len(matched_skills) / max(len(required_skills), 1)
        skills_match = round(min(9.8, max(2.5, 2.5 + (match_ratio * 7.0))), 1)

        # Experience alignment based on seniority markers and resume depth
        seniority_levels = ["intern", "junior", "associate", "mid", "senior", "staff", "principal", "lead", "architect", "director", "vp"]
        jd_levels = [lvl for lvl in seniority_levels if re.search(r'\b' + lvl + r'\b', jd_lower)]
        resume_levels = [lvl for lvl in seniority_levels if re.search(r'\b' + lvl + r'\b', resume_lower)]
        
        exp_score = 6.0
        if len(resume_text) > 1200:
            exp_score += 1.0
        if len(resume_text) > 2500:
            exp_score += 0.5
        
        if jd_levels and resume_levels:
            max_jd_rank = max(seniority_levels.index(lvl) for lvl in jd_levels)
            max_cand_rank = max(seniority_levels.index(lvl) for lvl in resume_levels)
            if max_cand_rank >= max_jd_rank:
                exp_score += 1.5
            elif max_cand_rank == max_jd_rank - 1:
                exp_score += 0.5
            else:
                exp_score -= 1.0
        elif resume_levels:
            exp_score += 1.0
        experience_alignment = round(min(9.5, max(3.0, exp_score)), 1)

        # Culture & Workplace Fit
        culture_score = 7.5
        wp_pref = (workplace_preference or "").lower().strip()
        if wp_pref:
            if "remote" in wp_pref:
                if "remote" in jd_lower:
                    culture_score = 9.0
                elif "onsite" in jd_lower or "on-site" in jd_lower:
                    culture_score = 5.0
            elif "hybrid" in wp_pref:
                if "hybrid" in jd_lower or "remote" in jd_lower:
                    culture_score = 8.5
            elif "onsite" in wp_pref or "on-site" in wp_pref:
                if "onsite" in jd_lower or "on-site" in jd_lower:
                    culture_score = 8.5
        culture_workplace_fit = culture_score

        # Location Synergy
        loc_pref = (location_preference or "").lower().strip()
        loc_score = 7.5
        if loc_pref:
            if loc_pref in jd_lower or "remote" in jd_lower:
                loc_score = 9.0
            else:
                loc_score = 6.0
        location_synergy = loc_score

        # Career Growth
        growth_score = 7.5
        if skills_match >= 8.0:
            growth_score = 8.0
        elif skills_match <= 4.5:
            growth_score = 6.0
        career_growth = growth_score

        # Calibrated 5D composite score
        composite = round(
            (0.30 * skills_match) +
            (0.25 * experience_alignment) +
            (0.15 * culture_workplace_fit) +
            (0.15 * location_synergy) +
            (0.15 * career_growth),
            1
        )

        verdict = "Review"
        if composite >= 7.8 and skills_match >= 7.0:
            verdict = "Shortlisted"
        elif composite < 5.5:
            verdict = "Rejected"

        strengths = [
            f"Demonstrated proficiency in {s.title()}" for s in matched_skills[:3]
        ] if matched_skills else ["Broad foundational domain exposure", "Transferable engineering practices"]

        missing_list = [s.title() for s in missing_skills[:4]] if missing_skills else ["Specialized domain tooling"]

        roadmap = []
        if missing_skills:
            roadmap.append(f"Incorporate targeted evidence of {', '.join(missing_list[:2])} in recent project bullets")
        roadmap.append("Include quantified engineering metrics (latency, cost, uptime, throughput)")

        justification = (
            f"ATS Lexical Analysis: Candidate matched {len(matched_skills)}/{len(required_skills)} key technical competencies "
            f"({', '.join(matched_skills[:3]) or 'foundational'}). Experience alignment scored {experience_alignment}/10.0."
        )
        if fallback_reason:
            justification += f" (Evaluated via Algorithmic ATS Engine: {fallback_reason[:45]})"

        rubric = {
            "skills_match": skills_match,
            "experience_alignment": experience_alignment,
            "culture_workplace_fit": culture_workplace_fit,
            "location_synergy": location_synergy,
            "career_growth": career_growth,
            "technical_skills": skills_match,
            "experience_relevance": experience_alignment,
            "domain_knowledge": culture_workplace_fit,
            "prerequisites_met": location_synergy
        }

        return {
            "score_10": composite,
            "composite_score": composite,
            "verdict": verdict,
            "rubric_breakdown": rubric,
            "strengths": strengths,
            "missing_skills": missing_list,
            "improvement_roadmap": roadmap,
            "justification": justification,
            "scoring_method": "algorithmic_ats_fallback"
        }

    async def a_generate_tailored_application_dual_pass(
        self,
        resume_text: str,
        job_title: str,
        company: str,
        job_description: str,
        custom_instruction: str = ""
    ) -> Dict[str, Any]:
        """
        Two-Pass Drafter-Reviewer Pattern for application tailoring:
        - Pass 1 (Drafter): Creates candidate-tailored ATS highlights and high-signal cover letter.
        - Pass 2 (Reviewer): Critically audits the draft for vague buzzwords, lack of metrics, and ATS gaps,
                             producing a tightened, higher-conviction final application.
        """
        user_guidance = f"\nUSER GUIDANCE / TALKING POINTS: {custom_instruction}" if custom_instruction else ""

        # ── Pass 1: The Drafter ──
        drafter_prompt = f"""You are an elite career strategist and technical recruiter at getArole.
Generate an initial, tailored application package for the candidate based on their real resume and target job.

TARGET ROLE: {job_title} at {company}
JOB DESCRIPTION:
{job_description[:1200]}

CANDIDATE RESUME:
{resume_text[:2000]}{user_guidance}

Generate:
1. ### 🎯 ATS Optimized Highlights (3-4 bullet points highlighting specific matching skills and quantifiable impact)
2. ### ✉️ High-Impact Cover Letter (3 punchy paragraphs: why {company}, matching technical skills, and ready contribution)

Tone: Professional, confident, specific, no generic buzzwords."""

        draft_v1 = await self.a_call_chat(
            messages=[{"role": "user", "content": drafter_prompt}],
            temperature=0.25,
            max_tokens=850
        )

        if not draft_v1 or "Error" in draft_v1:
            draft_v1 = f"### 🎯 ATS Optimized Highlights\n- Strong background in software engineering aligning with {job_title} at {company}.\n\n### ✉️ High-Impact Cover Letter\nDear {company} Hiring Team,\n\nI am excited to apply for the {job_title} position."

        # ── Pass 2: The Reviewer (Adversarial Critique & Refinement) ──
        reviewer_prompt = f"""You are a strict, top-tier hiring manager and executive ATS screener.
Review this draft application package for a {job_title} role at {company}.

JOB REQUIREMENTS:
{job_description[:1000]}

CANDIDATE'S ORIGINAL RESUME:
{resume_text[:1500]}

INITIAL DRAFT:
{draft_v1}

TASK:
1. Identify any vague claims, missing metrics, weak verbs, or omitted ATS keywords from the job description.
2. Produce a refined, higher-impact version that eliminates fluff, enhances technical specificity, and sharpens conviction.

Respond ONLY in valid JSON:
{{
  "critique_notes": [
    "<Critique 1: e.g. Replaced passive phrases with active outcome-driven metrics>",
    "<Critique 2: e.g. Embedded specific JD keywords for ATS scoring>"
  ],
  "final_refined": "<Complete polished application with ATS Highlights and Cover Letter>"
}}"""

        try:
            review_resp = await self.a_call_chat(
                messages=[{"role": "user", "content": reviewer_prompt}],
                temperature=0.15,
                max_tokens=950
            )
            parsed_review = self.extract_json_payload(review_resp)
            if parsed_review and isinstance(parsed_review, dict) and parsed_review.get("final_refined"):
                return {
                    "draft_v1": draft_v1,
                    "critique_notes": parsed_review.get("critique_notes", ["Refined technical precision and ATS keyword density"]),
                    "final_refined": parsed_review.get("final_refined")
                }
        except Exception as err:
            print(f"[DrafterReviewer Pass 2 Notice] {err}")

        # Fallback to single-pass if Pass 2 encounters parsing issues
        return {
            "draft_v1": draft_v1,
            "critique_notes": ["Direct high-signal ATS alignment generated."],
            "final_refined": draft_v1
        }

    async def a_generate_tailored_application(
        self,
        resume_text: str,
        job_title: str,
        company: str,
        job_description: str
    ) -> str:
        """
        Async Llama 3.1 70B application generation using the Drafter-Reviewer pipeline.
        Returns the final refined application text.
        """
        result = await self.a_generate_tailored_application_dual_pass(
            resume_text=resume_text,
            job_title=job_title,
            company=company,
            job_description=job_description
        )
        return result.get("final_refined") or result.get("draft_v1") or ""

    async def generate_text(self, prompt: str, max_tokens: int = 600) -> str:
        """
        Generic text generation with NVIDIA Llama 3.1 70B.
        """
        return await self.a_call_chat(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=max_tokens
        )

    @staticmethod
    def extract_json_payload(response_text: str) -> Optional[Any]:
        """
        Reliably extracts and parses JSON objects or arrays from markdown code fences
        or raw LLM output strings (DRY Architecture).
        """
        if not response_text or not isinstance(response_text, str):
            return None
        cleaned = response_text.strip()
        
        # Strip markdown fences if present
        if "```json" in cleaned:
            cleaned = cleaned.split("```json")[1].split("```")[0].strip()
        elif "```" in cleaned:
            cleaned = cleaned.split("```")[1].split("```")[0].strip()

        # Direct parse attempt (with strict=False to handle literal newlines/tabs inside JSON strings)
        try:
            return json.loads(cleaned, strict=False)
        except (json.JSONDecodeError, ValueError):
            pass

        # Check for JSON object braces
        start_obj = cleaned.find("{")
        end_obj = cleaned.rfind("}") + 1
        if start_obj != -1 and end_obj > start_obj:
            try:
                return json.loads(cleaned[start_obj:end_obj], strict=False)
            except (json.JSONDecodeError, ValueError):
                pass

        # Check for JSON array brackets
        start_arr = cleaned.find("[")
        end_arr = cleaned.rfind("]") + 1
        if start_arr != -1 and end_arr > start_arr:
            try:
                return json.loads(cleaned[start_arr:end_arr], strict=False)
            except (json.JSONDecodeError, ValueError):
                pass

        return None

    def evaluate_candidate_match(self, *args, **kwargs):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop and loop.is_running():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(lambda: asyncio.run(self.a_evaluate_candidate_match(*args, **kwargs))).result()
        return asyncio.run(self.a_evaluate_candidate_match(*args, **kwargs))

    def generate_tailored_application(self, *args, **kwargs):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop and loop.is_running():
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(lambda: asyncio.run(self.a_generate_tailored_application(*args, **kwargs))).result()
        return asyncio.run(self.a_generate_tailored_application(*args, **kwargs))

# Singleton
_llm_service_instance: Optional[NvidiaLLMService] = None

def get_llm_service() -> NvidiaLLMService:
    global _llm_service_instance
    if _llm_service_instance is None:
        _llm_service_instance = NvidiaLLMService()
    return _llm_service_instance

NvidiaNimGateway = NvidiaLLMService
