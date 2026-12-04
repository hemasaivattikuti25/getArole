"""Scheduled CLI Worker reusing infrastructure.connectors, services.semantic_matcher, and JobRepository."""
import asyncio
from datetime import datetime, timezone
import gc
import json
import os
import sys
from typing import Any, Dict, List, Set
import uuid

from dotenv import load_dotenv

WORKERS_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(WORKERS_DIR)
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)
for _path in (BACKEND_DIR, PROJECT_ROOT):
    if _path not in sys.path:
        sys.path.insert(0, _path)

load_dotenv(os.path.join(PROJECT_ROOT, ".env"))

from infrastructure.connectors.ashby import scrape_all_ashby_jobs  # noqa: E402
from infrastructure.connectors.greenhouse import scrape_all_greenhouse_jobs  # noqa: E402
from infrastructure.connectors.indian_it import IndianITScraper  # noqa: E402
from infrastructure.connectors.lever import scrape_all_lever_jobs  # noqa: E402
from infrastructure.connectors.normalizer import (  # noqa: E402
    clean_text,
    generate_idempotent_job_id,
    normalize_job_url,
    sanitize_job_description,
    semantic_dedup_key,
)
from infrastructure.connectors.workday import WorkdayScraper  # noqa: E402
from infrastructure.persistence.job_repository import JobRepository  # noqa: E402
from infrastructure.persistence.supabase_client import SupabaseClientManager  # noqa: E402
from services.semantic_matcher import embedding_service  # noqa: E402

PIPELINE_VERSION = "v4.0-unified-worker"
CHECKPOINT_FILE = os.path.join(WORKERS_DIR, "checkpoint_run_state.json")
DLQ_FILE = os.path.join(WORKERS_DIR, "dlq_rejected_records.jsonl")

TOP_GREENHOUSE_COMPANIES = [
    "postman", "razorpay", "cred", "groww", "zepto", "blinkit", "meesho",
    "stripe", "phonepe", "databricks", "coinbase", "notion", "figma",
    "swiggy", "clevertap", "moengage", "chargebee", "whatfix", "darwinbox",
    "inmobi", "glance", "atlan", "yellowai", "ola", "rapido", "curefit",
    "pharmeasy", "healthifyme", "twilio", "datadog", "elastic", "mongodb",
    "airbnb", "dropbox", "cloudflare", "pagerduty", "newrelic",
]
TOP_ASHBY_COMPANIES = [
    "linear", "resend", "cursor", "perplexity", "cognition", "modal", "baseten", "dust", "vapi"
]
TOP_LEVER_COMPANIES = ["cred", "pocketfm"]


