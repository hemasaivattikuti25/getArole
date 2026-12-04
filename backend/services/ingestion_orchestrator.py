"""Ingestion Orchestrator: lock-guarded job scraping, deduplication, atomic snapshots, and Supabase sync."""
import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, Dict, Optional

from infrastructure.persistence.job_repository import JobRepository
from infrastructure.persistence.supabase_client import SupabaseClientManager, supabase_client_manager
from services.job_discovery_service import AGGREGATOR
from services.semantic_matcher import embedding_service

logger = logging.getLogger("sre.sync_engine")


class SyncCoordinator:
    """Coordinates live scraping, atomic disk snapshots, and Supabase vector upserts."""

    def __init__(
        self,
        job_repo: Optional[JobRepository] = None,
        client_manager: Optional[SupabaseClientManager] = None,
    ) -> None:
        self._lock = asyncio.Lock()
        self._client_manager = client_manager or supabase_client_manager
        self._job_repo = job_repo or JobRepository(client_manager=self._client_manager)
        self.state: str = "IDLE"
        self.last_started_at: Optional[str] = None
        self.last_finished_at: Optional[str] = None
        self.last_status: str = "NEVER_RUN"
        self.last_error: Optional[str] = None
        self.jobs_synced_count: int = 0
        self.total_runs: int = 0

    def get_status(self) -> Dict[str, Any]:
        return {
            "state": self.state,
            "is_busy": self._lock.locked(),
            "last_started_at": self.last_started_at,
            "last_finished_at": self.last_finished_at,
            "last_status": self.last_status,
            "last_error": self.last_error,
            "jobs_synced_count": self.jobs_synced_count,
            "total_runs": self.total_runs,
        }

    async def execute_sync(self, trigger_source: str = "scheduler") -> Dict[str, Any]:
        if self._lock.locked():
            return {
                "status": "conflict",
                "message": "Job sync is already actively executing.",
                "details": self.get_status(),
            }

        async with self._lock:
            self.state = "SYNCING"
            self.last_started_at = datetime.now(timezone.utc).isoformat()
            self.last_error = None
            self.total_runs += 1
            logger.info(f"[SyncEngine] Starting career gateway sync (trigger={trigger_source})...")

            try:
                jobs = await AGGREGATOR.aggregate_all()
                persisted_count = 0
                if jobs:
                    AGGREGATOR.cached_jobs = jobs
                    self._job_repo.save_snapshot_atomic(jobs)
                    if self._client_manager.is_connected():
                        try:
                            records = [j.model_dump(mode="json") for j in jobs]
                            embedded = await asyncio.to_thread(embedding_service.embed_job_records, records)
                            for job, rec in zip(jobs, embedded):
                                if rec.get("embedding") is not None:
                                    job.embedding = rec["embedding"]
                            persisted_count = await self._job_repo.upsert_jobs_bulk(jobs)
                            logger.info(
                                f"[SyncEngine] Synced {persisted_count}/{len(jobs)} live jobs to Supabase."
                            )
                        except Exception as exc:
                            logger.warning(f"[SyncEngine] Supabase sync notice: {exc}")
                    else:
                        persisted_count = len(jobs)

                self.jobs_synced_count = persisted_count if jobs else 0
                self.state = "IDLE"
                self.last_status = "SUCCESS"
                self.last_finished_at = datetime.now(timezone.utc).isoformat()
                return {
                    "status": "success",
                    "jobs_scraped": len(jobs) if jobs else 0,
                    "jobs_synced": self.jobs_synced_count,
                    "finished_at": self.last_finished_at,
                }
            except Exception as err:
                logger.error(f"[SyncEngine] Periodic scrape error: {err}")
                self.state = "IDLE"
                self.last_status = "FAILED"
                self.last_error = str(err)
                self.last_finished_at = datetime.now(timezone.utc).isoformat()
                return {
                    "status": "error",
                    "error": str(err),
                    "finished_at": self.last_finished_at,
                }


JobSyncCoordinator = SyncCoordinator
ManagedJobSyncEngine = SyncCoordinator
JOB_SYNC_ENGINE = SyncCoordinator()


async def periodic_scraper_loop() -> None:
    """Background worker managed by SyncCoordinator."""
    await asyncio.sleep(10)
    while True:
        try:
            await JOB_SYNC_ENGINE.execute_sync(trigger_source="auto_cron")
        except Exception as err:
            logger.error(f"[SyncEngine] Periodic loop error: {err}")
        await asyncio.sleep(1800)
