# 🏛️ getArole AI — System Design Document (SDD)

**Author:** getArole Core Engineering Team  
**System Version:** v2.0.0 (Clean Modular FastAPI + Next.js 16.3.4 Static Export + FastEmbed ONNX + NVIDIA NIM Llama 3.1 70B)  
**Last Updated:** December 2026  
**Status:** Production-Hardened Architecture (136 Automated Tests Passing)

---

## 📑 Table of Contents
1. [Executive Summary & Architectural Tenets](#1-executive-summary--architectural-tenets)
2. [High-Level System Context (C4 Level 1)](#2-high-level-system-context-c4-level-1)
3. [Container & Component Architecture (C4 Level 2 & 3)](#3-container--component-architecture-c4-level-2--3)
4. [Subsystem Deep Dives](#4-subsystem-deep-dives)
   - 4.1. [Client Tier (Next.js 16.3.4 + React 19 + Tailwind CSS v4)](#41-client-tier-nextjs-1634--react-19--tailwind-css-v4)
   - 4.2. [Unified ASGI Gateway & Application Server (`backend/app.py`)](#42-unified-asgi-gateway--application-server-backendapppy)
   - 4.3. [Multi-Platform Scraper Aggregation & Scheduled Worker](#43-multi-platform-scraper-aggregation--scheduled-worker)
   - 4.4. [Zero-Cost Semantic Vector Matching Engine (`semantic_matcher.py`)](#44-zero-cost-semantic-vector-matching-engine-semantic_matcherpy)
   - 4.5. [Multi-Stage AI Talent Screener (`nvidia_nim_client.py` & `ai_evaluation_service.py`)](#45-multi-stage-ai-talent-screener-nvidia_nim_clientpy--ai_evaluation_servicepy)
   - 4.6. [Persistence, Caching & Vector Store (`infrastructure/persistence/`)](#46-persistence-caching--vector-store-infrastructurepersistence)
5. [UML Sequence Diagrams](#5-uml-sequence-diagrams)
6. [Data Architecture & Entity-Relationship Diagram (ERD)](#6-data-architecture--entity-relationship-diagram-erd)
7. [Operational State Machine Diagrams](#7-operational-state-machine-diagrams)
8. [Security, Zero-Trust & Observability Architecture](#8-security-zero-trust--observability-architecture)
9. [Deployment Topologies & CI/CD Pipelines](#9-deployment-topologies--cicd-pipelines)

---

## 1. Executive Summary & Architectural Tenets

**getArole AI** is a modular job discovery and candidate evaluation platform designed around strict ownership boundaries, deterministic fallbacks, and zero-cost local vector matching:

1. **For Candidates:** Aggregates verified openings across technical job boards, parses PDF/DOCX/TXT resumes in memory (`DocumentExtractor`), ranks roles locally using 384-dimensional ONNX embeddings (`CosineRanker`), tracks Kanban application states, and generates two-pass Drafter-Reviewer tailored materials.
2. **For Recruiters & Admins:** Supports bulk PDF screening (`POST /api/v1/screener/screen`, 1–50 PDFs) combining local cosine similarity with a 5-dimensional weighted LLM rubric, alongside a fail-closed Admin CRM directory and formula-safe CSV export.

### Core Architectural Principles
* **Single Canonical ASGI Factory:** `backend/app.py` (`create_app()`) is the sole application factory imported identically by `main.py` (local), `Dockerfile` (container), and `backend/api/index.py` (Vercel), ensuring uniform routing, middleware, and error boundaries.
* **Zero-Cost Local Vectorization:** `EmbeddingEngine` executes `BAAI/bge-small-en-v1.5` locally on CPU via FastEmbed ONNX (`384` dimensions), avoiding external embedding fees and API rate limits.
* **Graceful Degradation Without Synthetic Fabrication:** Database, LLM, ONNX, and parser layers implement deterministic fail-safes while client discovery (`useJobs` / `jobsApi`) surfaces explicit empty/error states rather than inventing mock jobs.
* **Zero-Trust Identity & Least-Privilege Persistence:** Production authentication verifies Firebase RS256 JWTs against Google SecureToken X.509 certificates (`FirebaseTokenVerifier`); Supabase RLS restricts all candidate PII and recruiter tables to `service_role`.

---

## 2. High-Level System Context (C4 Level 1)

```mermaid
C4Context
    title System Context Diagram (Level 1) — getArole AI Ecosystem

    Person(candidate, "Candidate / Job Seeker", "Explores aggregated jobs, uploads resumes, tracks applications, and receives calibrated match scores.")
    Person(recruiter, "Recruiter / Hiring Lead", "Submits target job descriptions and candidate PDF batches for automated 5D screening.")
    Person(admin, "Platform Admin / SRE", "Monitors Prometheus telemetry, triggers syncs, and exports CRM reports via X-Admin-Key.")

    Enterprise_Boundary(b0, "getArole AI Platform") {
        System(getarole_system, "getArole AI Platform", "Next.js 16.3.4 static SPA + modular FastAPI ASGI backend + 5-stage job sync worker.")
    }

    System_Ext(career_apis, "Career Portals & ATS APIs", "Greenhouse, Lever, Ashby, Workday, Indian IT, Internshala, LinkedIn, Unstop endpoints.")
    System_Ext(nvidia_nim, "NVIDIA NIM Cloud", "Hosted meta/llama-3.1-70b-instruct LLM inference endpoint.")
    System_Ext(supabase_cloud, "Supabase Cloud Database", "PostgreSQL 15 with pgvector HNSW, RLS policies, and PostgREST API.")
    System_Ext(firebase_auth, "Firebase Auth & Google X.509", "Client OAuth2 / Email sign-in and Google SecureToken RS256 public certificates.")

    Rel(candidate, getarole_system, "Discovers jobs, uploads resumes, manages profile", "HTTPS / Next.js SPA")
    Rel(recruiter, getarole_system, "Runs bulk resume screening & 5D evaluation", "HTTPS / REST API")
    Rel(admin, getarole_system, "Audits sync status, CRM export, metrics", "HTTPS / X-Admin-Key")

    Rel(getarole_system, career_apis, "Harvests & normalizes live job postings", "HTTPS / Async HTTPX")
    Rel(getarole_system, nvidia_nim, "Executes 5D scoring & Drafter-Reviewer tailoring", "HTTPS / JSON & SSE")
    Rel(getarole_system, supabase_cloud, "Persists jobs, embeddings, candidates, user profiles", "PostgREST / service_role")
    Rel(candidate, firebase_auth, "Authenticates and obtains RS256 ID tokens", "HTTPS / OAuth2")
    Rel(getarole_system, firebase_auth, "Fetches Google X.509 certs & verifies JWTs", "HTTPS / PyJWT RS256")
```

---

## 3. Container & Component Architecture (C4 Level 2 & 3)

```mermaid
flowchart TB
    subgraph Client_Tier["Client Tier (Browser / Next.js 16.3.4 Static Export)"]
        UI_Pages["App Router Pages: /, /explore, /dashboard, /matches, /profile, /preferences, /resume-builder, /cover-letter, /crm"]
        UI_Services["Service & Hook Layer: jobsApi, profileApi, screeningApi, useJobs, useProfile, useScreening"]
        UI_Auth["AuthProvider & apiClient: Firebase getIdToken(), Bearer JWT injection, logout cache purge"]
    end

    subgraph API_Gateway["Unified ASGI Gateway (backend/app.py & backend/api/v1/)"]
        MW_Obs["RequestIDMiddleware: UUIDv4 X-Request-ID, Prometheus latency, CSP/HSTS, SAMEORIGIN on builder iframes"]
        MW_Sec["Security & Rate Limit: FirebaseTokenVerifier (RS256), verify_admin_key_value, SlidingWindowRateLimiter"]
        Router_Dispatcher["Routers: api_v1_router (/api/v1/*), root_router (/api/*, /healthz, /readyz, /metrics, SPA pages)"]
        Error_Boundaries["Global Exception Handlers: Structured JSON for /api/*, branded HTML 404/500 for web"]
    end

    subgraph Ingestion_Subsystem["Ingestion & Scheduled Worker Subsystem"]
        Sync_Engine["SyncCoordinator (ingestion_orchestrator.py): asyncio.Lock(), atomic snapshots, Supabase upsert"]
        Scraper_Workers["JobAggregator (connectors/aggregator.py): Greenhouse, Lever, Ashby, Internshala, LinkedIn, Unstop"]
        Worker_CLI["job_sync_worker.py: 5-stage CLI cron (Workday, IndianIT, Greenhouse, Ashby, Lever) + 45d soft reaper"]
        Normalizer["normalizer.py & DLQ: NFKC cleanup, city-aware dedup, dlq_rejected_records.jsonl"]
    end

    subgraph Vector_Subsystem["Semantic Vector Matching Engine"]
        Doc_Parser["ResumeParserService / DocumentExtractor: PyMuPDF PDF, OpenXML DOCX, UTF-8, SSRF URL filter"]
        FastEmbed_Engine["EmbeddingEngine (semantic_matcher.py): BAAI/bge-small-en-v1.5 384-d ONNX on CPU"]
        Cosine_Engine["CosineRanker: Cosine dot-product similarity & missing-skill gap calculation"]
    end

    subgraph AI_Reasoning["AI Neural Reasoning Engine"]
        Circuit_Breaker["CircuitBreaker (resilience.py): nvidia_nim fail_max=5, reset_timeout=20s"]
        Nvidia_Client["NvidiaLLMService (nvidia_nim_client.py): Llama 3.1 70B, clamped 5D scores, guarded a_stream_chat"]
        Eval_Service["EvaluationService (ai_evaluation_service.py): 0.4 vector + 0.6 LLM fusion & bulk screening"]
        Algorithmic_Fallback["Deterministic Algorithmic ATS: Jaccard skill overlap & seniority scoring"]
    end

    subgraph Storage_Caching["Persistence & Caching (infrastructure/persistence/)"]
        L1_Cache["L1MemoryCache (cache_store.py): 15s TTL + anti-stampede lock + get_user_lock LRU (5,000)"]
        Disk_Cache["Atomic Disk Snapshot: atomic_write_json -> data/jobs.json & /tmp/jobs.json"]
        Supabase_DB["Supabase PostgreSQL 15: pgvector 384-d HNSW + service_role RLS policies"]
    end

    UI_Pages --> UI_Services
    UI_Services --> UI_Auth
    UI_Auth -->|"HTTPS REST + Bearer JWT"| MW_Obs
    MW_Obs --> MW_Sec
    MW_Sec --> Router_Dispatcher

    Router_Dispatcher -->|"/api/jobs"| L1_Cache
    L1_Cache -.->|"Miss / 2.5s timeout"| Supabase_DB
    L1_Cache -.->|"Offline fallback"| Disk_Cache
    UI_Services -.->|"Backend unreachable"| Supabase_DB

    Router_Dispatcher -->|"/api/admin/sync-jobs"| Sync_Engine
    Sync_Engine --> Scraper_Workers
    Worker_CLI --> Normalizer
    Scraper_Workers --> Normalizer
    Normalizer --> FastEmbed_Engine
    Normalizer --> Supabase_DB

    Router_Dispatcher -->|"/api/match-resume"| Doc_Parser
    Doc_Parser --> FastEmbed_Engine
    FastEmbed_Engine --> Cosine_Engine

    Router_Dispatcher -->|"/api/ai/deep-evaluate & /api/v1/screener/screen"| Eval_Service
    Eval_Service --> Circuit_Breaker
    Circuit_Breaker -->|"CLOSED / HALF-OPEN"| Nvidia_Client
    Circuit_Breaker -.->|"OPEN / Error"| Algorithmic_Fallback
    Nvidia_Client -.->|"Timeout / Invalid JSON"| Algorithmic_Fallback
```

---

## 4. Subsystem Deep Dives

### 4.1. Client Tier (Next.js 16.3.4 + React 19 + Tailwind CSS v4)
* **Build Mode:** Static Export (`output: "export"`, `trailingSlash: true` in `frontend/next.config.ts`), producing pre-rendered HTML/JS bundles under `frontend/out/`.
* **Route Groups (`frontend/src/app/`):**
  * `(marketing)`: Landing page (`/`), `/privacy`, `/terms`.
  * `(auth)`: `/onboarding`.
  * `(app)`: `/explore` (`useSearchParams()` wrapped in `<Suspense>`), `/dashboard` (Kanban tracker), `/matches` (boundary-safe regex `skillMatchesText()` gap computation), `/profile` (live `POST /api/parse-resume` multipart upload + explicit cloud sync status), `/preferences` (authenticated GDPR/DPDP cascade delete via `DELETE /api/user/account`), `/resume-builder` (iframe to `/resume-engine/index.html`), `/cover-letter` (iframe to `/cover-letter-builder/index.html`).
  * `(admin)`: `/crm` (admin-gated via `X-Admin-Key` against `/api/admin/crm/users`, formula-safe CSV export via `csvSafeCell()`).
* **Service & Hook Layer:**
  * `frontend/src/services/jobsApi.ts` & `frontend/src/hooks/useJobs.ts`: Queries `/api/jobs`, falls back to direct Supabase PostgREST (`NEXT_PUBLIC_SUPABASE_URL` + `NEXT_PUBLIC_SUPABASE_ANON_KEY`) when configured, and renders explicit empty/error states if both fail (no fabricated mock openings).
  * `frontend/src/services/profileApi.ts` & `frontend/src/hooks/useProfile.ts`: Authenticated user profile, preferences, resume, and account deletion operations.
  * `frontend/src/services/screeningApi.ts` & `frontend/src/hooks/useScreening.ts`: 5D evaluation, Drafter-Reviewer tailoring, and resume upload parsing.
  * `frontend/src/lib/url-utils.ts`: `safeExternalUrl()` enforces `http:`/`https:` schemes and blocks `javascript:`/`data:` payloads.
  * `frontend/src/providers/auth-provider.tsx`: Acquires Firebase ID tokens (`getIdToken()`), stores `firebase_id_token` / `firebase_uid`, and purges `firebase_*` and all `getarole_*` keys on `logout()`.
* **Embedded Builders (`frontend/public/`):** `resume-engine/index.html`, `cover-letter-builder/index.html`, and `js/storage-sync.js` use HTML escaping (`esc()`), URL validation (`safeHref()`), and authenticated FastAPI `/api/user/*` endpoints instead of direct browser writes to Supabase PII tables.

### 4.2. Unified ASGI Gateway & Application Server (`backend/app.py`)
* **Single Factory:** `create_app()` mounts `api_v1_router` under `/api/v1` (`settings.API_V1_STR`), `root_router` at `/`, and static directories via `mount_static_directories()` (`/_next`, `/js`, `/css`, `/resume-engine`, `/cover-letter-builder`, `/static`).
* **Lifespan Management:** `lifespan()` warms the local job snapshot cache (`load_cached_jobs()`), starts `periodic_scraper_loop()` (30-minute interval), and gracefully cancels background tasks and closes `supabase_client_manager` connections on shutdown.
* **Middleware Stack:**
  1. `RequestIDMiddleware` (aliased as `ObservabilityMiddleware`): Assigns UUIDv4 `X-Request-ID`, records `http_request_duration_seconds`, injects `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`, and sets `X-Frame-Options: SAMEORIGIN` (`frame-ancestors 'self'`) exclusively for `/resume-engine*` and `/cover-letter-builder*` (`DENY` / `'none'` everywhere else).
  2. `GZipMiddleware`: Compresses payloads `>= 500` bytes.
  3. `CORSMiddleware`: Restricts origins to `settings.ALLOWED_ORIGINS` (`https://getarole.in`, `https://getarole.com`) and `*.vercel.app` previews.
* **Page Serving (`backend/api/v1/pages.py`):** Serves `frontend/out/` (with `frontend/public/` asset fallback) using an mtime-keyed in-memory cache (`_HTML_PAGE_CACHE`) read via `asyncio.to_thread()`.

### 4.3. Multi-Platform Scraper Aggregation & Scheduled Worker
* **Live Aggregator (`backend/infrastructure/connectors/aggregator.py`):**
  * Supports Greenhouse, Lever, Ashby, Internshala, LinkedIn, and Unstop plus dynamically registered `BaseScraper` strategies.
  * Executes full-jitter exponential backoff (`random.uniform(0.5, base_delay * 2**(attempt-1))`, up to 3 attempts).
  * Validates payload sanity (`_validate_payload()`): increments `SCRAPER_DLQ_REJECTED`, rejects batches with `<50%` valid `title`/`company`/`url` records (`SCRAPER_FAILURE_TOTAL{reason="anti_bot_schema_mismatch"}`), and records valid counts via `SCRAPER_JOBS_FETCHED`.
  * Deduplicates listings using city-aware keys: `company_title_city`.
* **Managed Sync (`backend/services/ingestion_orchestrator.py`):** `SyncCoordinator` (`ManagedJobSyncEngine`) guards `execute_sync()` with `asyncio.Lock()`, returning HTTP `409 Conflict` if already syncing, writing atomic snapshots (`save_snapshot_atomic()`), embedding records, and bulk-upserting to Supabase.
* **Scheduled CLI Worker (`backend/workers/job_sync_worker.py`):** Runs 5 sequential streaming stages (Workday, Indian IT, Greenhouse, Ashby, Lever), normalizes text and salaries (`normalizer.py`), deduplicates on `semantic_dedup_key(company, title)|city`, quarantines malformed items into `backend/workers/dlq_rejected_records.jsonl`, records stage checkpoints (`checkpoint_run_state.json`), and executes `JobRepository.reap_stale_jobs_soft(supabase, max_age_days=45)` only if `cumulative_saved > 0`.

### 4.4. Zero-Cost Semantic Vector Matching Engine (`semantic_matcher.py`)
* **Model:** `EmbeddingEngine` loads `BAAI/bge-small-en-v1.5` (`384` dimensions) via FastEmbed ONNX on CPU, probing `len(probe) == 384` at startup.
* **Cache & Failure Safety:** Uses `FASTEMBED_CACHE_DIR` or `<tempdir>/fastembed_cache`; on model failure increments `DEPENDENCY_ERRORS_TOTAL` / `EMBEDDING_FALLBACK_TOTAL` and returns `np.zeros(384, dtype=np.float32)` while `compute_cosine_similarity()` guards against zero norms (`0.0`).
* **Resume Ranking (`CosineRanker`):** `POST /api/match-resume` (`resumes.py`) extracts text via `DocumentExtractor` (PyMuPDF PDF -> OpenXML DOCX -> UTF-8 decode, 10 MB limit, `.pdf`/`.docx`/`.txt` allowlist), pre-filters top skill-overlapping jobs (`pool_limit=50`), ranks top `25` via `CosineRanker.rank_jobs_by_fit()`, and returns `matched_jobs` alongside `candidate_profile`.

### 4.5. Multi-Stage AI Talent Screener (`nvidia_nim_client.py` & `ai_evaluation_service.py`)
* **5-Dimensional Weighted Rubric (`NvidiaLLMService.a_evaluate_candidate_match`):**
  * `skills_match` (30%), `experience_alignment` (25%), `culture_workplace_fit` (15%), `location_synergy` (15%), `career_growth` (15%).
  * Composite formula: $\text{Score}_{10} = 0.30 S + 0.25 E + 0.15 C + 0.15 L + 0.15 G$.
  * Every LLM dimension score is parsed and clamped via `_parse_clamped_score(..., 0.0, 10.0)` with deterministic algorithmic baseline defaults for missing or non-finite values.
* **Bulk Screener (`EvaluationService`):** `POST /api/v1/screener/screen` validates 1–50 `.pdf` files (`<=10 MB` each), enforces `enforce_ai_rate_limit(10/min)`, computes hybrid score `0.4 * vector_score + 0.6 * llm_score`, and cleans up temporary PDFs in `finally`.
* **Two-Pass Drafter-Reviewer & Streaming:** `a_generate_tailored_application_dual_pass()` synthesizes ATS bullets and cover letters then critiques them; `a_stream_chat()` checks `llm_breaker.is_open` before streaming SSE tokens.

### 4.6. Persistence, Caching & Vector Store (`infrastructure/persistence/`)
* **Client Lifecycle (`supabase_client.py`):** `SupabaseClientManager` maintains per-event-loop async Supabase clients (`_clients_by_loop` with per-loop init locks) and a pooled synchronous `httpx.Client` (`max_connections=50`, `max_keepalive_connections=20`) for PostgREST fallback.
* **L1 Cache & Concurrency (`cache_store.py`):** `JOB_L1_CACHE` (`L1MemoryCache(ttl_seconds=15.0)`) uses per-event-loop anti-stampede locks (`get_fetch_lock()`); `get_user_lock(uid)` provides bounded LRU (`_MAX_MUTEX_LOCKS=5000`) per-user async mutexes for profile/resume/deletion serialization.
* **Job & Candidate Repositories:**
  * `JobRepository`: Enforces `asyncio.timeout(2.5)` on Supabase reads, isolates filtered queries from general L1 cache writes, writes snapshots atomically (`mkstemp` + `os.replace`), and uses soft-delete reaping (`is_deleted = True`).
  * `CandidateRepository`: Strips `firebase_uid`/`id`/`uid` from writable profile payloads, patches only explicitly supplied fields on partial `user_resumes` updates, and propagates deletion failures in `purge_user_account()` so partial failures never report success.

---

## 5. UML Sequence Diagrams

### Sequence 1: End-to-End Job Discovery & Multi-Tier Fallback Flow

```mermaid
sequenceDiagram
    autonumber
    actor User as Candidate Browser
    participant Hook as useJobs / jobsApi (Frontend)
    participant API as FastAPI (/api/jobs)
    participant Repo as JobRepository
    participant L1 as L1MemoryCache (15s TTL)
    participant DB as Supabase PostgreSQL
    participant Disk as Snapshot (data/jobs.json)

    User->>Hook: Navigate to /explore or /matches
    Hook->>API: GET /api/jobs (pre-pagination filters)

    alt FastAPI Gateway Reachable
        API->>Repo: list_jobs(filters, limit, offset)
        alt Cache Warm in AGGREGATOR / Disk
            Repo-->>API: Cached JobPosting List
        else Cache Cold
            API->>L1: Check is_fresh(min_limit)
            alt L1 Cache Hit (Unfiltered)
                L1-->>API: Cached Records
            else L1 Cache Miss
                API->>DB: Async select (is_deleted=false, timeout=2.5s)
                alt Supabase Responds
                    DB-->>API: 200 OK Job Rows
                    API->>L1: Write-through refresh (unfiltered only)
                else Timeout (>2.5s) / Error
                    API->>Disk: Load atomic snapshot or sync PostgREST fallback
                    Disk-->>API: Snapshot / Stale Cache
                end
            end
        end
        API-->>Hook: 200 OK {"total": N, "jobs": [...]}
        Hook-->>User: Render Sanitized Job Cards
    else FastAPI Unreachable
        Hook->>DB: Direct PostgREST fetch (if NEXT_PUBLIC_SUPABASE_* configured)
        alt Supabase Cloud Responds
            DB-->>Hook: 200 OK Job Array
            Hook-->>User: Render Sanitized Job Cards
        else Unconfigured or Offline
            Hook-->>User: Render Explicit Error / Empty State with Retry (0 fabricated mock jobs)
        end
    end
```

### Sequence 2: Resume Ingestion & Local Semantic Vector Matching

```mermaid
sequenceDiagram
    autonumber
    actor User as Candidate
    participant UI as Profile / Upload UI
    participant API as POST /api/match-resume
    participant RL as SlidingWindowRateLimiter
    participant Parser as DocumentExtractor
    participant ONNX as EmbeddingEngine (384-d)
    participant Ranker as CosineRanker

    User->>UI: Upload resume (.pdf, .docx, .txt)
    UI->>API: Multipart POST /api/match-resume (or /api/parse-resume)
    API->>RL: enforce_ai_rate_limit(10 req/min)
    API->>API: Validate extension & 10 MB ceiling

    API->>Parser: process_resume_bytes(contents, filename)
    alt PDF
        Parser->>Parser: fitz.open(stream) + link annotation extraction
    else DOCX
        Parser->>Parser: zipfile -> word/document.xml XML parse
    else TXT / MD / Corrupt Fallback
        Parser->>Parser: UTF-8 decode + heuristic section classifier
    end
    Parser->>Parser: _is_safe_url() strips SSRF & XSS links
    Parser-->>API: candidate_profile + resume_text

    API->>ONNX: embed_texts([resume_text]) via asyncio.to_thread
    alt ONNX Operational
        ONNX-->>API: 384-d candidate vector
    else ONNX Unavailable
        ONNX-->>API: np.zeros(384) + EMBEDDING_FALLBACK_TOTAL++
    end

    API->>Ranker: rank_jobs_by_fit(resume_text, top_pool)
    Ranker-->>API: Ranked matched_jobs (fit_score, matched_skills, missing_skills)
    API-->>UI: 200 OK {candidate_profile, resume_text, matched_jobs}
```

### Sequence 3: 5-Dimensional AI Screening & Circuit Breaker Fallback

```mermaid
sequenceDiagram
    autonumber
    actor Recruiter as Recruiter / Candidate
    participant API as POST /api/ai/deep-evaluate
    participant RL as SlidingWindowRateLimiter
    participant Breaker as CircuitBreaker (nvidia_nim)
    participant LLM as NvidiaLLMService
    participant NIM as NVIDIA NIM (Llama 3.1 70B)
    participant Algo as Algorithmic ATS Fallback

    Recruiter->>API: Submit resume_text + job_description
    API->>RL: enforce_ai_rate_limit(25 req/min)
    API->>Breaker: Check llm_breaker.is_open

    alt Breaker is OPEN
        Breaker-->>API: Fast-fail (LLM_FALLBACK_TOTAL{reason="circuit_open"})
        API->>Algo: _calculate_algorithmic_ats_score()
        Algo-->>API: Deterministic 5D Rubric + Roadmap
    else Breaker is CLOSED / HALF-OPEN
        API->>LLM: a_evaluate_candidate_match(...)
        LLM->>NIM: POST /v1/chat/completions (timeout=45s)
        alt Valid JSON Response
            NIM-->>LLM: 200 OK
            LLM->>LLM: _parse_clamped_score() [0.0, 10.0] + weighted 5D sum
            LLM->>Breaker: record_success()
            LLM-->>API: 5D Rubric + Verdict + Justification
        else Timeout / 429 / 5xx / Bad JSON
            NIM-->>LLM: Failure
            LLM->>Breaker: record_failure() (opens at 5 failures for 20s)
            LLM->>Algo: _calculate_algorithmic_ats_score()
            Algo-->>LLM: Deterministic 5D Fallback Report
            LLM-->>API: Fallback Evaluation
        end
    end
    API-->>Recruiter: 200 OK Evaluation JSON
```

### Sequence 4: Scheduled Multi-Platform Scraper Pipeline & DLQ Quarantine

```mermaid
sequenceDiagram
    autonumber
    actor Cron as GitHub Actions (scrape_cron.yml / scraper.yml)
    participant Worker as job_sync_worker.py
    participant Scrapers as Connectors (Workday, IndianIT, Greenhouse, Ashby, Lever)
    participant Norm as normalizer.py + Dedup
    participant DLQ as dlq_rejected_records.jsonl
    participant ONNX as EmbeddingEngine (384-d)
    participant DB as Supabase jobs Table

    Cron->>Worker: Execute python backend/workers/job_sync_worker.py
    loop 5 Streaming Stages
        Worker->>Scrapers: Fetch stage postings
        Scrapers-->>Worker: Raw JobPosting list
        Worker->>Norm: clean_text, normalize_job_url, sanitize_job_description
        alt Valid title/company/http-url
            Norm->>Norm: Deduplicate on semantic_dedup_key(company, title)|city
            Norm-->>Worker: Clean job record (with surrogate ID)
        else Malformed record
            Norm->>DLQ: Append JSONL entry with run_id & reason
        end
        Worker->>ONNX: embed_job_records(clean_records, batch_size=32)
        ONNX-->>Worker: Records with 384-d embedding
        Worker->>DB: Upsert batches of 50 (on_conflict="id")
        Worker->>Worker: Save checkpoint_run_state.json + gc.collect()
    end

    alt cumulative_saved > 0
        Worker->>DB: reap_stale_jobs_soft(max_age_days=45 -> is_deleted=True)
    else cumulative_saved == 0
        Worker->>Worker: Skip stale reaper to preserve active job feed
    end
```

---

## 6. Data Architecture & Entity-Relationship Diagram (ERD)

Defined in [`backend/infrastructure/persistence/schema.sql`](../backend/infrastructure/persistence/schema.sql):

```mermaid
erDiagram
    jobs ||--o{ match_evaluations : "evaluated_in"
    jobs ||--o{ applications : "applied_to"
    candidates ||--o{ match_evaluations : "receives"
    candidates ||--o{ applications : "tracks"
    user_profiles ||--o| user_preferences : "configures"
    user_profiles ||--o| user_resumes : "uploads"

    jobs {
        text id PK "Idempotent surrogate hash"
        text title "Job title"
        text company "Employer name"
        text location "Raw location string"
        text city "Standardized city"
        text platform "Source platform"
        text url "Application URL"
        text workplace_type "Remote | Hybrid | Onsite"
        text employment_type "Full-Time | Internship | Contract"
        text stipend_or_salary "Compensation string"
        int stipend_amount_min "Normalized minimum salary"
        text description "Sanitized job description (max 4000 chars)"
        text_array skills "Identified technical skills"
        vector_384 embedding "384-d ONNX embedding (HNSW)"
        boolean is_deleted "Soft delete flag"
        timestamptz last_seen_at "Last seen timestamp"
        timestamptz created_at "Created timestamp"
        timestamptz updated_at "Updated timestamp"
    }

    candidates {
        uuid id PK "gen_random_uuid()"
        text name "Candidate full name"
        text email "Contact email"
        text_array skills "Extracted technical skills"
        numeric experience_years "Years of experience"
        text education "Education summary"
        text raw_resume_text "Extracted plain text"
        vector_384 resume_embedding "384-d resume vector"
        timestamptz created_at "Upload timestamp"
    }

    match_evaluations {
        uuid id PK "gen_random_uuid()"
        uuid candidate_id FK "ON DELETE CASCADE"
        text job_id FK "ON DELETE CASCADE"
        numeric fit_score_percent "Percentage fit (0-100)"
        numeric score_10 "Calibrated score (0.0-10.0)"
        text verdict "Shortlisted | Review | Unmatched"
        jsonb rubric_breakdown "5D rubric JSONB"
        text_array strengths "Candidate key strengths"
        text_array missing_skills "Identified skill gaps"
        text justification "Recruiter reasoning summary"
        timestamptz created_at "Evaluation timestamp"
    }

    applications {
        uuid id PK "gen_random_uuid()"
        uuid candidate_id FK "ON DELETE CASCADE"
        text job_id FK "ON DELETE CASCADE"
        text status "saved | applied | interview | offer | rejected"
        text notes "Interview notes"
        timestamptz applied_at "Application timestamp"
        timestamptz created_at "Created timestamp"
        timestamptz updated_at "Updated timestamp"
    }

    user_profiles {
        uuid id PK "gen_random_uuid()"
        text firebase_uid UK "Unique verified Firebase UID"
        text email "Account email"
        text first "First name"
        text last "Last name"
        text phone "Phone number"
        text headline "Role headline"
        text linkedin_url "LinkedIn URL"
        text github_url "GitHub URL"
        text portfolio_url "Portfolio URL"
        timestamptz created_at "Created timestamp"
        timestamptz updated_at "Updated timestamp"
    }

    user_preferences {
        uuid id PK "gen_random_uuid()"
        text firebase_uid UK "Unique verified Firebase UID"
        text_array roles "Target job roles"
        text_array locations "Target locations"
        text_array roletype "Employment types"
        text seniority "Junior | Mid | Senior | Lead"
        text workplace_type "Remote | Hybrid | Onsite"
        text_array skills_inc "Preferred skills"
        int salary_amt "Target salary"
        text salary_curr "INR | USD"
        timestamptz updated_at "Updated timestamp"
    }

    user_resumes {
        uuid id PK "gen_random_uuid()"
        text firebase_uid UK "Unique verified Firebase UID"
        boolean is_default "Primary resume flag"
        text filename "Document filename"
        jsonb work_experience "Experience JSONB"
        jsonb education "Education JSONB"
        jsonb projects "Projects JSONB"
        text_array skills "Skills list"
        text raw_text "Plain text content"
        timestamptz uploaded_at "Upload timestamp"
    }
```

### RLS & Indexing Strategy (`schema.sql`)
* **Indexes:** `idx_jobs_embedding` (`USING hnsw (embedding vector_cosine_ops)`), `idx_jobs_title_gin` (GIN full-text), `idx_jobs_active` (partial index `WHERE is_deleted = false`), `idx_jobs_workplace_loc`, `idx_jobs_created_at`, and unique B-tree indexes on `firebase_uid`.
* **Row-Level Security:**
  * `public.jobs`: `FOR SELECT USING (is_deleted = false)` for public reads; `service_role` for all writes.
  * `public.candidates`, `public.match_evaluations`, `public.applications`: `service_role` only.
  * `public.user_profiles`, `public.user_preferences`, `public.user_resumes`: `service_role` only (all `Anon full access` policies dropped); client requests must traverse FastAPI `/api/user/*` with verified Firebase ID tokens.

---

## 7. Operational State Machine Diagrams

### 7.1. Async Circuit Breaker (`backend/core/resilience.py`)

```mermaid
stateDiagram-v2
    [*] --> closed : "Initialization (Gauge=0)"

    closed --> closed : "record_success() -> failure_count=0"
    closed --> open : "record_failure() -> failure_count >= fail_max (5)"

    state open {
        [*] --> FastFail : "is_open == True (Gauge=2)"
        FastFail --> FastFail : "Route immediately to Algorithmic ATS fallback"
    }

    open --> half_open : "elapsed > reset_timeout (20s, Gauge=1)"

    state half_open {
        [*] --> ProbeTrial : "Allow single upstream LLM call"
        ProbeTrial --> TrialSuccess : "Upstream responds 200"
        ProbeTrial --> TrialFailure : "Upstream errors / times out"
    }

    TrialSuccess --> closed : "record_success() (Gauge=0)"
    TrialFailure --> open : "record_failure() -> reset timer"
```

### 7.2. Managed Scraper Sync Coordinator (`backend/services/ingestion_orchestrator.py`)

```mermaid
stateDiagram-v2
    [*] --> IDLE : "SyncCoordinator instantiated"

    IDLE --> SYNCING : "execute_sync() acquires asyncio.Lock()"
    SYNCING --> SYNCING : "Concurrent trigger -> HTTP 409 Conflict"

    state SYNCING {
        [*] --> AggregatePortals : "JobAggregator.aggregate_all()"
        AggregatePortals --> SaveAtomicSnapshot : "save_snapshot_atomic()"
        SaveAtomicSnapshot --> EmbedRecords : "EmbeddingEngine (384-d ONNX)"
        EmbedRecords --> UpsertSupabase : "JobRepository.upsert_jobs_bulk(100/batch)"
    }

    SYNCING --> IDLE : "Success (last_status=SUCCESS, lock released)"
    SYNCING --> IDLE : "Error (last_status=FAILED, lock released)"
```

### 7.3. Candidate Job Application Pipeline Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Saved : "Bookmarked from /explore or /matches"

    Saved --> Applied : "Application submitted"
    Saved --> Archived : "Discarded by candidate"

    Applied --> Interview : "Recruiter outreach / interview scheduled"
    Applied --> Rejected : "Application declined"

    Interview --> Interview : "Subsequent technical/leadership rounds"
    Interview --> Offer : "Offer extended"
    Interview --> Rejected : "Rejected post-interview"

    Offer --> Accepted : "Offer accepted"
    Offer --> Declined : "Offer declined"

    Accepted --> [*]
    Declined --> [*]
    Rejected --> [*]
    Archived --> [*]
```

---

## 8. Security, Zero-Trust & Observability Architecture

### 8.1. Security Controls (`backend/core/`)
* **Firebase JWT Verification (`auth.py`):** `FirebaseTokenVerifier.extract_uid()` verifies `Authorization: Bearer <jwt>` RS256 signatures, `exp`/`iat`/`sub` claims, `aud=FIREBASE_PROJECT_ID`, and `iss=https://securetoken.google.com/<project_id>` using cached Google SecureToken X.509 certificates. In `APP_ENV=production`, unverified `X-Firebase-UID` headers and certificate-fetch failures fail closed (`guest_user` -> HTTP `401`).
* **Admin & CRM Authorization (`auth.py` & `admin_ingestion.py`):** `verify_admin_key_value()` and `verify_crm_admin_access()` enforce constant-time `hmac.compare_digest` comparison against `SCRAPER_ADMIN_KEY` / `ADMIN_API_KEY` and fail closed when secrets are unset. CSV exports neutralize formula prefixes (`=`, `+`, `-`, `@`, `\t`, `\r`).
* **Trusted-Proxy Rate Limiting (`rate_limit.py`):** `SlidingWindowRateLimiter` uses a `threading.Lock()` and only reads `X-Forwarded-For` / `X-Real-IP` when `TRUST_PROXY_HEADERS=true` and `request.client.host` matches `TRUSTED_PROXY_CIDRS` (`127.0.0.1/32,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16`).
* **Security Headers & Frame Isolation (`telemetry.py`):** Emits HSTS, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy`, CSP (`object-src 'none'`, `base-uri 'self'`), and scopes `X-Frame-Options: SAMEORIGIN` (`frame-ancestors 'self'`) exclusively to `/resume-engine*` and `/cover-letter-builder*`, returning `DENY` / `'none'` on all other routes.
* **PII Log Redaction (`telemetry.py`):** `PIIRedactionFilter` + `JSONFormatter` scrub emails, phone numbers, SSNs, LinkedIn profile URLs, street addresses, Bearer tokens, `nvapi-*` keys, `sb_publishable_*` keys, and blocked fields (`resume_text`, `cover_letter`, `raw_resume_text`, `password`, `api_key`, `token`).

### 8.2. Prometheus Metrics, Alerts & Probes
* **Health Probes (`backend/api/v1/health.py`):**
  * `GET /healthz`: Zero-dependency liveness check returning process PID.
  * `GET /readyz`: Probes Supabase (`jobs` table with `1.5s` timeout), verifies FastEmbed 384-d vector output (`503 not_ready` if model unavailable; `200 degraded` if Supabase is disconnected/timed out), and reports `nvidia_api_key` configuration status.
* **Metrics (`backend/core/telemetry.py` & `monitoring/alerts.yml` & `monitoring/grafana_dashboard.json`):**
  * `http_request_duration_seconds`, `dependency_errors_total`, `llm_fallback_total`, `circuit_breaker_state`, `supabase_failures_total`, `supabase_query_duration_seconds`, `cache_operations_total`, `scraper_failure_total`, `scraper_jobs_fetched_total{scraper=...}`, `scraper_dlq_rejected_total{scraper=...}`, `embedding_fallback_total`.

---

## 9. Deployment Topologies & CI/CD Pipelines

* **Docker 3-Stage Build (`Dockerfile`):**
  1. `node:20-alpine`: Builds Next.js static export into `/frontend/out`.
  2. `python:3.11-slim-bookworm`: Compiles Python wheels into `/install`.
  3. `python:3.11-slim-bookworm` runtime: Copies `backend/`, `main.py`, `frontend/out/`, `frontend/public/`, creates writable `/app/data`, drops privileges to `USER 10001:10001`, exposes `8000` with `/healthz` `HEALTHCHECK`, and starts `uvicorn app:app --app-dir /app/backend --workers 1 --proxy-headers`.
* **Vercel Serverless (`backend/api/index.py`):** Exports the identical `backend.app.app` instance.
* **GitHub Workflows (`.github/workflows/`):**
  * `devsecops_ci.yml`: Bandit SAST, `pip-audit`, `pip-licenses`, Node frontend build, `pytest tests/unit tests/integration -v --tb=short`, Docker build + Trivy scan, and ephemeral container smoke verification.
  * `scrape_cron.yml` (every 3 hours) & `scraper.yml` (daily): Executes `python backend/workers/job_sync_worker.py`.
  * `deploy_pages.yml`: Builds `frontend/out` and deploys static assets to GitHub Pages.
