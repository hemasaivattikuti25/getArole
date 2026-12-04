"""AI Screening, 5D Evaluation, Bulk Resume Screener, and Drafter-Reviewer Tailoring Endpoints."""
import asyncio
import json
import logging
import os
import random
import tempfile
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from core.rate_limit import enforce_ai_rate_limit
from domain.evaluation import ApiResponse, CandidateScreeningReport
from infrastructure.llm.nvidia_nim_client import NvidiaNimGateway, get_llm_service
from services.ai_evaluation_service import EvaluationService

logger = logging.getLogger("sre.screening")
router = APIRouter(tags=["AI Screening & Tailoring"])
v1_screener_router = APIRouter(prefix="/screener", tags=["Recruiter Smart Screener"])
v1_screening_router = APIRouter(prefix="/screening", tags=["AI Screening & Tailoring"])

MAX_BATCH_FILES = 50
MAX_FILE_BYTES = 10 * 1024 * 1024


class BulletEnhanceRequest(BaseModel):
    bullet: str
    context: str = ""
    target_role: str = ""
    custom_instruction: str = ""


class SuggestSkillsRequest(BaseModel):
    target_role: str = ""
    current_skills: str = ""
    experience_context: str = ""
    custom_instruction: str = ""


class GenerateSummaryRequest(BaseModel):
    style: str = "technical"
    candidate_name: str = "Candidate"
    target_role: str = ""
    experience_context: str = ""
    skills_context: str = ""
    custom_instruction: str = ""


class TailorResumeRequest(BaseModel):
    job_description: str
    resume_data: Dict[str, Any] = {}
    custom_instruction: str = ""


class ArchitectResumeRequest(BaseModel):
    target_role: str = "Software Engineer"
    tech_stack: str = ""
    level: str = "mid"
    career_notes: str = ""
    current_resume: Dict[str, Any] = {}


class DeepEvaluateRequest(BaseModel):
    resume_text: str
    job_title: str = "Software Engineer"
    company: str = "Target Company"
    job_description: str = ""
    workplace_preference: Optional[str] = None
    location_preference: Optional[str] = None


class DrafterReviewerTailorRequest(BaseModel):
    resume_text: str
    job_title: str
    company: str
    job_description: str
    custom_instruction: str = ""


class PolishCoverLetterRequest(BaseModel):
    action: str = "concise"
    current_text: str
    company_name: str = ""
    role_title: str = ""
    custom_instruction: str = ""


class CoverLetterRequest(BaseModel):
    company_name: str
    role_title: str
    job_description: str = ""
    candidate_summary: str = ""
    candidate_name: str = "Candidate"
    candidate_email: str = ""
    candidate_phone: str = ""
    candidate_experience: str = ""
    candidate_skills: str = ""
    custom_instruction: str = ""


async def _run_batch_screening(job_description: str, files: List[UploadFile]) -> ApiResponse:
    if not files:
        raise HTTPException(status_code=400, detail="Please upload at least one resume PDF.")
    if len(files) > MAX_BATCH_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"Batch upload limit exceeded: maximum {MAX_BATCH_FILES} resumes allowed per request.",
        )

    temp_files: List[str] = []
    try:
        pdf_tuples = []
        temp_dir = tempfile.gettempdir()
        for file in files:
            safe_filename = os.path.basename(file.filename or f"resume_{uuid.uuid4().hex[:8]}.pdf")
            if not safe_filename.lower().endswith(".pdf"):
                raise HTTPException(
                    status_code=400,
                    detail=f"Unsupported file '{safe_filename}': bulk screener accepts .pdf resumes only.",
                )
            payload = await file.read(MAX_FILE_BYTES + 1)
            if len(payload) > MAX_FILE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"File '{safe_filename}' exceeds the 10MB per-file size limit.",
                )
            temp_path = os.path.join(temp_dir, f"enterprise_screen_{uuid.uuid4().hex[:8]}_{safe_filename}")
            with open(temp_path, "wb") as buffer:
                buffer.write(payload)
            temp_files.append(temp_path)
            pdf_tuples.append((temp_path, safe_filename))

        reports: List[CandidateScreeningReport] = await asyncio.to_thread(
            EvaluationService.screen_bulk_resumes,
            pdf_tuples=pdf_tuples,
            job_description=job_description,
        )
        shortlisted = sum(1 for r in reports if "Shortlisted" in r.verdict)

        return ApiResponse(
            success=True,
            message=f"Successfully screened {len(reports)} candidate(s)",
            data={
                "total_screened": len(reports),
                "shortlisted_count": shortlisted,
                "leaderboard": [r.model_dump() for r in reports],
            },
        )
    finally:
        for path in temp_files:
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception as exc:
                    logger.debug(f"Failed to remove temp file {path}: {exc}")


