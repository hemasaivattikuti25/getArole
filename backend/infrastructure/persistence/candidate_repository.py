"""Candidate, Profile, Preferences, Resume, and CRM persistence repository."""
import asyncio
import json
import logging
from typing import Any, Callable, Coroutine, Dict, List, Optional

from domain.evaluation import CandidateScreeningReport
from infrastructure.persistence.supabase_client import SupabaseClientManager, supabase_client_manager

logger = logging.getLogger("sre.candidate_repository")

_LANG_KEYWORDS = {
    "python", "java", "javascript", "typescript", "go", "golang", "rust", "c++", "c#", "c",
    "kotlin", "swift", "ruby", "php", "scala", "sql", "r", "dart", "bash", "shell", "html", "css",
}
_FW_KEYWORDS = {
    "react", "next.js", "nextjs", "vue", "angular", "svelte", "fastapi", "django", "flask",
    "express", "node.js", "nodejs", "spring", "spring boot", "nest.js", "pytorch", "tensorflow",
    "keras", "scikit-learn", "langchain", "tailwind", "redux", "graphql", "rails",
}
_CLOUD_KEYWORDS = {
    "aws", "gcp", "azure", "docker", "kubernetes", "k8s", "terraform", "postgresql", "postgres",
    "mysql", "mongodb", "redis", "supabase", "sqlite", "elasticsearch", "kafka", "airflow",
    "snowflake", "dynamodb", "pinecone", "qdrant", "pgvector", "milvus", "vercel", "netlify",
}


def _flatten_skills(raw_skills: Any) -> List[str]:
    """Normalizes string, list, or categorized dict skills into a deduplicated flat list."""
    out: List[str] = []
    seen = set()

    def _add(val: str) -> None:
        for part in str(val).split(","):
            cleaned = part.strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                out.append(cleaned)

    items = [raw_skills] if isinstance(raw_skills, dict) else (raw_skills if isinstance(raw_skills, list) else [])
    for entry in items:
        if isinstance(entry, str):
            stripped = entry.strip()
            if stripped.startswith("{"):
                try:
                    entry = json.loads(stripped)
                except (json.JSONDecodeError, ValueError):
                    _add(stripped)
                    continue
            else:
                _add(stripped)
                continue
        if isinstance(entry, dict):
            if "items" in entry:
                _add(entry.get("items") or "")
            else:
                for val in entry.values():
                    if isinstance(val, list):
                        for v in val:
                            _add(str(v))
                    elif isinstance(val, str):
                        _add(val)
    return out


def _categorize_skills(skills_list: List[Any]) -> Dict[str, List[str]]:
    """Splits mixed resume skills into languages, frameworks, cloud, and tools buckets."""
    buckets: Dict[str, List[str]] = {
        "skills_languages": [],
        "skills_frameworks": [],
        "skills_cloud": [],
        "skills_tools": [],
    }
    for skill in _flatten_skills(skills_list):
        low = skill.lower()
        if low in _LANG_KEYWORDS:
            buckets["skills_languages"].append(skill)
        elif low in _FW_KEYWORDS:
            buckets["skills_frameworks"].append(skill)
        elif low in _CLOUD_KEYWORDS:
            buckets["skills_cloud"].append(skill)
        else:
            buckets["skills_tools"].append(skill)
    return buckets


