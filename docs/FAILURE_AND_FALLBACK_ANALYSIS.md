# 🛡️ getArole AI — Failure Mode & Effects Analysis (FMEA) & Fallback Engineering

**Author:** getArole Reliability & Systems Engineering (SRE)  
**Scope:** Complete Post-Fix Codebase (Frontend SPA, Unified FastAPI Gateway, Scraper Connectors & Worker, Vector Engine, NVIDIA NIM LLM, Supabase Persistence)  
**Verification Baseline:** 136 / 136 Automated Tests Passing (`tests/unit/`, `tests/integration/`, `tests/e2e/`)  
**Last Updated:** December 2026

---

## 📑 Executive Summary

**getArole AI** operates across external dependencies that regularly degrade: career portals alter HTML schemas or rate-limit requests, cloud LLM endpoints experience `429` throttling or latency spikes, and serverless/container environments impose memory or filesystem constraints.

Each subsystem implements a deterministic fallback chain engineered for **graceful degradation without silent data loss or fabricated records**:
* Backend persistence failures fall back to bounded L1 memory caches or atomic disk snapshots, while partial user deletions fail explicitly so clients can retry.
* LLM outages fast-fail via an asyncio `CircuitBreaker` to a calibrated 5-dimensional algorithmic ATS matcher.
* Client job discovery falls back from FastAPI `/api/jobs` to Supabase PostgREST (when configured) and then surfaces an **explicit empty/error state with retry** rather than inventing mock job cards.

---

## 📊 System-Wide Failure & Fallback Matrix

