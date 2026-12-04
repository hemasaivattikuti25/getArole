"""Unified API v1 and root application routers."""
from fastapi import APIRouter

from api.v1 import (
    admin_ingestion,
    health,
    jobs,
    pages,
    profiles,
    resumes,
    screening,
)

# Clean versioned /api/v1 router
api_v1_router = APIRouter()
api_v1_router.include_router(jobs.v1_jobs_router)
api_v1_router.include_router(profiles.v1_profiles_router)
api_v1_router.include_router(resumes.v1_resumes_router)
api_v1_router.include_router(screening.v1_screener_router)
api_v1_router.include_router(screening.v1_screening_router)
api_v1_router.include_router(admin_ingestion.v1_admin_router)

# Root router supporting SPA pages, /healthz, /readyz, /metrics, and /api/* endpoints
root_router = APIRouter()
root_router.include_router(health.router)
root_router.include_router(jobs.router)
root_router.include_router(profiles.router)
root_router.include_router(resumes.router)
root_router.include_router(screening.router)
root_router.include_router(admin_ingestion.router)
root_router.include_router(pages.router)

api_router = api_v1_router
