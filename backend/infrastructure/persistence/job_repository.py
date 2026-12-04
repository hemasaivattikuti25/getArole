"""Job persistence repository: Supabase pgvector HNSW + L1 cache + atomic JSON snapshot fallback."""
import asyncio
import contextlib
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import tempfile
import time
from typing import Any, Callable, Coroutine, Dict, List, Optional

from core.config import settings
from core.telemetry import (
    CACHE_OPERATIONS,
    DEPENDENCY_ERRORS_TOTAL,
    SUPABASE_FAILURES_TOTAL,
    SUPABASE_QUERY_DURATION,
)
from domain.job import JobPosting
from infrastructure.persistence.cache_store import JOB_L1_CACHE, L1MemoryCache
from infrastructure.persistence.supabase_client import SupabaseClientManager, supabase_client_manager

logger = logging.getLogger("sre.job_repository")
SLOW_QUERY_THRESHOLD_MS = 200.0
TMP_JOBS_FILE = os.path.join(tempfile.gettempdir(), "jobs.json")


def atomic_write_json(target_path: str, payload: List[Dict[str, Any]]) -> None:
    """Writes JSON atomically via temp file + os.replace to prevent snapshot corruption."""
    parent_dir = os.path.dirname(target_path) or tempfile.gettempdir()
    os.makedirs(parent_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".jobs_tmp_", suffix=".json", dir=parent_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


class JobRepository:
    """Manages job storage across Supabase PostgreSQL/pgvector, L1 cache, and disk snapshots."""

    def __init__(
        self,
        client_manager: Optional[SupabaseClientManager] = None,
        l1_cache: Optional[L1MemoryCache] = None,
        client_getter: Optional[Callable[[], Coroutine[Any, Any, Any]]] = None,
    ) -> None:
        self._client_manager = client_manager or supabase_client_manager
        self._cache = l1_cache or JOB_L1_CACHE
        self._client_getter = client_getter

    async def _get_client(self) -> Optional[Any]:
        if self._client_getter is not None:
            return await self._client_getter()
        return await self._client_manager.get_async_client()

    async def upsert_jobs_bulk(self, jobs: List[JobPosting]) -> int:
        client = await self._get_client()
        if not client or not jobs:
            return 0

        records = []
        for j in jobs:
            rec: Dict[str, Any] = {
                "id": j.id,
                "title": j.title,
                "company": j.company,
                "location": j.location,
                "city": j.city or "India",
                "platform": j.platform,
                "url": j.url,
                "workplace_type": j.workplace_type or "Onsite",
                "employment_type": j.employment_type or "Full-Time",
                "stipend_or_salary": j.stipend_or_salary,
                "stipend_amount_min": j.stipend_amount_min,
                "description": (j.description or "")[:4000],
                "skills": j.skills if hasattr(j, "skills") else [],
            }
            if hasattr(j, "embedding") and getattr(j, "embedding", None) is not None:
                rec["embedding"] = [float(v) for v in getattr(j, "embedding")]
            records.append(rec)

        inserted_count = 0
        batch_size = 100
        for i in range(0, len(records), batch_size):
            batch = records[i : i + batch_size]
            try:
                await client.table("jobs").upsert(batch, on_conflict="id").execute()
                inserted_count += len(batch)
            except Exception as exc:
                DEPENDENCY_ERRORS_TOTAL.labels(dependency="supabase", error_type="batch_upsert_failure").inc()
                logging.getLogger("sre.database").error(
                    "supabase_batch_upsert_failure",
                    extra={"batch_index": i // batch_size + 1, "batch_size": len(batch), "error": str(exc)},
                )
        return inserted_count

    async def fetch_jobs(
        self,
        limit: int = 100,
        city: Optional[str] = None,
        workplace_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        is_general_query = not city and not workplace_type
        if is_general_query and self._cache.is_fresh(min_limit=limit):
            CACHE_OPERATIONS.labels(cache="supabase_jobs", operation="l1_memory_hit").inc()
            return self._cache.get(limit)

        client = await self._get_client()
        if not client:
            CACHE_OPERATIONS.labels(cache="supabase_jobs", operation="stale_serve").inc()
            return self._cache.get(limit)

        lock = self._cache.get_fetch_lock() if is_general_query else contextlib.nullcontext()
        async with lock:
            if is_general_query and self._cache.is_fresh(min_limit=limit):
                CACHE_OPERATIONS.labels(cache="supabase_jobs", operation="l1_memory_hit").inc()
                return self._cache.get(limit)

            query_start = time.time()
            try:
                async with asyncio.timeout(2.5):
                    query = (
                        client.table("jobs")
                        .select(
                            "id,title,company,location,city,platform,url,workplace_type,"
                            "employment_type,stipend_or_salary,description,skills,created_at,updated_at"
                        )
                        .eq("is_deleted", False)
                        .order("created_at", desc=True)
                        .limit(limit)
                    )
                    if city:
                        query = query.ilike("city", f"%{city}%")
                    if workplace_type:
                        query = query.ilike("workplace_type", f"%{workplace_type}%")

                    res = await query.execute()
                    duration_s = time.time() - query_start
                    query_duration_ms = round(duration_s * 1000, 2)
                    SUPABASE_QUERY_DURATION.labels(operation="fetch_jobs").observe(duration_s)

                    if query_duration_ms > SLOW_QUERY_THRESHOLD_MS:
                        logging.getLogger("sre.database").warning(
                            "slow_database_query",
                            extra={
                                "table": "jobs",
                                "duration_ms": query_duration_ms,
                                "threshold_ms": SLOW_QUERY_THRESHOLD_MS,
                                "slo_budget_consumed_pct": round((query_duration_ms / 2000.0) * 100, 1),
                                "limit": limit,
                            },
                        )

                    if res.data and is_general_query:
                        self._cache.set(res.data, fetched_limit=limit)
                        CACHE_OPERATIONS.labels(cache="supabase_jobs", operation="write_through_refresh").inc()
                    return res.data or (self._cache.get(limit) if is_general_query else [])
            except asyncio.TimeoutError:
                SUPABASE_FAILURES_TOTAL.labels(error_type="timeout_2.5s").inc()
                DEPENDENCY_ERRORS_TOTAL.labels(dependency="supabase", error_type="timeout").inc()
                CACHE_OPERATIONS.labels(cache="supabase_jobs", operation="stale_serve").inc()
                logging.getLogger("sre.database").error(
                    "supabase_timeout_serving_cache",
                    extra={"cache_age_sec": self._cache.age_seconds(), "timeout_limit_s": 2.5},
                )
                return self._cache.get(limit)
            except Exception as exc:
                error_name = type(exc).__name__
                SUPABASE_FAILURES_TOTAL.labels(error_type=error_name).inc()
                DEPENDENCY_ERRORS_TOTAL.labels(dependency="supabase", error_type=error_name).inc()
                CACHE_OPERATIONS.labels(cache="supabase_jobs", operation="stale_serve").inc()
                logging.getLogger("sre.database").error(
                    "supabase_fetch_error_serving_cache",
                    extra={"error_type": error_name, "error": str(exc)},
                )
                return self._cache.get(limit)

    def fetch_jobs_from_rest(self, limit: int = 1500) -> List[dict]:
        """Directly queries Supabase PostgREST using pooled synchronous httpx.Client."""
        supabase_url = (os.getenv("SUPABASE_URL") or self._client_manager.url or "").strip().strip("'\"").rstrip("/")
        supabase_key = (
            os.getenv("SUPABASE_SERVICE_ROLE_KEY")
            or os.getenv("SUPABASE_KEY")
            or self._client_manager.key
            or ""
        ).strip().strip("'\"")
        if not (supabase_url and supabase_key):
            return []
        try:
            url = (
                f"{supabase_url}/rest/v1/jobs"
                f"?select=*&is_deleted=eq.false&order=created_at.desc&limit={limit}"
            )
            headers = {"apikey": supabase_key, "Authorization": f"Bearer {supabase_key}"}
            res = self._client_manager.get_rest_http_client().get(url, headers=headers)
            if res.status_code == 200:
                return res.json() or []
        except Exception as exc:
            logger.debug(f"Supabase REST fallback fetch error: {exc}")
        return []

    def load_snapshot(self, snapshot_paths: Optional[List[str]] = None) -> List[JobPosting]:
        """Loads job listings from local JSON snapshot files or falls back to Supabase PostgREST."""
        paths = snapshot_paths or [settings.SAVED_JOBS_FILE, TMP_JOBS_FILE]
        for fp in paths:
            if not os.path.exists(fp):
                continue
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    data = json.load(f)
                jobs = [JobPosting(**item) for item in data]
                if jobs:
                    return jobs
            except Exception as exc:
                logger.debug(f"Failed to read snapshot {fp}: {exc}")

        try:
            raw_jobs = self.fetch_jobs_from_rest(limit=1500)
            jobs_out: List[JobPosting] = []
            for item in raw_jobs:
                try:
                    jobs_out.append(JobPosting(**item))
                except Exception as exc:
                    logger.debug(f"Failed to deserialize job item: {exc}")
            return jobs_out
        except Exception as exc:
            logger.debug(f"Supabase REST snapshot fallback error: {exc}")
            return []

    def save_snapshot_atomic(
        self,
        jobs: List[JobPosting],
        snapshot_paths: Optional[List[str]] = None,
    ) -> None:
        if not jobs:
            return
        payload = [j.model_dump(mode="json") for j in jobs]
        for path in snapshot_paths or [settings.SAVED_JOBS_FILE, TMP_JOBS_FILE]:
            try:
                atomic_write_json(path, payload)
            except Exception as exc:
                logger.warning(f"Failed to persist jobs snapshot to {path}: {exc}")

    @staticmethod
    def reap_stale_jobs_soft(supabase_sync_client: Any, max_age_days: int = 45) -> int:
        """Soft-deletes stale postings without cascading user application/evaluation history."""
        try:
            cutoff_date = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
            res = (
                supabase_sync_client.table("jobs")
                .update({"is_deleted": True})
                .eq("is_deleted", False)
                .lt("updated_at", cutoff_date)
                .execute()
            )
            return len(res.data) if res and res.data else 0
        except Exception as exc:
            logger.warning(f"[Freshness SLA] Soft reaper note: {exc}")
            return 0
