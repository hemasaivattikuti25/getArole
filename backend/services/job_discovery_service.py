"""Job discovery use-case: cache-aside lookup, Supabase fallback, and pre-pagination filtering."""
import asyncio
import logging
from typing import Any, List, Optional

from domain.job import JobPosting
from infrastructure.connectors.aggregator import JobAggregator
from infrastructure.persistence.job_repository import JobRepository
from infrastructure.persistence.supabase_client import supabase_client_manager

logger = logging.getLogger("sre.job_discovery")

_CLIENT_MANAGER = supabase_client_manager
_JOB_REPO = JobRepository(client_manager=_CLIENT_MANAGER)
AGGREGATOR = JobAggregator()


def load_cached_jobs() -> List[JobPosting]:
    jobs = _JOB_REPO.load_snapshot()
    if jobs:
        AGGREGATOR.cached_jobs = jobs
    return jobs


def filter_and_paginate_jobs(
    jobs: List[Any],
    *,
    query: Optional[str] = None,
    location: Optional[str] = None,
    city: Optional[str] = None,
    category: Optional[str] = None,
    workplace_type: Optional[str] = None,
    limit: int = 1500,
    offset: int = 0,
) -> List[dict]:
    """Filters job postings before applying offset/limit pagination."""
    serialized = [j.model_dump(mode="json") if hasattr(j, "model_dump") else dict(j) for j in jobs]
    q = (query or "").strip().lower()
    loc = (location or city or "").strip().lower()
    cat = (category or "").strip().lower()
    wp = (workplace_type or "").strip().lower()

    filtered = []
    for item in serialized:
        if q:
            haystack = " ".join([
                str(item.get("title") or ""),
                str(item.get("company") or ""),
                str(item.get("description") or ""),
                " ".join(str(s) for s in (item.get("skills") or [])),
            ]).lower()
            if q not in haystack:
                continue
        if loc and loc not in f"{item.get('location') or ''} {item.get('city') or ''}".lower():
            continue
        if cat and cat not in f"{item.get('title') or ''} {item.get('employment_type') or ''} {item.get('platform') or ''}".lower():
            continue
        if wp and wp not in str(item.get("workplace_type") or "").lower():
            continue
        filtered.append(item)

    safe_offset = max(0, offset)
    safe_limit = max(0, min(limit, 5000))
    return filtered[safe_offset : safe_offset + safe_limit]


class JobDiscoveryService:
    """High-level job search and retrieval orchestrator."""

    def __init__(self, job_repo: JobRepository = _JOB_REPO) -> None:
        self.job_repo = job_repo

    @staticmethod
    def _deserialize_jobs(raw_items: List[dict]) -> List[JobPosting]:
        deserialized: List[JobPosting] = []
        for item in raw_items:
            try:
                deserialized.append(JobPosting(**item))
            except Exception as exc:
                logger.debug(f"Failed to deserialize job listing: {exc}")
        return deserialized

    async def list_jobs(
        self,
        *,
        query: Optional[str] = None,
        location: Optional[str] = None,
        city: Optional[str] = None,
        category: Optional[str] = None,
        workplace_type: Optional[str] = None,
        limit: int = 1500,
        offset: int = 0,
    ) -> List[dict]:
        jobs = AGGREGATOR.cached_jobs or []
        if not jobs:
            jobs = load_cached_jobs() or []
        if not jobs:
            fetch_limit = max(limit, 1500)
            raw_jobs: List[dict] = []
            try:
                raw_jobs = await self.job_repo.fetch_jobs(limit=fetch_limit)
            except Exception as exc:
                logger.debug(f"Supabase async fetch fallback error: {exc}")
            if not raw_jobs:
                try:
                    raw_jobs = await asyncio.to_thread(self.job_repo.fetch_jobs_from_rest, fetch_limit)
                except Exception as exc:
                    logger.debug(f"Supabase REST fallback error: {exc}")
            if raw_jobs:
                deserialized = self._deserialize_jobs(raw_jobs)
                if fetch_limit >= 1500:
                    AGGREGATOR.cached_jobs = deserialized
                jobs = deserialized

        return filter_and_paginate_jobs(
            jobs,
            query=query,
            location=location,
            city=city,
            category=category,
            workplace_type=workplace_type,
            limit=limit,
            offset=offset,
        )

    def get_job_by_id(self, job_id: str) -> Optional[dict]:
        jobs = AGGREGATOR.cached_jobs or load_cached_jobs() or []
        for job in jobs:
            if getattr(job, "id", None) == job_id:
                return job.model_dump(mode="json") if hasattr(job, "model_dump") else dict(job)
        return None