class CandidateRepository:
    """Encapsulates Supabase persistence for candidates, user profiles, preferences, and resumes."""

    def __init__(
        self,
        client_manager: Optional[SupabaseClientManager] = None,
        client_getter: Optional[Callable[[], Coroutine[Any, Any, Any]]] = None,
    ) -> None:
        self._client_manager = client_manager or supabase_client_manager
        self._client_getter = client_getter

    async def _get_client(self) -> Optional[Any]:
        if self._client_getter is not None:
            return await self._client_getter()
        return await self._client_manager.get_async_client()

    async def save_candidate_screening(
        self,
        candidate_name: str,
        resume_text: str,
        job_id: str,
        report: CandidateScreeningReport,
    ) -> bool:
        client = await self._get_client()
        if not client:
            return False
        try:
            cand_res = await client.table("candidates").insert({
                "name": candidate_name,
                "skills": report.extracted_skills,
                "raw_resume_text": resume_text[:5000],
            }).execute()
            cand_id = cand_res.data[0]["id"] if cand_res.data else None

            await client.table("match_evaluations").insert({
                "candidate_id": cand_id,
                "job_id": job_id,
                "fit_score_percent": float(report.score_10 * 10),
                "score_10": float(report.score_10),
                "verdict": report.verdict,
                "rubric_breakdown": {
                    "technical_skills": report.rubric_breakdown.technical_skills,
                    "experience_relevance": report.rubric_breakdown.experience_depth,
                    "prerequisites_met": report.rubric_breakdown.prerequisite_coverage,
                },
                "strengths": report.strengths,
                "missing_skills": report.missing_skills,
                "justification": report.justification,
            }).execute()
            return True
        except Exception as exc:
            logger.warning(f"[Supabase] Screening log error: {exc}")
            return False

    async def upsert_candidate_profile(self, profile_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        client = await self._get_client()
        if not client:
            return None
        try:
            record = {
                "name": profile_data.get("name")
                or f"{profile_data.get('firstName', '')} {profile_data.get('lastName', '')}".strip()
                or "Candidate",
                "email": profile_data.get("email"),
                "skills": profile_data.get("skills") or [],
                "education": str(profile_data.get("education") or ""),
                "raw_resume_text": profile_data.get("raw_resume_text") or "",
            }
            res = await client.table("candidates").insert(record).execute()
            return res.data[0] if res.data else record
        except Exception as exc:
            logger.warning(f"[Supabase] Candidate upsert error: {exc}")
            return None

    async def fetch_all_candidates(self, limit: int = 100) -> List[Dict[str, Any]]:
        client = await self._get_client()
        if not client:
            return []
        try:
            res = (
                await client.table("candidates")
                .select("id, name, email, skills, education, raw_resume_text, created_at")
                .order("created_at", desc=True)
                .limit(limit)
                .execute()
            )
            return res.data or []
        except Exception as exc:
            logger.warning(f"[Supabase] Fetch candidates error: {exc}")
            return []

    async def fetch_candidate(self, cand_id: str) -> Optional[Dict[str, Any]]:
        client = await self._get_client()
        if not client:
            return None
        try:
            res = (
                await client.table("candidates")
                .select("id, name, email, skills, education, raw_resume_text, created_at")
                .eq("id", cand_id)
                .limit(1)
                .execute()
            )
            return res.data[0] if res.data else None
        except Exception as exc:
            logger.warning(f"[Supabase] Fetch candidate error: {exc}")
            return None

    async def save_user_profile(
        self,
        firebase_uid: str,
        profile: Dict[str, Any],
        sync_resume: bool = True,
    ) -> Optional[Dict[str, Any]]:
        client = await self._get_client()
        if not client or not firebase_uid or firebase_uid == "guest_user":
            return None
        try:
            valid_cols = {
                "email", "first", "last", "pref_name", "suffix", "phone", "dob", "loc",
                "add1", "add2", "add3", "zip", "headline", "linkedin_url", "github_url",
                "portfolio_url", "other_url",
            }
            raw_profile = profile.get("profile") if isinstance(profile.get("profile"), dict) else profile
            flat_profile = {k: v for k, v in raw_profile.items() if k not in {"firebase_uid", "id", "uid"}}

            if "name" in flat_profile and ("first" not in flat_profile and "first_name" not in flat_profile):
                parts = str(flat_profile["name"]).strip().split(" ", 1)
                flat_profile["first"] = parts[0]
                if len(parts) > 1:
                    flat_profile["last"] = parts[1]

            if "first_name" in flat_profile and "first" not in flat_profile:
                flat_profile["first"] = flat_profile.pop("first_name")
            if "last_name" in flat_profile and "last" not in flat_profile:
                flat_profile["last"] = flat_profile.pop("last_name")
            if "pref" in flat_profile and "pref_name" not in flat_profile:
                flat_profile["pref_name"] = flat_profile.pop("pref")
            if "location" in flat_profile and "loc" not in flat_profile:
                flat_profile["loc"] = flat_profile.pop("location")
            if "links" in flat_profile and isinstance(flat_profile["links"], dict):
                links = flat_profile.get("links") or {}
                if links.get("linkedin") and "linkedin_url" not in flat_profile:
                    flat_profile["linkedin_url"] = links["linkedin"]
                if links.get("github") and "github_url" not in flat_profile:
                    flat_profile["github_url"] = links["github"]
                if links.get("portfolio") and "portfolio_url" not in flat_profile:
                    flat_profile["portfolio_url"] = links["portfolio"]
                if links.get("other") and "other_url" not in flat_profile:
                    flat_profile["other_url"] = links["other"]

            record = {"firebase_uid": firebase_uid}
            for k, v in flat_profile.items():
                if k in valid_cols and v is not None:
                    record[k] = v

            res = await client.table("user_profiles").upsert(record, on_conflict="firebase_uid").execute()

            if sync_resume and (
                flat_profile.get("skills")
                or flat_profile.get("experience")
                or flat_profile.get("education")
                or flat_profile.get("projects")
            ):
                try:
                    await self.save_user_resume(firebase_uid, flat_profile, sync_profile=False)
                except Exception as r_sync_err:
                    logger.debug(f"[Supabase] Profile to resume sync notice: {r_sync_err}")

            return res.data[0] if res.data else record
        except Exception as exc:
            logger.warning(f"[Supabase] save_user_profile error: {exc}")
            return None

    async def load_user_profile(
        self,
        firebase_uid: str,
        augment_resume: bool = True,
    ) -> Optional[Dict[str, Any]]:
        client = await self._get_client()
        if not client or not firebase_uid or firebase_uid == "guest_user":
            return None
        try:
            cols = (
                "firebase_uid, email, first, last, pref_name, suffix, phone, dob, loc, "
                "add1, add2, add3, zip, headline, linkedin_url, github_url, portfolio_url, other_url, updated_at"
            )
            res = await client.table("user_profiles").select(cols).eq("firebase_uid", firebase_uid).limit(1).execute()
            data = res.data[0] if res.data else {}

            if data:
                if "first" in data and "first_name" not in data:
                    data["first_name"] = data["first"]
                if "last" in data and "last_name" not in data:
                    data["last_name"] = data["last"]
                if "pref_name" in data and "pref" not in data:
                    data["pref"] = data["pref_name"]
                if "first" in data or "last" in data:
                    full_name = f"{data.get('first') or ''} {data.get('last') or ''}".strip()
                    if full_name and "name" not in data:
                        data["name"] = full_name
                if "loc" in data and "location" not in data:
                    data["location"] = data["loc"]
                data["links"] = {
                    "linkedin": data.get("linkedin_url") or "",
                    "github": data.get("github_url") or "",
                    "portfolio": data.get("portfolio_url") or "",
                    "other": data.get("other_url") or "",
                }

            if augment_resume:
                try:
                    resume = await self.load_user_resume(firebase_uid, hydrate_header=False)
                    if resume:
                        if not data:
                            data = {"firebase_uid": firebase_uid}
                        for field in ("name", "email", "phone", "headline"):
                            if not data.get(field) and resume.get(field):
                                data[field] = resume.get(field)
                        parsed_skills = _flatten_skills(resume.get("skills") or [])
                        categorized = _categorize_skills(parsed_skills)
                        data["skills"] = parsed_skills
                        for bucket_key, bucket_vals in categorized.items():
                            if not data.get(bucket_key):
                                data[bucket_key] = bucket_vals
                        data["experience"] = resume.get("experience") or []
                        data["education"] = resume.get("education") or []
                        data["projects"] = resume.get("projects") or []
                        data["summary"] = resume.get("summary") or ""
                        if resume.get("links") and isinstance(resume.get("links"), dict):
                            data["links"] = {**(data.get("links") or {}), **resume.get("links")}
                except Exception as res_err:
                    logger.debug(f"[Supabase] Profile augmentation note: {res_err}")

            return data if data else None
        except Exception as exc:
            logger.warning(f"[Supabase] load_user_profile error: {exc}")
            return None

    async def save_user_preferences(
        self,
        firebase_uid: str,
        prefs: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        client = await self._get_client()
        if not client or not firebase_uid or firebase_uid == "guest_user":
            return None
        try:
            valid_cols = {
                "values", "roles", "locations", "roletype", "rolelevel", "seniority",
                "workplace_type", "compsize", "companySize", "industries", "skills_inc",
                "salary_amt", "salary_curr", "status",
            }
            raw_prefs = prefs.get("preferences") if isinstance(prefs.get("preferences"), dict) else prefs
            flat_prefs = {k: v for k, v in raw_prefs.items() if k not in {"firebase_uid", "id", "uid"}}

            if "role" in flat_prefs and ("roles" not in flat_prefs or not flat_prefs["roles"]):
                flat_prefs["roles"] = (
                    [flat_prefs["role"]] if isinstance(flat_prefs["role"], str) and flat_prefs["role"] else []
                )
            if "specializations" in flat_prefs and ("roles" not in flat_prefs or not flat_prefs["roles"]):
                flat_prefs["roles"] = (
                    flat_prefs["specializations"]
                    if isinstance(flat_prefs["specializations"], list)
                    else [str(flat_prefs["specializations"])]
                )
            if "city" in flat_prefs and ("locations" not in flat_prefs or not flat_prefs["locations"]):
                flat_prefs["locations"] = (
                    [flat_prefs["city"]] if isinstance(flat_prefs["city"], str) and flat_prefs["city"] else []
                )
            if "companySizes" in flat_prefs and "compsize" not in flat_prefs:
                flat_prefs["compsize"] = flat_prefs["companySizes"]
            if "companySize" in flat_prefs and "compsize" not in flat_prefs and flat_prefs["companySize"]:
                flat_prefs["compsize"] = [str(flat_prefs["companySize"])]
            if "workplaceType" in flat_prefs and "workplace_type" not in flat_prefs:
                flat_prefs["workplace_type"] = flat_prefs["workplaceType"]
            if "employmentTypes" in flat_prefs and "roletype" not in flat_prefs:
                flat_prefs["roletype"] = flat_prefs["employmentTypes"]
            if "industries_inc" in flat_prefs and "industries" not in flat_prefs:
                flat_prefs["industries"] = flat_prefs["industries_inc"]
            if "skills" in flat_prefs and "skills_inc" not in flat_prefs:
                flat_prefs["skills_inc"] = flat_prefs["skills"]

            record = {"firebase_uid": firebase_uid}
            for k, v in flat_prefs.items():
                if k in valid_cols and v is not None:
                    record[k] = v

            res = await client.table("user_preferences").upsert(record, on_conflict="firebase_uid").execute()
            return res.data[0] if res.data else record
        except Exception as exc:
            logger.warning(f"[Supabase] save_user_preferences error: {exc}")
            return None

    async def load_user_preferences(self, firebase_uid: str) -> Optional[Dict[str, Any]]:
        client = await self._get_client()
        if not client or not firebase_uid or firebase_uid == "guest_user":
            return None
        try:
            cols = (
                "firebase_uid, values, roles, locations, roletype, rolelevel, seniority, "
                "workplace_type, compsize, companySize, industries, skills_inc, salary_amt, "
                "salary_curr, status, updated_at"
            )
            res = await client.table("user_preferences").select(cols).eq("firebase_uid", firebase_uid).limit(1).execute()
            data = res.data[0] if res.data else None
            if data:
                if "industries" in data and "industries_inc" not in data:
                    data["industries_inc"] = data["industries"]
                if "roles" in data and data["roles"]:
                    data["role"] = data["roles"][0] if isinstance(data["roles"], list) and data["roles"] else str(data["roles"])
                    data["specializations"] = data["roles"] if isinstance(data["roles"], list) else [data["roles"]]
                if "locations" in data and data["locations"]:
                    data["city"] = data["locations"][0] if isinstance(data["locations"], list) and data["locations"] else str(data["locations"])
                if "compsize" in data:
                    data["companySizes"] = data["compsize"]
                if "companySize" not in data and data.get("compsize"):
                    data["companySize"] = data["compsize"][0] if isinstance(data["compsize"], list) else str(data["compsize"])
                if "workplace_type" in data and "workplaceType" not in data:
                    data["workplaceType"] = data["workplace_type"]
                if "roletype" in data:
                    data["employmentTypes"] = data["roletype"]
                if "skills_inc" in data:
                    data["skills"] = data["skills_inc"]
            return data
        except Exception as exc:
            logger.warning(f"[Supabase] load_user_preferences error: {exc}")
            return None

    async def save_user_resume(
        self,
        firebase_uid: str,
        resume_data: Dict[str, Any],
        sync_profile: bool = True,
    ) -> Optional[Dict[str, Any]]:
        client = await self._get_client()
        if not client or not firebase_uid or firebase_uid == "guest_user":
            return None
        try:
            actual_resume = resume_data.get("resume") if isinstance(resume_data.get("resume"), dict) else resume_data
            header = actual_resume.get("header") if isinstance(actual_resume.get("header"), dict) else {}
            name = actual_resume.get("name") or header.get("name") or ""
            email = actual_resume.get("email") or header.get("email") or ""
            phone = actual_resume.get("phone") or header.get("phone") or ""
            headline = actual_resume.get("headline") or header.get("headline") or header.get("title") or ""
            summary = actual_resume.get("summary") or header.get("summary") or ""
            flat_skills = _flatten_skills(actual_resume.get("skills"))
            experience = actual_resume.get("experience") or actual_resume.get("work_experience") or []
            education = actual_resume.get("education") or []
            projects = actual_resume.get("projects") or []
            links = actual_resume.get("links") or {
                "linkedin": header.get("linkedin", ""),
                "github": header.get("github", ""),
                "portfolio": header.get("portfolio", ""),
            }
            raw_text = actual_resume.get("raw_text") or actual_resume.get("raw_resume_text") or ""
            filename = actual_resume.get("filename") or ""

            existing = (
                await client.table("user_resumes")
                .select("id")
                .eq("firebase_uid", firebase_uid)
                .order("uploaded_at", desc=True)
                .limit(1)
                .execute()
            )
            if existing.data and len(existing.data) > 0:
                row_id = existing.data[0]["id"]
                update_patch: Dict[str, Any] = {"is_default": True}
                if filename:
                    update_patch["filename"] = filename
                if "experience" in actual_resume or "work_experience" in actual_resume:
                    update_patch["work_experience"] = experience
                if "education" in actual_resume:
                    update_patch["education"] = education
                if "projects" in actual_resume:
                    update_patch["projects"] = projects
                if "skills" in actual_resume:
                    update_patch["skills"] = flat_skills
                if "raw_text" in actual_resume or "raw_resume_text" in actual_resume:
                    update_patch["raw_text"] = raw_text
                res = await client.table("user_resumes").update(update_patch).eq("id", row_id).execute()
                clean_record = update_patch
            else:
                resume_record = {
                    "firebase_uid": firebase_uid,
                    "filename": filename or "resume.pdf",
                    "work_experience": experience,
                    "education": education,
                    "projects": projects,
                    "skills": flat_skills,
                    "raw_text": raw_text,
                    "is_default": True,
                }
                clean_record = {k: v for k, v in resume_record.items() if v is not None}
                res = await client.table("user_resumes").insert(clean_record).execute()

            if sync_profile and (name or email or phone or headline or (links and any(links.values()))):
                try:
                    profile_patch = {
                        "name": name,
                        "email": email,
                        "phone": phone,
                        "headline": headline,
                        "summary": summary,
                        "links": links,
                    }
                    clean_prof = {k: v for k, v in profile_patch.items() if v}
                    await self.save_user_profile(firebase_uid, clean_prof, sync_resume=False)
                except Exception as p_err:
                    logger.debug(f"[Supabase] save_user_resume profile sync notice: {p_err}")

            return res.data[0] if res.data else clean_record
        except Exception as exc:
            try:
                minimal_record = {
                    "firebase_uid": firebase_uid,
                    "raw_text": (resume_data.get("raw_text") or resume_data.get("raw_resume_text") or "")[:5000],
                }
                existing = (
                    await client.table("user_resumes")
                    .select("id")
                    .eq("firebase_uid", firebase_uid)
                    .order("uploaded_at", desc=True)
                    .limit(1)
                    .execute()
                )
                if existing.data and len(existing.data) > 0:
                    row_id = existing.data[0]["id"]
                    res = await client.table("user_resumes").update(minimal_record).eq("id", row_id).execute()
                else:
                    res = await client.table("user_resumes").insert(minimal_record).execute()
                return res.data[0] if res.data else minimal_record
            except Exception as exc2:
                logger.warning(f"[Supabase] save_user_resume error: {exc} | fallback: {exc2}")
                return None

    async def load_user_resume(
        self,
        firebase_uid: str,
        hydrate_header: bool = True,
    ) -> Optional[Dict[str, Any]]:
        client = await self._get_client()
        if not client or not firebase_uid or firebase_uid == "guest_user":
            return None
        try:
            res = (
                await client.table("user_resumes")
                .select("*")
                .eq("firebase_uid", firebase_uid)
                .order("uploaded_at", desc=True)
                .limit(1)
                .execute()
            )
            data = res.data[0] if res.data else None
            if data:
                if not data.get("experience") and data.get("work_experience"):
                    data["experience"] = data["work_experience"]
                data.setdefault("experience", data.get("work_experience") or [])
                data.setdefault("education", [])
                data.setdefault("projects", [])
                data.setdefault("skills", [])

                if hydrate_header and not data.get("header"):
                    try:
                        prof = await self.load_user_profile(firebase_uid, augment_resume=False) or {}
                    except Exception as prof_err:
                        logger.debug(f"Profile hydration failed in load_user_resume: {prof_err}")
                        prof = {}
                    data["header"] = {
                        "name": prof.get("name") or "",
                        "email": prof.get("email") or "",
                        "phone": prof.get("phone") or "",
                        "headline": prof.get("headline") or "",
                        "title": prof.get("headline") or "",
                        "linkedin": prof.get("linkedin_url") or "",
                        "github": prof.get("github_url") or "",
                        "portfolio": prof.get("portfolio_url") or "",
                    }
            return data
        except Exception as exc:
            logger.warning(f"[Supabase] load_user_resume error: {exc}")
            return None

    async def purge_user_account(self, firebase_uid: str) -> bool:
        """GDPR Cascade Deletion across user_profiles, user_preferences, and user_resumes."""
        client = await self._get_client()
        if not client or not firebase_uid or firebase_uid == "guest_user":
            return False
        try:
            results = await asyncio.gather(
                client.table("user_profiles").delete().eq("firebase_uid", firebase_uid).execute(),
                client.table("user_preferences").delete().eq("firebase_uid", firebase_uid).execute(),
                client.table("user_resumes").delete().eq("firebase_uid", firebase_uid).execute(),
                return_exceptions=True,
            )
            errors = [r for r in results if isinstance(r, Exception)]
            if errors:
                logger.error(f"[Supabase] purge_user_account partial failure for {firebase_uid}: {errors}")
                return False
            return True
        except Exception as exc:
            logger.warning(f"[Supabase] purge_user_account error: {exc}")
            return False

    async def fetch_crm_all_users(self, limit: int = 1000) -> List[Dict[str, Any]]:
        """Aggregates profiles, preferences, resumes, and legacy candidate rows into a unified CRM view."""
        crm_users: Dict[str, Dict[str, Any]] = {}
        client = await self._get_client()

        if client:
            try:
                p_res = await client.table("user_profiles").select("*").order("updated_at", desc=True).limit(limit).execute()
                for p in p_res.data or []:
                    uid = p.get("firebase_uid") or f"usr_{len(crm_users) + 1}"
                    first = p.get("first") or ""
                    last = p.get("last") or ""
                    name = p.get("name") or f"{first} {last}".strip() or (p.get("email") or "").split("@")[0] or "Candidate"
                    crm_users[uid] = {
                        "id": uid,
                        "firebase_uid": uid,
                        "name": name,
                        "first_name": first,
                        "last_name": last,
                        "email": p.get("email") or "",
                        "phone": p.get("phone") or "",
                        "location": p.get("loc") or p.get("location") or "",
                        "headline": p.get("headline") or "",
                        "linkedin": p.get("linkedin_url") or "",
                        "github": p.get("github_url") or "",
                        "portfolio": p.get("portfolio_url") or "",
                        "other_url": p.get("other_url") or "",
                        "roles": [],
                        "target_role": "",
                        "preferred_locations": [],
                        "workplace_type": "",
                        "company_sizes": [],
                        "industries": [],
                        "skills": [],
                        "experience": [],
                        "education": [],
                        "projects": [],
                        "resume_raw_text": "",
                        "resume_filename": "",
                        "resume_data": None,
                        "has_resume": False,
                        "updated_at": p.get("updated_at") or "",
                        "created_at": p.get("created_at") or p.get("updated_at") or "",
                    }
            except Exception as pe:
                logger.warning(f"[Supabase CRM] fetch profiles error: {pe}")

            try:
                pref_res = await client.table("user_preferences").select("*").limit(limit).execute()
                for pref in pref_res.data or []:
                    uid = pref.get("firebase_uid")
                    if not uid:
                        continue
                    crm_users.setdefault(uid, {
                        "id": uid, "firebase_uid": uid,
                        "name": (pref.get("email") or "").split("@")[0] or "Candidate",
                        "first_name": "", "last_name": "", "email": pref.get("email") or "",
                        "phone": "", "location": "", "headline": "",
                        "linkedin": "", "github": "", "portfolio": "", "other_url": "",
                        "roles": [], "target_role": "", "preferred_locations": [],
                        "workplace_type": "", "company_sizes": [], "industries": [],
                        "skills": [], "experience": [], "education": [], "projects": [],
                        "resume_raw_text": "", "resume_filename": "", "resume_data": None,
                        "has_resume": False,
                        "updated_at": pref.get("updated_at") or "",
                        "created_at": pref.get("created_at") or pref.get("updated_at") or "",
                    })
                    roles = pref.get("roles") or []
                    crm_users[uid]["roles"] = roles
                    crm_users[uid]["target_role"] = roles[0] if roles else ""
                    crm_users[uid]["preferred_locations"] = pref.get("locations") or []
                    crm_users[uid]["workplace_type"] = (
                        pref.get("workplaceType")
                        or pref.get("workplace_type")
                        or ("Remote" if "Remote" in (pref.get("locations") or []) else "Hybrid")
                    )
                    crm_users[uid]["company_sizes"] = pref.get("compsize") or []
                    crm_users[uid]["industries"] = pref.get("industries") or []
                    if pref.get("skills_inc") and not crm_users[uid]["skills"]:
                        crm_users[uid]["skills"] = pref.get("skills_inc")
            except Exception as prefe:
                logger.warning(f"[Supabase CRM] fetch preferences error: {prefe}")

            try:
                res_res = await client.table("user_resumes").select("*").order("uploaded_at", desc=True).limit(limit).execute()
                for r in res_res.data or []:
                    uid = r.get("firebase_uid")
                    if not uid:
                        continue
                    crm_users.setdefault(uid, {
                        "id": uid, "firebase_uid": uid,
                        "name": r.get("name") or "Candidate",
                        "first_name": "", "last_name": "",
                        "email": r.get("email") or "", "phone": r.get("phone") or "",
                        "location": "", "headline": r.get("headline") or "",
                        "linkedin": (r.get("links") or {}).get("linkedin", "") if isinstance(r.get("links"), dict) else "",
                        "github": (r.get("links") or {}).get("github", "") if isinstance(r.get("links"), dict) else "",
                        "portfolio": (r.get("links") or {}).get("portfolio", "") if isinstance(r.get("links"), dict) else "",
                        "other_url": "",
                        "roles": [], "target_role": r.get("headline") or "",
                        "preferred_locations": [], "workplace_type": "",
                        "company_sizes": [], "industries": [],
                        "skills": [], "experience": [], "education": [], "projects": [],
                        "resume_raw_text": "", "resume_filename": "", "resume_data": None,
                        "has_resume": False,
                        "updated_at": r.get("uploaded_at") or "",
                        "created_at": r.get("uploaded_at") or "",
                    })
                    user = crm_users[uid]
                    if not user["name"] or user["name"] == "Candidate":
                        user["name"] = r.get("name") or user["name"]
                    if not user["email"]:
                        user["email"] = r.get("email") or ""
                    if not user["phone"]:
                        user["phone"] = r.get("phone") or ""
                    if not user["headline"]:
                        user["headline"] = r.get("headline") or ""
                    if not user["target_role"] and r.get("headline"):
                        user["target_role"] = r.get("headline")
                    if r.get("skills"):
                        existing_s = set(user["skills"])
                        for sk in _flatten_skills(r["skills"]):
                            if sk not in existing_s:
                                user["skills"].append(sk)
                                existing_s.add(sk)
                    exp_rows = r.get("work_experience") or r.get("experience")
                    if exp_rows:
                        user["experience"] = exp_rows
                    if r.get("education"):
                        user["education"] = r["education"]
                    if r.get("projects"):
                        user["projects"] = r["projects"]
                    user["resume_raw_text"] = r.get("raw_text") or ""
                    user["resume_filename"] = r.get("filename") or "resume.pdf"
                    user["resume_data"] = r
                    user["has_resume"] = bool(r.get("raw_text") or r.get("experience") or r.get("skills") or r.get("filename"))
                    if r.get("uploaded_at") and not user.get("updated_at"):
                        user["updated_at"] = r["uploaded_at"]
            except Exception as r_err:
                logger.warning(f"[Supabase CRM] fetch resumes error: {r_err}")

        try:
            for c in await self.fetch_all_candidates(limit=limit):
                email = (c.get("email") or "").strip().lower()
                c_id = str(c.get("id") or "")
                matched_uid = next(
                    (uid for uid, u in crm_users.items() if email and u.get("email", "").strip().lower() == email),
                    None,
                )
                if matched_uid:
                    u = crm_users[matched_uid]
                    if not u["resume_raw_text"] and c.get("raw_resume_text"):
                        u["resume_raw_text"] = c["raw_resume_text"]
                        u["has_resume"] = True
                    if not u["skills"] and c.get("skills"):
                        u["skills"] = c["skills"]
                    if not u["education"] and c.get("education"):
                        u["education"] = c["education"]
                else:
                    cand_uid = c_id or f"cand_{len(crm_users) + 1}"
                    crm_users[cand_uid] = {
                        "id": cand_uid, "firebase_uid": cand_uid,
                        "name": c.get("name") or "Candidate",
                        "first_name": "", "last_name": "",
                        "email": c.get("email") or "", "phone": "", "location": "",
                        "headline": "", "linkedin": "", "github": "", "portfolio": "", "other_url": "",
                        "roles": [], "target_role": "", "preferred_locations": [], "workplace_type": "",
                        "company_sizes": [], "industries": [],
                        "skills": c.get("skills") or [],
                        "experience": [], "education": c.get("education") or [], "projects": [],
                        "resume_raw_text": c.get("raw_resume_text") or "",
                        "resume_filename": "candidate_resume.pdf",
                        "resume_data": c,
                        "has_resume": bool(c.get("raw_resume_text")),
                        "updated_at": c.get("created_at") or "",
                        "created_at": c.get("created_at") or "",
                    }
        except Exception as ce:
            logger.debug(f"[Supabase CRM] fetch candidates note: {ce}")

        return list(crm_users.values())
