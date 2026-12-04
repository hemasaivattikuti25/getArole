"""Resume Parsing & Local Semantic Matching Endpoints."""
import asyncio
import logging
from typing import Any, Dict, List

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

from core.rate_limit import enforce_ai_rate_limit
from domain.job import JobPosting
from services.job_discovery_service import AGGREGATOR, load_cached_jobs
from services.resume_service import get_resume_parser_service
from services.semantic_matcher import CosineRanker

logger = logging.getLogger("sre.resumes")
router = APIRouter(prefix="/api", tags=["Resume Parsing & Matching"])
v1_resumes_router = APIRouter(prefix="/resumes", tags=["Resume Parsing & Matching"])

MAX_RESUME_BYTES = 10 * 1024 * 1024
ALLOWED_RESUME_EXTENSIONS = (".pdf", ".docx", ".txt")


def _rank_available_jobs(
    resume_text: str,
    jobs: List[JobPosting],
    candidate_skills: List[str] | None = None,
    top_n: int = 25,
    pool_limit: int = 50,
) -> List[Dict[str, Any]]:
    """Pre-selects and ranks top candidate jobs against resume text using CosineRanker."""
    if not jobs or not resume_text.strip():
        return []
    skills_lower = [s.lower() for s in (candidate_skills or []) if isinstance(s, str) and s.strip()]
    if skills_lower:
        scored_pool = sorted(
            jobs,
            key=lambda j: sum(
                1
                for sk in skills_lower
                if sk in f"{getattr(j, 'title', '')} {getattr(j, 'description', '')} {' '.join(getattr(j, 'skills', []) or [])}".lower()
            ),
            reverse=True,
        )
        subset = scored_pool[:pool_limit]
    else:
        subset = jobs[:pool_limit]
    copies = [j.model_copy(deep=True) if hasattr(j, "model_copy") else JobPosting(**dict(j)) for j in subset]
    ranked = CosineRanker().rank_jobs_by_fit(resume_text, copies)
    return [j.model_dump(mode="json") for j in ranked[:top_n]]


async def _handle_resume_upload(request: Request, file: UploadFile) -> JSONResponse:
    enforce_ai_rate_limit(request, max_requests=10, window_seconds=60.0)
    try:
        filename = file.filename or "resume.pdf"
        if not filename.lower().endswith(ALLOWED_RESUME_EXTENSIONS):
            raise HTTPException(
                status_code=400,
                detail="Unsupported file format. Please upload a PDF, DOCX, or TXT document (.pdf, .docx, .txt).",
            )
        if getattr(file, "size", None) and file.size > MAX_RESUME_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Resume file size exceeds maximum allowable limit of 10MB.",
            )
        contents = await file.read(MAX_RESUME_BYTES + 1)
        if len(contents) > MAX_RESUME_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Resume file size exceeds maximum allowable limit of 10MB.",
            )
        result = await get_resume_parser_service().process_resume_bytes(contents, filename)
        cand_prof = result.get("candidate_profile") if isinstance(result.get("candidate_profile"), dict) else {}
        cand_skills = cand_prof.get("skills") or []
        resume_text = (result.get("resume_text") or "").strip()
        if not resume_text and cand_skills:
            resume_text = " ".join(str(s) for s in cand_skills)
        available_jobs = (AGGREGATOR.cached_jobs or load_cached_jobs() or []) if resume_text else []
        if available_jobs and resume_text:
            try:
                result["matched_jobs"] = await asyncio.to_thread(
                    _rank_available_jobs, resume_text, available_jobs, cand_skills
                )
            except Exception as rank_exc:
                logger.warning(f"[Resume Rank Notice] {rank_exc}")
                result["matched_jobs"] = []
        else:
            result["matched_jobs"] = []
        return JSONResponse(result)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"[Resume Parse Error] {exc}")
        return JSONResponse(status_code=500, content={"error": f"Error parsing resume: {str(exc)}"})


@router.post("/match-resume")
@router.post("/parse-resume")
async def parse_and_match_resume(request: Request, file: UploadFile = File(...)):
    return await _handle_resume_upload(request, file)


@v1_resumes_router.post("/parse")
@v1_resumes_router.post("/match")
async def parse_and_match_resume_v1(request: Request, file: UploadFile = File(...)):
    return await _handle_resume_upload(request, file)
