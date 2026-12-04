"""Admin Ingestion, Candidate Directory & CRM Export Endpoints."""
import csv
import hmac
import io
import json
import logging
import os
import tempfile
from typing import Any, Dict, Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response

from core.auth import verify_admin_key_value, verify_crm_admin_access
from core.config import settings
from core.rate_limit import get_client_ip
from infrastructure.persistence.candidate_repository import CandidateRepository
from services.ingestion_orchestrator import JOB_SYNC_ENGINE

logger = logging.getLogger("sre.admin_ingestion")
router = APIRouter(prefix="/api", tags=["Admin & Ingestion"])
v1_admin_router = APIRouter(prefix="/admin", tags=["Admin & Ingestion"])

_candidate_repo = CandidateRepository()
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(val: Any) -> str:
    """Neutralizes spreadsheet formula injection in exported CSV cells."""
    s = str(val or "")
    if s and s[0] in _CSV_FORMULA_PREFIXES:
        return f"'{s}"
    return s


def _verify_admin_api_key(request: Request, provided_key: Optional[str], event_name: str) -> None:
    """Fails closed across all environments if admin key is unconfigured or mismatched."""
    ok, detail = verify_admin_key_value(provided_key, include_admin_api_key=True)
    if not ok:
        logging.getLogger("sre.security").warning(
            event_name,
            extra={"client_ip": get_client_ip(request)},
        )
        raise HTTPException(status_code=403, detail=detail)


@router.get("/candidates")
@v1_admin_router.get("/candidates")
async def get_all_candidates(
    request: Request,
    limit: int = 100,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
) -> Dict[str, Any]:
    _verify_admin_api_key(request, x_admin_key, "unauthorized_candidate_directory_access_attempt")
    candidates = await _candidate_repo.fetch_all_candidates(limit=limit)

    if not candidates:
        cand_file = os.path.join(settings.BASE_DIR, "candidates.json")
        for fp in (cand_file, os.path.join(tempfile.gettempdir(), "candidates.json")):
            if os.path.exists(fp):
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        candidates = json.load(f)
                    if candidates:
                        break
                except Exception as exc:
                    logger.debug(f"Failed to read candidates cache {fp}: {exc}")

    if not candidates:
        try:
            crm_users = await _candidate_repo.fetch_crm_all_users(limit=limit)
            if crm_users:
                candidates = crm_users
        except Exception as exc:
            logger.debug(f"CRM fallback notice: {exc}")

    return {"total_candidates": len(candidates), "candidates": candidates}


@router.get("/candidate/{cand_id}")
async def get_candidate_by_id(
    cand_id: str,
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
) -> Dict[str, Any]:
    _verify_admin_api_key(request, x_admin_key, "unauthorized_candidate_detail_access_attempt")

    candidate = await _candidate_repo.fetch_candidate(cand_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")

    return {"candidate": candidate}


@router.get("/admin/crm/users")
async def get_crm_users_endpoint(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    x_user_email: Optional[str] = Header(None, alias="X-User-Email"),
) -> Dict[str, Any]:
    verify_crm_admin_access(request, x_admin_key=x_admin_key, x_user_email=x_user_email)
    users = await _candidate_repo.fetch_crm_all_users(limit=1000)

    total_users = len(users)
    users_with_resumes = sum(1 for u in users if u.get("has_resume"))
    users_with_contact = sum(1 for u in users if u.get("phone") or u.get("email"))

    skill_counts: Dict[str, int] = {}
    for u in users:
        for sk in (u.get("skills") or []):
            sk_clean = str(sk).strip()
            if sk_clean:
                skill_counts[sk_clean] = skill_counts.get(sk_clean, 0) + 1
    top_skills = sorted(skill_counts.items(), key=lambda x: x[1], reverse=True)[:10]

    return {
        "status": "ok",
        "total_users": total_users,
        "metrics": {
            "total_candidates": total_users,
            "resumes_count": users_with_resumes,
            "contacts_count": users_with_contact,
            "top_skills": [{"skill": s, "count": c} for s, c in top_skills],
        },
        "users": users,
    }


@router.get("/admin/crm/export.csv")
async def export_crm_csv_endpoint(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    x_user_email: Optional[str] = Header(None, alias="X-User-Email"),
    email: Optional[str] = Query(None),
) -> Response:
    verify_crm_admin_access(request, x_admin_key=x_admin_key, x_user_email=x_user_email)
    users = await _candidate_repo.fetch_crm_all_users(limit=2000)

    output = io.StringIO()
    writer = csv.writer(output, quoting=csv.QUOTE_MINIMAL)
    writer.writerow([
        "Candidate ID", "Name", "Email", "Phone", "Location", "Headline / Title",
        "Target Role", "Preferred Locations", "Workplace Type", "Company Sizes",
        "Skills", "Experience Count", "Education Count", "Projects Count",
        "Has Resume", "Resume Filename", "LinkedIn URL", "GitHub URL",
        "Portfolio URL", "Registered / Updated At", "Raw Resume Text",
    ])

    for u in users:
        writer.writerow([
            _csv_safe(u.get("id") or u.get("firebase_uid") or ""),
            _csv_safe(u.get("name") or ""),
            _csv_safe(u.get("email") or ""),
            _csv_safe(u.get("phone") or ""),
            _csv_safe(u.get("location") or ""),
            _csv_safe(u.get("headline") or ""),
            _csv_safe(u.get("target_role") or ", ".join(u.get("roles") or [])),
            _csv_safe(", ".join(u.get("preferred_locations") or [])),
            _csv_safe(u.get("workplace_type") or ""),
            _csv_safe(", ".join(u.get("company_sizes") or [])),
            _csv_safe(", ".join(u.get("skills") or [])),
            len(u.get("experience") or []),
            len(u.get("education") or []),
            len(u.get("projects") or []),
            "Yes" if u.get("has_resume") else "No",
            _csv_safe(u.get("resume_filename") or ""),
            _csv_safe(u.get("linkedin") or ""),
            _csv_safe(u.get("github") or ""),
            _csv_safe(u.get("portfolio") or ""),
            _csv_safe(u.get("updated_at") or u.get("created_at") or ""),
            _csv_safe(" ".join((u.get("resume_raw_text") or "").split())[:3000]),
        ])

    return Response(
        content=output.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=getArole_CRM_Candidates_Export.csv"},
    )


@router.get("/admin/sync-status")
@v1_admin_router.get("/sync-status")
async def get_admin_sync_status_endpoint(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    x_user_email: Optional[str] = Header(None, alias="X-User-Email"),
) -> Dict[str, Any]:
    verify_crm_admin_access(request, x_admin_key=x_admin_key, x_user_email=x_user_email)
    return {"status": "ok", "sync_engine": JOB_SYNC_ENGINE.get_status()}


@router.post("/admin/sync-jobs")
@v1_admin_router.post("/sync")
async def trigger_admin_sync_jobs_endpoint(
    request: Request,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
    x_user_email: Optional[str] = Header(None, alias="X-User-Email"),
) -> Dict[str, Any]:
    verify_crm_admin_access(request, x_admin_key=x_admin_key, x_user_email=x_user_email)
    result = await JOB_SYNC_ENGINE.execute_sync(trigger_source="admin_manual_api")
    if result.get("status") == "conflict":
        raise HTTPException(status_code=409, detail=result.get("message", "Sync already in progress"))
    return result