| Layer / Subsystem | Primary Failure Mode | Detection Mechanism | Primary Execution Path | Secondary Fallback | Tertiary / Ultimate Fallback | Observability Signal |
|---|---|---|---|---|---|---|
| **Frontend Job Discovery** (`hooks/useJobs.ts`, `services/jobsApi.ts`) | FastAPI backend unreachable or HTTP 5xx | Axios error catch block | `GET /api/jobs` via FastAPI gateway | Direct browser PostgREST query (`NEXT_PUBLIC_SUPABASE_URL` + anon key) | Explicit empty list (`jobs=[]`) & UI error state with retry (zero fabricated mock jobs) | Client error state & `console.error` |
| **User Authentication** (`providers/auth-provider.tsx`, `core/auth.py`) | Firebase Auth offline, expired JWT, or invalid `X-Firebase-UID` | `FirebaseTokenVerifier` RS256 JWT decode + `APP_ENV` check | RS256 ID token verified via Google SecureToken X.509 certs | In `development`/`testing` only: unverified claim / `X-Firebase-UID` fallback | In `production`: fail closed (`guest_user` -> HTTP `401`); `logout()` purges `firebase_*` & `getarole_*` keys | `invalid_firebase_jwt_rejected`, `auth_missing_uid_header` |
| **Page & Asset Delivery** (`api/v1/pages.py`) | `frontend/out/` missing or incomplete | `os.path.exists()` check in `_page_candidates()` | Next.js static export (`frontend/out/{page}.html`) with mtime LRU cache | Static assets in `frontend/public/` (`/js`, `/css`, `/resume-engine`, `/cover-letter-builder`) | Minimal clean HTML fallback response (zero stack trace leak) | `sre.pages` warning log |
| **API Exception Boundary** (`backend/app.py`) | Unhandled runtime exception or invalid route | Global `@app.exception_handler` | Structured API JSON or HTML page | JSON `{"success": false, "error": "..."}` for `/api/*` | Branded standalone HTML 404/500 error page | `http_request_duration_seconds{status_code="500"}` |
| **Database Retrieval** (`infrastructure/persistence/job_repository.py`) | Supabase pool exhaustion or latency `>2.5s` | `asyncio.timeout(2.5)` & exception trapping | Async Supabase client (`SupabaseClientManager`) | Stampede-safe `L1MemoryCache` (`15s` TTL, isolated from filtered queries) | Sync pooled `httpx.Client` PostgREST fallback (`fetch_jobs_from_rest`) & stale cache | `supabase_failures_total`, `supabase_query_duration_seconds`, `cache_operations_total` |
| **Job Listings Snapshot** (`services/job_discovery_service.py`, `job_repository.py`) | Cold start or interrupted snapshot write | Empty `AGGREGATOR.cached_jobs` / `mkstemp` + `os.replace` | In-memory `AGGREGATOR.cached_jobs` | Atomic project snapshot (`data/jobs.json`) | Atomic temp snapshot (`/tmp/jobs.json`), then Supabase async/REST | `cache_operations_total` |
| **Vector Embeddings** (`services/semantic_matcher.py`) | Read-only cache directory or ONNX init/runtime error | Startup `len(probe) == 384` assertion | FastEmbed ONNX (`BAAI/bge-small-en-v1.5`) in `FASTEMBED_CACHE_DIR` / tempdir | Re-init FastEmbed with library default cache | `model=None` returns `np.zeros(384)`; cosine handles zero norms (`0.0`) | `dependency_errors_total{dependency="fastembed"}`, `embedding_fallback_total` |
| **AI Candidate Evaluation** (`infrastructure/llm/nvidia_nim_client.py`) | NVIDIA NIM 429, timeout (`45s`), open breaker, or bad JSON | `llm_breaker.is_open`, HTTP status, JSON parse error | Llama 3.1 70B Instruct via NVIDIA NIM | 2x retry + regex JSON extraction + `_parse_clamped_score()` | Deterministic 5D Algorithmic ATS (`_calculate_algorithmic_ats_score`) | `llm_fallback_total`, `circuit_breaker_state` |
| **AI Streaming & Tailoring** (`nvidia_nim_client.py`, `api/v1/screening.py`) | Breaker open during `a_stream_chat()` or Drafter/Reviewer failure | `if llm_breaker.is_open` check inside `a_stream_chat()` | Guarded SSE stream / two-pass Drafter-Reviewer | Single-pass / deterministic fallback payload (`engine="fallback"`) | Clean SSE error event or structured fallback JSON | `llm_fallback_total{reason="circuit_open"}` |
| **Resume Parsing** (`services/resume_service.py`) | Corrupt PDF, renamed DOCX, or SSRF/XSS links | `fitz.open()` exception & `_is_safe_url()` check | PyMuPDF in-memory PDF + annotation extraction | OpenXML DOCX `word/document.xml` parser | UTF-8 decode + heuristic section classifier; unsafe links stripped | `sre.resume_parser` logs |
| **Career Board Scraping** (`infrastructure/connectors/aggregator.py`, `workers/job_sync_worker.py`) | HTTP 403/429, layout drift, or empty fields | `_validate_payload()` (`<50%` valid threshold) & retries | Async HTTPX with full-jitter backoff (3 attempts) | Quarantine invalid items (`scraper_dlq_rejected_total` / `dlq_rejected_records.jsonl`) | Reject broken batch (`anti_bot_schema_mismatch`), keep healthy portals; skip 45d reaper if `0` saved | `scraper_failure_total`, `scraper_jobs_fetched_total`, `scraper_dlq_rejected_total` |
| **Concurrent Syncs & User Writes** (`ingestion_orchestrator.py`, `cache_store.py`) | Parallel scrape triggers or concurrent profile/resume saves | `asyncio.Lock.locked()` & `get_user_lock(uid)` | Serialized execution via `SyncCoordinator._lock` / per-user lock | Sync request returns HTTP `409 Conflict` | Bounded LRU mutex registry (`_MAX_MUTEX_LOCKS = 5000`) prevents unbounded memory growth | `SyncCoordinator.get_status()` (`is_busy=True`) |

---

## 🔍 Detailed Subsystem Failure Analysis

### 1. Frontend Client Tier (`frontend/src/`)

```mermaid
flowchart TD
    Start(["User visits /explore or /matches"]) --> FetchLocal["1. jobsApi.fetchJobs() -> GET /api/jobs"]
    FetchLocal --> CheckLocal{"Backend Responds 200?"}

    CheckLocal -- "Yes" --> ParseLocal["sanitizeJob() & filter"]
    ParseLocal --> RenderUI(["Render Active Job Cards"])

    CheckLocal -- "No / Network Error" --> CheckSupaEnv{"NEXT_PUBLIC_SUPABASE_* Configured?"}
    CheckSupaEnv -- "Yes" --> FetchCloud["2. Direct PostgREST Query (is_deleted=eq.false)"]
    CheckSupaEnv -- "No" --> ErrorState["3. Explicit Error / Empty State with Retry (0 fabricated mock jobs)"]

    FetchCloud --> CheckCloud{"Supabase Cloud 200?"}
    CheckCloud -- "Yes" --> ParseCloud["sanitizeJob() & filter"]
    ParseCloud --> RenderUI
    CheckCloud -- "No" --> ErrorState
```