@v1_screener_router.post("/screen", response_model=ApiResponse)
@v1_screening_router.post("/batch", response_model=ApiResponse)
async def screen_resumes(
    request: Request,
    job_description: str = Form(..., description="Target Job Description text"),
    files: List[UploadFile] = File(..., description="1 to 50 Candidate Resume PDFs"),
):
    enforce_ai_rate_limit(request, max_requests=10, window_seconds=60.0)
    return await _run_batch_screening(job_description, files)


@router.post("/api/enhance-bullet")
async def enhance_bullet(req: BulletEnhanceRequest, request: Request):
    enforce_ai_rate_limit(request, max_requests=25, window_seconds=60.0)
    bullet = req.bullet.strip()
    context = req.context.strip()
    custom_inst = req.custom_instruction.strip()

    s = bullet[0].upper() + bullet[1:] if bullet else ""
    weak_starts = [
        "worked on", "helped with", "assisted in",
        "responsible for", "was involved in", "did", "made",
    ]
    strong_starts = [
        "Engineered", "Architected", "Delivered", "Built",
        "Designed", "Optimized", "Spearheaded",
    ]
    for weak in weak_starts:
        if s.lower().startswith(weak):
            s = random.choice(strong_starts) + " " + s[len(weak):].lstrip()
            break

    action_bullet = s.rstrip(".")
    if action_bullet and not any(action_bullet.lower().startswith(v.lower()) for v in strong_starts):
        tail = action_bullet[0].lower() + action_bullet[1:] if len(action_bullet) > 1 else action_bullet
        action_bullet = f"Delivered {tail}"

    user_addition = f" — focusing on {custom_inst}" if custom_inst else ""
    star_fallback = f"{action_bullet}{user_addition}, improving delivery efficiency and operational reliability."
    tech_fallback = f"Engineered robust solution for {bullet.lower().rstrip('.')}, ensuring high reliability and maintainable architecture."
    concise_fallback = f"{action_bullet} adhering to modern production standards."

    try:
        llm = get_llm_service()
        user_guidance = (
            f"\nUSER'S PERSONALIZED INSTRUCTION / SPECIFIC DIRECTION: {custom_inst}\n"
            "Strictly adhere to this custom instruction across all 3 variations."
            if custom_inst
            else ""
        )
        prompt = f"""You are a principal engineer and executive resume coach. Provide 3 distinct rewritten variations for the following resume bullet point in STAR format.
Context: {context}
Original bullet: {bullet}
Target Role: {req.target_role or "Software Engineer / Technical Role"}{user_guidance}

Return JSON with exact keys:
{{
  "star": "STAR format with strong action verb and quantified outcome (max 22 words)",
  "technical": "High technical depth emphasizing architecture, scale or reliability (max 22 words)",
  "concise": "Crisp, direct executive ATS statement (max 18 words)"
}}"""
        resp_text = await llm.generate_text(prompt, max_tokens=300)
        parsed = NvidiaNimGateway.extract_json_payload(resp_text)
        if parsed and isinstance(parsed, dict):
            return JSONResponse(
                content={
                    "enhanced": parsed.get("star", star_fallback),
                    "star": parsed.get("star", star_fallback),
                    "technical": parsed.get("technical", tech_fallback),
                    "concise": parsed.get("concise", concise_fallback),
                    "original": bullet,
                },
                headers={"X-AI-Engine": "nvidia-nim"},
            )
        enhanced = resp_text.strip().lstrip("•-–—").strip()
        return JSONResponse(
            content={
                "enhanced": enhanced or star_fallback,
                "star": enhanced or star_fallback,
                "technical": tech_fallback,
                "concise": concise_fallback,
                "original": bullet,
            },
            headers={"X-AI-Engine": "fallback-heuristics"},
        )
    except Exception as exc:
        logger.debug(f"[BulletEnhancer] LLM fallback: {exc}")
        return JSONResponse(
            content={
                "enhanced": star_fallback,
                "star": star_fallback,
                "technical": tech_fallback,
                "concise": concise_fallback,
                "original": bullet,
            },
            headers={"X-AI-Engine": "fallback-heuristics"},
        )