def log_to_dlq(raw_job: Any, reason: str, run_id: str) -> None:
    try:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "pipeline_run_id": run_id,
            "reason": reason,
            "payload": str(raw_job),
        }
        with open(DLQ_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception as exc:
        print(f"[DLQ] Error logging to DLQ: {exc}")


def save_checkpoint(
    stage_name: str,
    stage_jobs_saved: int,
    cumulative_jobs: int,
    run_id: str,
    status: str = "SUCCESS",
    error: str = None,
) -> None:
    try:
        state = {
            "last_stage": stage_name,
            "status": status,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "pipeline_run_id": run_id,
            "stage_jobs_saved": stage_jobs_saved,
            "cumulative_jobs_saved": cumulative_jobs,
            "error": error,
        }
        with open(CHECKPOINT_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception as exc:
        print(f"[Checkpoint] Error saving state: {exc}")


def sanitize_and_prepare_records(
    jobs: List[Any],
    seen_keys: Set[str],
    start_time_iso: str,
    run_id: str,
) -> List[Dict[str, Any]]:
    valid_records = []
    dlq_count = 0
    for job in jobs:
        try:
            raw_title = clean_text(getattr(job, "title", ""))
            raw_company = clean_text(getattr(job, "company", ""))
            raw_loc = clean_text(getattr(job, "location", "India") or "India")
            raw_city = clean_text(getattr(job, "city", "India") or "India")
            raw_url = normalize_job_url(getattr(job, "url", ""))
            raw_platform = getattr(job, "platform", "Enterprise")
            raw_desc = sanitize_job_description(getattr(job, "description", "") or "")

            if not raw_title or len(raw_title) < 2:
                log_to_dlq(job, "Invalid or empty title", run_id)
                dlq_count += 1
                continue
            if not raw_company:
                log_to_dlq(job, "Missing company name", run_id)
                dlq_count += 1
                continue
            if not raw_url or not raw_url.startswith("http"):
                log_to_dlq(job, "Invalid URL scheme", run_id)
                dlq_count += 1
                continue

            s_key = f"{semantic_dedup_key(raw_company, raw_title)}|{raw_city.lower()}"
            if s_key in seen_keys:
                continue
            seen_keys.add(s_key)

            surrogate_id = generate_idempotent_job_id(raw_platform, raw_company, raw_title, raw_url)
            valid_records.append({
                "id": surrogate_id,
                "title": raw_title,
                "company": raw_company,
                "location": raw_loc,
                "city": raw_city,
                "platform": raw_platform,
                "url": raw_url,
                "workplace_type": getattr(job, "workplace_type", "Onsite") or "Onsite",
                "employment_type": getattr(job, "employment_type", "Full-Time") or "Full-Time",
                "stipend_or_salary": getattr(job, "stipend_or_salary", None),
                "stipend_amount_min": getattr(job, "stipend_amount_min", None),
                "description": raw_desc[:4000],
                "skills": getattr(job, "skills", []) or [],
                "updated_at": start_time_iso,
            })
        except Exception as exc:
            log_to_dlq(job, f"Schema validation exception: {exc}", run_id)
            dlq_count += 1

    if dlq_count > 0:
        print(f"⚠️ [DLQ] Isolated {dlq_count} malformed records to {DLQ_FILE}")
    return valid_records


def upsert_records_in_chunks(supabase: Any, records: List[Dict[str, Any]], batch_size: int = 50) -> int:
    successful_upserts = 0
    for i in range(0, len(records), batch_size):
        chunk = records[i : i + batch_size]
        try:
            supabase.table("jobs").upsert(chunk, on_conflict="id").execute()
            successful_upserts += len(chunk)
        except Exception as exc:
            print(f"[Supabase] Batch upsert error (batch {i // batch_size + 1}): {exc}")
    return successful_upserts


async def execute_streaming_stage(
    stage_key: str,
    stage_display_name: str,
    scraper_coro,
    supabase: Any,
    seen_keys: Set[str],
    start_time_iso: str,
    run_id: str,
    cumulative_saved: int,
) -> int:
    print(f"\n🚀 [STAGE: {stage_display_name}] Starting...")
    try:
        raw_jobs = await scraper_coro()
    except Exception as exc:
        print(f"❌ [STAGE: {stage_display_name}] Failed: {exc}")
        save_checkpoint(stage_key, 0, cumulative_saved, run_id, status="FAILED", error=str(exc))
        return 0

    if not raw_jobs:
        save_checkpoint(stage_key, 0, cumulative_saved, run_id, status="ZERO_YIELD_WARNING")
        return 0

    clean_records = sanitize_and_prepare_records(raw_jobs, seen_keys, start_time_iso, run_id)
    upserted_count = 0
    if clean_records:
        embedded_records = embedding_service.embed_job_records(clean_records, batch_size=32)
        upserted_count = upsert_records_in_chunks(supabase, embedded_records, batch_size=50)
        print(f"✅ [STAGE: {stage_display_name}] Indexed {upserted_count} jobs.")
        del embedded_records

    save_checkpoint(stage_key, upserted_count, cumulative_saved + upserted_count, run_id, status="SUCCESS")
    del raw_jobs, clean_records
    gc.collect()
    return upserted_count


async def run_scrapers() -> None:
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    start_time = datetime.now(timezone.utc)
    start_time_iso = start_time.isoformat()
    print(f"[{start_time_iso}] Starting Job Sync Worker [{run_id}] ({PIPELINE_VERSION})")

    supabase = SupabaseClientManager().get_sync_client()
    seen_keys: Set[str] = set()
    cumulative_saved = 0

    workday_scraper = WorkdayScraper()
    it_scraper = IndianITScraper()
    stages = [
        ("stage_1_workday", "Workday & Global Tech", workday_scraper.scrape_all),
        ("stage_2_indian_it", "Tier-1 Indian IT Giants", it_scraper.scrape_all),
        ("stage_3_greenhouse", "Top Greenhouse Unicorns", lambda: scrape_all_greenhouse_jobs(TOP_GREENHOUSE_COMPANIES)),
        ("stage_4_ashby", "Top Ashby AI Portals", lambda: scrape_all_ashby_jobs(TOP_ASHBY_COMPANIES)),
        ("stage_5_lever", "Top Lever Portals", lambda: scrape_all_lever_jobs(TOP_LEVER_COMPANIES)),
    ]

    for stage_key, display_name, coro in stages:
        cumulative_saved += await execute_streaming_stage(
            stage_key=stage_key,
            stage_display_name=display_name,
            scraper_coro=coro,
            supabase=supabase,
            seen_keys=seen_keys,
            start_time_iso=start_time_iso,
            run_id=run_id,
            cumulative_saved=cumulative_saved,
        )

    if cumulative_saved > 0:
        JobRepository.reap_stale_jobs_soft(supabase, max_age_days=45)
    else:
        print("⚠️ [Freshness SLA] Skipping stale reaper because 0 jobs were persisted.")

    duration_s = (datetime.now(timezone.utc) - start_time).total_seconds()
    print(f"📊 PIPELINE SUMMARY [{run_id}]: saved={cumulative_saved} in {duration_s:.1f}s")


if __name__ == "__main__":
    try:
        asyncio.run(run_scrapers())
    except Exception as exc:
        print(f"Worker failed: {exc}")
        sys.exit(1)