#### Defense & Post-Fix Hardening:
1. **No Synthetic Job Fabrication:** `useJobs.ts` and `jobsApi.ts` no longer emit fake mock openings with preset match scores when backend/cloud queries return empty or fail.
2. **Boundary-Safe Skill Gaps (`matches/page.tsx`):** `skillMatchesText()` matches whole skill tokens and computes `missing_skills` from job requirements absent from the candidate profile.
3. **Observability & Safe Account Deletion (`preferences/page.tsx`, `profile/page.tsx`):** Profile uploads execute real multipart requests to `POST /api/parse-resume`, surface cloud sync failures explicitly, and account deletion blocks completion banners/redirects if `DELETE /api/user/account` fails.

---

### 2. API Gateway & Static Route Serving (`backend/app.py` & `api/v1/pages.py`)

```mermaid
flowchart TD
    Req["Incoming HTTP Page Request"] --> CheckOut{"frontend/out/{page}.html or {page}/index.html exists?"}

    CheckOut -- "Yes" --> ReadOut["Read via asyncio.to_thread + mtime _HTML_PAGE_CACHE"]
    ReadOut --> ReturnOut(["Serve Next.js Static Export HTML"])

    CheckOut -- "No" --> CheckBuilder{"Static asset / builder in frontend/public/?"}
    CheckBuilder -- "Yes" --> ReturnPublic(["Serve Hardened Public Asset"])
    CheckBuilder -- "No" --> ReturnFallback(["Serve Minimal Clean HTML Fallback (no stack traces)"])
```

#### Defense & Post-Fix Hardening:
* Single canonical factory (`backend/app.py:create_app`) shared across `main.py`, `Dockerfile`, and `backend/api/index.py` (eliminating wrapper drift and 405 route mismatches).
* `RequestIDMiddleware` sets `X-Frame-Options: SAMEORIGIN` (`frame-ancestors 'self'`) only on `/resume-engine*` and `/cover-letter-builder*` and `DENY` (`'none'`) on all other endpoints.

---

### 3. Database & Caching Tier (`infrastructure/persistence/job_repository.py`)

```mermaid
flowchart TD
    Query["JobRepository.fetch_jobs(limit, city, workplace_type)"] --> CheckGen{"Unfiltered Query & L1MemoryCache Fresh (<15s)?"}

    CheckGen -- "Yes (Hit)" --> ReturnL1(["Return L1 Cache (l1_memory_hit)"])
    CheckGen -- "No (Miss)" --> LockCheck{"Acquire per-loop anti-stampede lock (unfiltered only)"}

    LockCheck --> ExecAsync["Async Supabase query with asyncio.timeout(2.5)"]
    ExecAsync --> CheckTimeout{"Completed within 2.5s?"}

    CheckTimeout -- "Yes" --> IsGeneral{"Unfiltered Query?"}
    IsGeneral -- "Yes" --> WriteL1["Update L1MemoryCache (write_through_refresh)"]
    IsGeneral -- "No" --> ReturnFiltered(["Return Filtered Rows (L1 Untouched)"])
    WriteL1 --> ReturnFresh(["Return Fresh Rows"])

    CheckTimeout -- "No / Error" --> FallbackStale["Increment SUPABASE_FAILURES_TOTAL & Return Stale L1 / Snapshot"]
```

#### Defense & Post-Fix Hardening:
1. **Cache Poisoning Prevention:** Filtered queries (`city` or `workplace_type`) bypass `L1MemoryCache.set()`, ensuring subset queries never overwrite the global cache.
2. **Atomic Snapshot Persistence (`atomic_write_json`):** Writes JSON-mode dumps via `tempfile.mkstemp()` + `os.replace()`, preventing half-written or `datetime`-corrupted `data/jobs.json` files if a refresh aborts.
3. **Soft Stale Reaping (`reap_stale_jobs_soft`):** Marks unrefreshed postings (`>45` days) with `is_deleted = True` instead of hard-deleting rows, preserving `applications` and `match_evaluations` foreign-key history—and only runs when `cumulative_saved > 0`.

---

### 4. Zero-Cost Vector Embeddings (`services/semantic_matcher.py`)

#### Failure Modes & Defense:
1. **Read-Only Filesystem / Cache Permission Errors:** `EmbeddingEngine` attempts `FASTEMBED_CACHE_DIR` (defaulting to `<tempdir>/fastembed_cache`), verifies `len(probe) == 384`, and falls back to default FastEmbed initialization on error.
2. **ONNX Runtime Failure:** Increments `DEPENDENCY_ERRORS_TOTAL{dependency="fastembed"}` and `EMBEDDING_FALLBACK_TOTAL`, returning `[np.zeros(384, dtype=np.float32)]`. `compute_cosine_similarity()` returns `0.0` on zero-norm vectors, avoiding `ZeroDivisionError`.