@router.post("/api/ai/suggest-skills")
async def suggest_skills_api(req: SuggestSkillsRequest, request: Request) -> Dict[str, Any]:
    enforce_ai_rate_limit(request, max_requests=25, window_seconds=60.0)
    role = req.target_role.strip() or "Software Engineer"
    curr = req.current_skills.lower()

    domain_knowledge = {
        "Languages & Core": ["Python", "TypeScript", "JavaScript", "Go", "Java", "C++", "Rust", "SQL"],
        "Frameworks & Backend": ["FastAPI", "Node.js", "Django", "React", "Next.js", "Express.js", "Spring Boot"],
        "Cloud, DevOps & Data": ["Docker", "Kubernetes", "AWS", "PostgreSQL", "Redis", "Kafka", "CI/CD (GitHub Actions)", "GraphQL"],
        "System Design & AI": ["Microservices Architecture", "RESTful API Design", "Distributed Systems", "LLM Integration", "Vector Databases (Pinecone/Milvus)"],
    }
    missing_suggestions = [
        {"category": cat, "skills": ", ".join([s for s in skills if s.lower() not in curr][:4])}
        for cat, skills in domain_knowledge.items()
        if any(s.lower() not in curr for s in skills)
    ]

    try:
        llm = get_llm_service()
        user_guidance = f"\nCandidate Focus / Custom Instruction: {req.custom_instruction}" if req.custom_instruction else ""
        prompt = f"""You are a senior tech recruiter. For a candidate targeting the role of '{role}', suggest missing modern industry skills.
Candidate Current Skills: {req.current_skills}{user_guidance}
Return a JSON array of objects with keys 'category' and 'skills' (comma-separated string of 3-5 top skills)."""
        resp_text = await llm.generate_text(prompt, max_tokens=300)
        parsed = NvidiaNimGateway.extract_json_payload(resp_text)
        if parsed and isinstance(parsed, list):
            return {"suggestions": parsed, "target_role": role}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"[SuggestSkills] LLM Fallback: {exc}")

    return {"suggestions": missing_suggestions, "target_role": role}


@router.post("/api/ai/generate-summary")
async def generate_summary_api(req: GenerateSummaryRequest, request: Request) -> Dict[str, Any]:
    enforce_ai_rate_limit(request, max_requests=25, window_seconds=60.0)
    role = req.target_role.strip() or "Software Engineer"
    skills = req.skills_context or "Software Engineering, Problem Solving, System Design"
    lead_skill = skills.split(";")[0] if ";" in skills else "modern architecture"

    fallbacks = {
        "technical": f"Backend & Systems Engineer with strong foundation in {lead_skill}. Experienced in designing resilient APIs, optimizing system throughput, and delivering high-impact production features.",
        "fresher": f"Ambitious Computer Science graduate with hands-on project experience in {lead_skill}. Demonstrated problem solver with solid foundational knowledge in algorithms and modern development workflows.",
        "leadership": f"Senior Engineering Lead with proven track record of scaling high-availability systems and mentoring engineering teams. Deep expertise in {lead_skill} and architectural excellence.",
        "general": f"Results-driven Software Engineer with extensive experience in {lead_skill}. Passionate about building robust, user-centric applications and executing end-to-end technical solutions.",
    }
    selected_fallback = fallbacks.get(req.style, fallbacks["technical"])
    if req.custom_instruction:
        selected_fallback = f"{selected_fallback} Specifically focused on {req.custom_instruction}."

    try:
        llm = get_llm_service()
        user_guidance = (
            f"\nUSER'S PERSONALIZED INSTRUCTION & FOCUS:\n{req.custom_instruction}\nDeeply incorporate this instruction into both summary options."
            if req.custom_instruction
            else ""
        )
        prompt = f"""You are an executive resume strategist. Write 2 crisp, personalized executive resume summary statements (each 2-3 sentences, 40-55 words) for {req.candidate_name}.
Tone style: {req.style}
Target Role: {role}
Skills: {req.skills_context}
Experience context: {req.experience_context}{user_guidance}

Return JSON:
{{
  "option_1": "First compelling tailored summary...",
  "option_2": "Second alternative tailored summary..."
}}"""
        resp_text = await llm.generate_text(prompt, max_tokens=350)
        parsed = NvidiaNimGateway.extract_json_payload(resp_text)
        if parsed and isinstance(parsed, dict):
            return {
                "summaries": [parsed.get("option_1", selected_fallback), parsed.get("option_2", fallbacks["general"])],
                "style": req.style,
            }
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"[GenerateSummary] LLM Fallback: {exc}")

    return {"summaries": [selected_fallback, fallbacks["general"]], "style": req.style}


