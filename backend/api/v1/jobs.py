"""Job Discovery & Live Scrape Trigger Endpoints."""
import logging
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from core.auth import verify_admin_key_value
from core.rate_limit import get_client_ip
from services.job_discovery_service import AGGREGATOR, JobDiscoveryService

logger = logging.getLogger("sre.jobs")
router = APIRouter(tags=["Jobs & Discovery"])
v1_jobs_router = APIRouter(prefix="/jobs", tags=["Jobs & Discovery"])

_discovery_service = JobDiscoveryService()


@router.post("/api/scrape")
async def trigger_scrape(
    request: Request,
    include_greenhouse: bool = True,
    include_lever: bool = True,
    include_ashby: bool = True,
    include_internshala: bool = True,
    include_linkedin: bool = True,
    include_unstop: bool = True,
    x_admin_key: Optional[str] = Header(None, alias="X-Admin-Key"),
):
    """Triggers a live scrape across enabled job portals (fail-closed admin-key protected)."""
    ok, message = verify_admin_key_value(x_admin_key, include_admin_api_key=False)
    if not ok:
        logging.getLogger("sre.security").warning(
            "unauthorized_scrape_trigger_attempt",
            extra={"client_ip": get_client_ip(request)},
        )
        return JSONResponse(
            {"status": "error", "message": message},
            status_code=403,
        )

    jobs = await AGGREGATOR.aggregate_all(
        include_greenhouse=include_greenhouse,
        include_lever=include_lever,
        include_ashby=include_ashby,
        include_internshala=include_internshala,
        include_linkedin=include_linkedin,
        include_unstop=include_unstop,
    )
    AGGREGATOR.cached_jobs = list(jobs) if jobs else []

    return {
        "status": "success",
        "message": "Scrape completed successfully",
        "jobs_found": len(jobs) if jobs else 0,
    }


@router.get("/api/jobs")
@v1_jobs_router.get("")
async def get_jobs(
    limit: int = 1500,
    offset: int = 0,
    query: Optional[str] = None,
    location: Optional[str] = None,
    city: Optional[str] = None,
    category: Optional[str] = None,
    workplace_type: Optional[str] = None,
):
    """Returns cached/live job listings with pre-pagination filtering."""
    jobs_list = await _discovery_service.list_jobs(
        query=query,
        location=location,
        city=city,
        category=category,
        workplace_type=workplace_type,
        limit=limit,
        offset=offset,
    )
    return {"total": len(jobs_list), "jobs": jobs_list}


@router.get("/api/jobs/{job_id}")
@v1_jobs_router.get("/{job_id}")
async def get_job_detail(job_id: str):
    """Returns a single job posting by ID."""
    job = _discovery_service.get_job_by_id(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job posting not found.")
    return {"job": job}