---

### 5. AI Reasoning & NVIDIA NIM Llama 3.1 70B (`infrastructure/llm/nvidia_nim_client.py`)

```mermaid
flowchart TD
    EvalReq["5D Candidate Evaluation Request"] --> BreakerCheck{"llm_breaker.is_open?"}

    BreakerCheck -- "OPEN" --> AlgoFallback["Trigger _calculate_algorithmic_ats_score()"]
    BreakerCheck -- "CLOSED / HALF-OPEN" --> NIMCall["POST /v1/chat/completions (45s read timeout)"]

    NIMCall --> CheckResp{"Non-empty Response?"}
    CheckResp -- "No" --> RecordFail["record_failure() (opens at 5 failures for 20s)"]
    RecordFail --> AlgoFallback

    CheckResp -- "Yes" --> ParseJSON{"Valid JSON or Regex JSON Extract?"}
    ParseJSON -- "Yes" --> ClampScores["_parse_clamped_score() [0.0, 10.0] & record_success()"]
    ClampScores --> ReturnLLM(["Return Clamped 5D Rubric & Roadmap"])
    ParseJSON -- "No" --> AlgoFallback

    AlgoFallback --> ReturnAlgo(["Return Deterministic 5D ATS Score"])
```

#### Defense & Post-Fix Hardening:
1. **Guarded Streaming (`a_stream_chat`):** Checks `llm_breaker.is_open` prior to opening an HTTP stream and records failures/metrics on upstream HTTP or transport exceptions.
2. **Bounded Score Clamping (`_parse_clamped_score`):** Rejects `NaN`, `Inf`, out-of-range (`<0` or `>10`), or non-numeric LLM rubric values and substitutes calibrated algorithmic baseline scores.

---

### 6. Document & Resume Parsing (`services/resume_service.py`)

* **Binary Fallback Cascade (`parse_document_bytes`):** Routes `.docx`/`.doc` to `parse_docx_bytes()`, `.txt`/`.md` to UTF-8 decode, and PDFs (or mislabeled files) to `parse_pdf_bytes()` (`fitz.open()` -> DOCX fallback -> UTF-8 decode).
* **Upload Intake Guards (`api/v1/resumes.py`, `api/v1/screening.py`):** Enforces extension allowlists (`.pdf`/`.docx`/`.txt` for single match; `.pdf` only for bulk screener), `10 MB` per-file byte limits (`413`), `1–50` batch cap (`400`), and guaranteed temporary file cleanup.
* **SSRF & XSS Link Filtering (`_is_safe_url`):** Rejects `javascript:`, `data:`, `file:`, `ftp:`, `blob:`, `about:`, loopback, and private metadata IP ranges (`127.0.0.1`, `169.254.169.254`, `10.0.*`, `192.168.*`).

---

### 7. Scraper Aggregation & Ingestion (`connectors/aggregator.py` & `workers/job_sync_worker.py`)

* **Full-Jitter Backoff:** `random.uniform(0.5, base_delay * 2**(attempt-1))` across up to 3 attempts.
* **Batch Sanity & DLQ:** Rejects batches with `<50%` valid records, increments `SCRAPER_DLQ_REJECTED` / `SCRAPER_JOBS_FETCHED`, and quarantines malformed worker records to `backend/workers/dlq_rejected_records.jsonl`.
* **City-Aware Deduplication:** Keys jobs on `company_title_city` (`JobAggregator`) and `semantic_dedup_key(company, title)|city` (`job_sync_worker.py`), preserving multi-city openings with the same role title.

---

## 📈 Operational Hardening Notes (Horizontal Scaling)

1. **Multi-Worker Cache & Rate-Limit Scope:** `Dockerfile` runs Uvicorn with `--workers 1`, keeping `L1MemoryCache` (`JOB_L1_CACHE`) and `SlidingWindowRateLimiter` (`RATE_LIMITER`) consistent within a single container. If scaling horizontally across multiple pods or workers, externalize both to Redis (`redis.asyncio`) so rate-limit counters and cache invalidations are cluster-wide.
2. **Proxy Header Trust:** Set `TRUST_PROXY_HEADERS=true` and configure `TRUSTED_PROXY_CIDRS` accurately when deploying behind reverse proxies/load balancers so rate-limiting keys reflect true client IPs without allowing `X-Forwarded-For` spoofing.