@router.post("/api/ai/tailor-resume")
async def tailor_resume_api(req: TailorResumeRequest, request: Request) -> Dict[str, Any]:
    enforce_ai_rate_limit(request, max_requests=25, window_seconds=60.0)
    jd = req.job_description.lower()
    resume_text = json.dumps(req.resume_data)

    try:
        llm = get_llm_service()
        eval_result = await llm.a_evaluate_candidate_match(
            resume_text=resume_text,
            job_title="Target Role",
            company="Target Company",
            job_description=jd,
            workplace_preference=req.custom_instruction,
        )
        score = min(max(int(eval_result.get("score_10", 7.0) * 10), 10), 100)
        return {
            "match_score": score,
            "matched_keywords": eval_result.get("strengths", []),
            "missing_keywords": eval_result.get("missing_skills", []),
            "tailored_summary": eval_result.get("justification", ""),
            "bullet_suggestions": eval_result.get("improvement_roadmap", []),
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.debug(f"[TailorResume] LLM fallback: {exc}")

    return {
        "match_score": 75,
        "matched_keywords": ["Experience"],
        "missing_keywords": ["Specific Tech Stack"],
        "tailored_summary": "Solid candidate with relevant experience.",
        "bullet_suggestions": [
            "Add specific metrics to your recent role.",
            "Highlight modern frameworks used in production.",
        ],
    }


@router.post("/api/ai/architect-resume")
async def architect_resume_api(req: ArchitectResumeRequest, request: Request) -> Dict[str, Any]:
    """Generates structured ATS resume summary and skill sections with deterministic fallback."""
    enforce_ai_rate_limit(request, max_requests=25, window_seconds=60.0)
    role = req.target_role.strip() or "Software Engineer"
    stack_items = [s.strip() for s in req.tech_stack.split(",") if s.strip()]
    top_stack = ", ".join(stack_items[:4]) or "modern backend and cloud systems"
    level_label = "Motivated graduate" if req.level.lower() in {"fresher", "entry", "junior"} else f"Results-driven {role}"

    fallback_summary = (
        f"{level_label} specializing in {top_stack}. Proven track record architecting reliable services, "
        "improving latency and developer velocity, and shipping production-grade software."
    )
    if req.career_notes.strip():
        fallback_summary = f"{fallback_summary} Focus: {req.career_notes.strip()[:160]}."

    fallback_resume: Dict[str, Any] = {
        "summary": {"text": fallback_summary},
        "skills": (
            [{"label": "Core Stack", "items": ", ".join(stack_items)}]
            if stack_items
            else (req.current_resume.get("skills") or [])
        ),
    }

    try:
        llm = get_llm_service()
        prompt = (
            f"You are an executive ATS resume architect. Generate a crisp summary and categorized skills "
            f"for a {req.level} '{role}' with stack '{req.tech_stack}'. Notes: {req.career_notes[:400]}\n"
            'Return ONLY valid JSON: {"summary": {"text": "..."}, "skills": [{"label": "Core Stack", "items": "..."}]}'
        )
        resp_text = await llm.generate_text(prompt, max_tokens=450)
        parsed = NvidiaNimGateway.extract_json_payload(resp_text)
        if parsed and isinstance(parsed, dict) and parsed.get("summary"):
            return {"resume": parsed, "engine": "nvidia-nim"}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"[ArchitectResume] LLM fallback: {exc}")

    return {"resume": fallback_resume, "engine": "fallback"}


@router.post("/api/ai/deep-evaluate")
@v1_screening_router.post("/evaluate")
async def deep_evaluate_candidate_api(req: DeepEvaluateRequest, request: Request) -> Dict[str, Any]:
    enforce_ai_rate_limit(request, max_requests=25, window_seconds=60.0)
    return await get_llm_service().a_evaluate_candidate_match(
        resume_text=req.resume_text,
        job_title=req.job_title,
        company=req.company,
        job_description=req.job_description,
        workplace_preference=req.workplace_preference,
        location_preference=req.location_preference,
    )


@router.post("/api/ai/tailor-application-drafter-reviewer")
@v1_screening_router.post("/tailor")
async def tailor_application_drafter_reviewer_api(
    req: DrafterReviewerTailorRequest,
    request: Request,
) -> Dict[str, Any]:
    enforce_ai_rate_limit(request, max_requests=25, window_seconds=60.0)
    return await get_llm_service().a_generate_tailored_application_dual_pass(
        resume_text=req.resume_text,
        job_title=req.job_title,
        company=req.company,
        job_description=req.job_description,
        custom_instruction=req.custom_instruction,
    )


@router.post("/api/ai/polish-cover-letter")
async def polish_cover_letter_api(req: PolishCoverLetterRequest, request: Request) -> Dict[str, Any]:
    enforce_ai_rate_limit(request, max_requests=25, window_seconds=60.0)
    text = req.current_text.strip()
    if not text:
        return {"polished_text": text, "message": "No text provided"}

    actions_prompt = {
        "concise": "Make this cover letter more concise, punchy, and eliminate any filler phrases while keeping all key impact points.",
        "technical": "Infuse deeper technical precision, metrics, and engineering rigor into this cover letter.",
        "executive": "Elevate the tone to be highly confident, polished, and executive-level.",
        "fix_grammar": "Perfect all grammar, syntax, flow, and professional phrasing without altering core message.",
    }
    instruction = req.custom_instruction.strip() or actions_prompt.get(req.action, actions_prompt["concise"])

    try:
        prompt = f"""You are a master cover letter editor and career strategist.
TASK / EDITING INSTRUCTION: {instruction}
Company: {req.company_name}
Role: {req.role_title}
Current Letter:
{text}

Return ONLY the polished letter text, maintaining complete professional structure."""
        resp_text = await get_llm_service().generate_text(prompt, max_tokens=750)
        return {"polished_text": resp_text.strip(), "action": req.action}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"[PolishCoverLetter] LLM Error: {exc}")
        raise HTTPException(status_code=500, detail="AI cover letter polish failed.")


def _build_cover_letter_prompt(req: CoverLetterRequest) -> str:
    user_guidance = (
        f"\nSPECIFIC USER INSTRUCTIONS & TALKING POINTS:\n{req.custom_instruction}\n"
        "Ensure the candidate's custom instructions and specific personal talking points are seamlessly woven into the letter body.\n"
        if req.custom_instruction
        else ""
    )
    return f"""You are an elite career strategist and executive recruiter. Write a compelling, tailored, high-signal 3-paragraph Cover Letter for {req.candidate_name} applying for the {req.role_title} position at {req.company_name}.

CANDIDATE DOSSIER:
Name: {req.candidate_name}
Summary / Background: {req.candidate_summary or "Experienced professional with proven track record in executing high-impact technical initiatives, building reliable solutions, and driving team success."}
Skills & Competencies: {req.candidate_skills or "System architecture, modern engineering practices, problem solving, cross-functional collaboration"}
Key Experience Context: {req.candidate_experience[:700] if req.candidate_experience else "Hands-on delivery in production environments, measurable performance improvements, and end-to-end project execution."}

TARGET SPECIFICATION:
Company: {req.company_name}
Role Title: {req.role_title}
Job Requirements / Description: {req.job_description[:1000] if req.job_description else "Looking for a high-performing professional to drive key projects and contribute to team goals."}{user_guidance}

Letter Structure:
- Salutation: Dear {req.company_name} Hiring Team, (or Dear Hiring Manager,)
- Paragraph 1 (Opening): Express enthusiasm for {req.company_name} and applying for {req.role_title}, highlighting overarching value proposition.
- Paragraph 2 (Evidence & Alignment): Connect candidate's specific background, skills, and past accomplishments directly to the technical/business needs of {req.company_name}. If user provided custom talking points, highlight them here.
- Paragraph 3 (Closing & Call to Action): Reiterate commitment, culture alignment, and polite call to action for an interview.
- Sign-off: Sincerely,
{req.candidate_name}

Tone: Authentic, highly personalized, persuasive, crisp, tailored to the specific role and company. Zero filler. Return ONLY the letter text."""


@router.post("/api/generate-cover-letter")
async def generate_cover_letter_api(req: CoverLetterRequest, request: Request):
    enforce_ai_rate_limit(request, max_requests=25, window_seconds=60.0)
    llm = get_llm_service()
    prompt = _build_cover_letter_prompt(req)

    try:
        async def event_generator():
            yield ": ping\n\n"
            try:
                stream_gen = llm.a_stream_chat(
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.3,
                    max_tokens=700,
                )
                async for chunk in stream_gen:
                    yield f"data: {json.dumps({'content': chunk})}\n\n"
                yield "data: [DONE]\n\n"
            except Exception as exc:
                logger.warning(f"[CoverLetter Streaming] Error: {exc}")
                yield f"data: {json.dumps({'error': 'AI generation failed'})}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    except Exception as exc:
        logger.warning(f"[CoverLetter Setup] Error: {exc}")
        raise HTTPException(status_code=500, detail="AI cover letter generation failed.")
