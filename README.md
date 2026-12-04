# 🌿 getArole AI — Enterprise Job Discovery & Intelligent Talent Evaluation Platform

<div align="center">

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-16a34a.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-15803d.svg)](https://fastapi.tiangolo.com)
[![Next.js 16](https://img.shields.io/badge/Next.js-16.3.4_(React_19)-000000.svg)](https://nextjs.org/)
[![ONNX Runtime](https://img.shields.io/badge/FastEmbed-Local_ONNX_384d-0f766e.svg)](https://onnxruntime.ai/)
[![NVIDIA NIM](https://img.shields.io/badge/NVIDIA_NIM-Llama_3.1_70B-76b900.svg)](https://build.nvidia.com/)
[![Supabase pgvector](https://img.shields.io/badge/Supabase-pgvector_HNSW-3ecf8e.svg)](https://supabase.com/)
[![Test Suite](https://img.shields.io/badge/Tests-136_Passed_|_0_Failed-success.svg)](tests/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**Autonomous Multi-Portal Job Harvesting, Zero-Cost Local Vector Retrieval, and Dual-Pass 70B AI Recruiter Screening with Multi-Tier Defensive Fallbacks.**

*Architected & Built by **Hemasai Vattikuti** (VIT-AP 2027)*

[Overview](#-overview) • [System Architecture](#-system-architecture) • [System Design & UML](#-system-design--uml-specifications) • [Key Features](#-key-features) • [SLO Targets & Observability](#-slo-targets-observability--fallback-matrix) • [Quickstart](#-quickstart) • [API Reference](#-api-reference) • [License](#-license)

</div>

---

## 🚀 Overview

**getArole AI** is an enterprise-grade talent discovery and candidate fit evaluation platform engineered for modern technical hiring ecosystems.

Traditional hiring platforms suffer from brittle scrapers, recurring cloud embedding bills, opaque single-prompt LLM outputs, and single points of failure. getArole AI addresses these challenges through a clean modular architecture:

1. **Zero-Cost Local Vectorization (`BAAI/bge-small-en-v1.5`):** Computes 384-dimensional dense vectors locally on CPU via **FastEmbed ONNX**, bypassing external embedding API costs and rate limits.
2. **5-Dimensional AI Screening & Drafter-Reviewer Pipeline:** Evaluates candidates against a weighted 5D rubric via **NVIDIA NIM (`meta/llama-3.1-70b-instruct`)** with clamped score validation and a two-pass Drafter-Reviewer tailoring workflow.
3. **Multi-Tier Defensive Fallbacks:** Client fetching, API routing, database queries, LLM reasoning, document parsing, and scraper ingestion each implement deterministic fail-safes without inventing synthetic job records.
4. **Clean Modular Backend & Next.js 16.3.4 Static SPA:** Single canonical FastAPI application factory (`backend/app.py`) serving a statically exported Next.js 16.3.4 + React 19 interface (`frontend/out/`) across local, Docker, and Vercel runtimes.

---

## 🏗️ System Architecture

```text
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                     CLIENT TIER (Next.js 16.3.4 Static Export + React 19)              │
│  Explore (/explore) • Dashboard (/dashboard) • Matches (/matches) • Profile (/profile) │
│  Resume Builder (/resume-builder) • Cover Letter (/cover-letter) • Admin CRM (/crm)    │
│  Services: jobsApi, profileApi, screeningApi • Hooks: useJobs, useProfile, useScreening│
└───────────────────────────────────────────┬────────────────────────────────────────────┘
                                            │ HTTPS / REST (Authorization: Bearer <JWT>)
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        UNIFIED ASGI GATEWAY (backend/app.py:create_app)                │
│  RequestIDMiddleware (UUIDv4, Prometheus, CSP/HSTS, SAMEORIGIN on builder iframes)     │
│  SlidingWindowRateLimiter (trusted proxy CIDR guard) • Fail-closed Admin/User Auth     │
│  Probes: /healthz (Liveness) • /readyz (Readiness) • /metrics (Prometheus)             │
└───────┬───────────────────────────────────┬────────────────────────────────────┬───────┘
        │                                   │                                    │
        ▼                                   ▼                                    ▼
┌──────────────────┐               ┌──────────────────┐                ┌──────────────────┐
│ INGESTION ENGINE │               │  SEMANTIC VECTOR │                │   AI REASONING   │
│ JobAggregator    │               │  DocumentExtractor│               │ CircuitBreaker   │
│ SyncCoordinator  │               │  (PyMuPDF / DOCX)│                │ NvidiaLLMService │
│ Greenhouse, Lever│               │  EmbeddingEngine │                │ (Llama 3.1 70B)  │
│ Ashby, LinkedIn, │               │  FastEmbed ONNX  │                │ 2-Pass Drafter/  │
│ Internshala,     │               │  384-d Cosine    │                │ Reviewer + Clamped│
│ Unstop + Worker  │               │  Ranker          │                │ Algorithmic ATS  │
└───────┬──────────┘               └────────┬─────────┘                └────────┬─────────┘
        │                                   │                                   │
        └───────────────────────────────────┼───────────────────────────────────┘
                                            ▼
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                    PERSISTENCE & CACHING (Supabase PostgreSQL 15 + Memory)             │
│  Supabase pgvector (384-d HNSW) • service_role RLS on User PII & Recruiter Tables      │
│  L1MemoryCache (15s TTL + Stampede Lock) • Atomic Disk Snapshots (data/jobs.json)      │
│  Per-User Async Mutex Registry (get_user_lock, LRU Max 5,000)                          │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

### Repository Topology

```text
job_finder/
├── main.py                              # Local Uvicorn launcher importing backend/app.py
├── Dockerfile                           # 3-stage build (Node 20 -> Python 3.11 wheels -> UID 10001)
├── pyproject.toml                       # Python >=3.11 & pytest configuration
├── backend/
│   ├── app.py                           # Canonical FastAPI factory (create_app, lifespan)
│   ├── api/
│   │   ├── index.py                     # Vercel serverless ASGI export
│   │   └── v1/                          # router, health, jobs, profiles, resumes, screening, admin_ingestion, pages
│   ├── core/                            # config, auth, rate_limit, resilience, telemetry
│   ├── domain/                          # job, candidate, evaluation (Pydantic v2 domain models)
│   ├── services/                        # job_discovery_service, profile_service, resume_service, semantic_matcher, ai_evaluation_service, ingestion_orchestrator
│   ├── infrastructure/
│   │   ├── connectors/                  # aggregator, base, normalizer, stealth, greenhouse, lever, ashby, internshala, linkedin, unstop, workday, indian_it
│   │   ├── llm/                         # nvidia_nim_client.py
│   │   └── persistence/                 # supabase_client, cache_store, job_repository, candidate_repository, schema.sql
│   └── workers/                         # job_sync_worker.py (5-stage CLI cron worker)
├── frontend/
│   ├── src/                             # Next.js 16.3.4 App Router pages, components, services, hooks, providers, lib
│   └── public/                          # Static assets & hardened resume-engine / cover-letter-builder
├── monitoring/                          # alerts.yml & grafana_dashboard.json
├── docs/                                # SDD, FMEA, Audit, UML PNGs, .docx generator
└── tests/                               # 136 tests across unit/ (49), integration/ (81), e2e/ (6)
```

---

## 📄 System Design & UML Specifications

Enterprise architecture documentation and 10 high-resolution UML/C4 diagrams are published in [`docs/`](docs/):

* **Documentation Index:** [`docs/README.md`](docs/README.md)
* **Executive Word Specification (`.docx`):** [`docs/getArole_Complete_System_Architecture_and_UML.docx`](docs/getArole_Complete_System_Architecture_and_UML.docx) *(generated by [`docs/generators/generate_executive_sdd_docx.py`](docs/generators/generate_executive_sdd_docx.py))*
* **Full System Design Document:** [`docs/SYSTEM_DESIGN_DOCUMENT.md`](docs/SYSTEM_DESIGN_DOCUMENT.md)
* **Failure Mode & Effects Analysis (FMEA):** [`docs/FAILURE_AND_FALLBACK_ANALYSIS.md`](docs/FAILURE_AND_FALLBACK_ANALYSIS.md)
* **Engineering Audit & Remediation Status:** [`docs/PROJECT_AUDIT_2026-12-02.md`](docs/PROJECT_AUDIT_2026-12-02.md)

### Included UML & C4 Diagrams
1. **System Context Diagram** (C4 Level 1: Candidate, Recruiter, Admin, External Systems)
2. **Container & Component Architecture** (C4 Level 2: 6 decoupled subsystems)
3. **Job Discovery & Multi-Tier Retrieval Sequence Flow** (L1 Cache ➔ Supabase ➔ Disk ➔ Client Fallback)
4. **Resume Upload, Parsing & Local Vectorization Flow** (PyMuPDF / DOCX + FastEmbed ONNX)
5. **5-Dimensional AI Screening & Drafter-Reviewer Flow** (NVIDIA NIM 70B + Circuit Breaker)
6. **Multi-Source Scraper Pipeline & DLQ Flow** (`asyncio.Lock` + jitter backoff + DLQ)
7. **Entity-Relationship Diagram (ERD)** (7 Supabase PostgreSQL tables + `pgvector` HNSW)
8. **Async Circuit Breaker State Machine** (`CLOSED` ➔ `OPEN` ➔ `HALF-OPEN`)
9. **Scraper Sync Engine State Machine** (`IDLE` ➔ `SYNCING` ➔ `IDLE`)
10. **Candidate Job Application Pipeline Lifecycle** (Kanban state transitions)

---

## ✨ Key Features

### 1. 🔍 Autonomous Multi-Portal Scraper Cluster & Scheduled Worker
* **Live Aggregator (`JobAggregator`):** Queries Greenhouse, Lever, Ashby, Internshala, LinkedIn, and Unstop with full-jitter exponential backoff, payload sanity validation (`>=50%` valid records), city-aware deduplication (`company_title_city`), and Prometheus telemetry (`scraper_jobs_fetched_total`, `scraper_dlq_rejected_total`, `scraper_failure_total`).
* **Scheduled CLI Worker (`backend/workers/job_sync_worker.py`):** Invoked by GitHub Actions (`.github/workflows/scrape_cron.yml` every 3 hours and `.github/workflows/scraper.yml` daily) across 5 streaming stages (Workday, Indian IT, Greenhouse, Ashby, Lever), persisting checkpoints, quarantining invalid records to `dlq_rejected_records.jsonl`, and running soft stale reaping (`reap_stale_jobs_soft`, 45-day threshold) only when persistence succeeds (`cumulative_saved > 0`).

### 2. 🧠 Zero-Cost Local Vector Search Engine
* Runs **FastEmbed ONNX Runtime** (`BAAI/bge-small-en-v1.5`, 384 dimensions) locally on CPU (`EmbeddingEngine`).
* Powers `POST /api/match-resume` (returning `matched_jobs` ranked via `CosineRanker`) and batch job embedding against Supabase `pgvector` HNSW (`vector_cosine_ops`).
* Emits `embedding_fallback_total` and `dependency_errors_total{dependency="fastembed"}` metrics and degrades safely to zero-vectors on runtime failures.

### 3. 🎯 5-Dimensional AI Recruiter Screening & Two-Pass Tailoring
* Scores candidate resumes against target Job Descriptions across five weighted dimensions:
  * **Skills Match (30%)** • **Experience Alignment (25%)** • **Culture & Workplace Fit (15%)** • **Location Synergy (15%)** • **Career Growth (15%)**
* Clamps all LLM scores via `_parse_clamped_score()` to `[0.0, 10.0]` and guards streaming via `a_stream_chat()` circuit-breaker checks.
* Includes bulk recruiter screening (`POST /api/v1/screener/screen`, 1–50 `.pdf` files, 10 MB per-file cap, rate-limited) and two-pass Drafter-Reviewer tailoring (`POST /api/ai/tailor-application-drafter-reviewer`).

### 4. 🛡️ Enterprise Defense-in-Depth
* **RS256 Firebase JWT Verification (`FirebaseTokenVerifier`):** Verifies Firebase ID tokens against Google SecureToken X.509 certificates; fails closed in `APP_ENV=production` (rejects unverified `X-Firebase-UID` headers).
* **Fail-Closed Admin & CRM Access:** `verify_admin_key_value()` and `verify_crm_admin_access()` use constant-time `hmac.compare_digest` against `SCRAPER_ADMIN_KEY`/`ADMIN_API_KEY` and fail closed when unconfigured; CSV exports neutralize formula injection (`_csv_safe`).
* **Trusted-Proxy Rate Limiting (`SlidingWindowRateLimiter`):** Thread-safe sliding window rate limiter (10–25 req/min on AI/resume endpoints) honoring `X-Forwarded-For` / `X-Real-IP` only when `TRUST_PROXY_HEADERS=true` and peer IP matches `TRUSTED_PROXY_CIDRS`.
* **Security Headers & PII Redaction (`RequestIDMiddleware`, `PIIRedactionFilter`):** Emits UUIDv4 `X-Request-ID`, CSP, HSTS, `X-Content-Type-Options: nosniff`, scopes `X-Frame-Options: SAMEORIGIN` strictly to `/resume-engine` and `/cover-letter-builder` (`DENY` elsewhere), and redacts emails, phones, SSNs, tokens, and resume payloads from structured JSON logs.
* **PostgreSQL Least-Privilege RLS (`schema.sql`):** Public anonymous reads are scoped to active `jobs` (`is_deleted = false`); `user_profiles`, `user_preferences`, `user_resumes`, `candidates`, `match_evaluations`, and `applications` are restricted to backend `service_role`.

---

## 📊 SLO Targets, Observability & Fallback Matrix

> **Note:** Latency and availability figures below represent **engineering target SLOs** instrumented via Prometheus (`/metrics`) and `monitoring/alerts.yml` rather than live production SLA measurements. Measured local verification is documented in [Automated Verification](#-automated-verification).

| Endpoint / Subsystem | Target SLO (p50 / p95) | Observability Signal | Automated Fallback Behavior |
| :--- | :---: | :--- | :--- |
| **`GET /healthz` (Liveness)** | Target: `<5ms` | `http_request_duration_seconds` | Process restart via container `HEALTHCHECK` / orchestrator |
| **`GET /readyz` (Readiness)** | Target: `<50ms` | Supabase probe + 384-d FastEmbed check | Returns `200 degraded` if Supabase offline; `503 not_ready` if FastEmbed fails |
| **`GET /api/jobs` (L1 Cache)** | Target: `<15ms` (L1 hit) | `cache_operations_total`, `supabase_query_duration_seconds` | L1 Cache (15s TTL) ➔ Supabase (2.5s timeout) ➔ Rest/Disk (`data/jobs.json`) ➔ Explicit UI error |
| **`POST /api/match-resume`** | Target: `<100ms` (cached pool) | `embedding_fallback_total` | PyMuPDF ➔ DOCX XML ➔ UTF-8 decode; zero-vector guard if ONNX unavailable |
| **`POST /api/ai/deep-evaluate`** | Target: `<2.5s` | `circuit_breaker_state`, `llm_fallback_total` | `CircuitBreaker` (`fail_max=5`, `reset_timeout=20s`) ➔ Deterministic 5D Algorithmic ATS |

---

## 🛠️ Tech Stack

| Domain | Technologies |
| :--- | :--- |
| **Frontend SPA** | [Next.js 16.3.4](https://nextjs.org/) (App Router, Static Export), [React 19.2.8](https://react.dev/), Tailwind CSS v4 |
| **State & HTTP** | [TanStack React Query v5](https://tanstack.com/query), [Zustand v5](https://zustand-demo.pmnd.rs/), Axios |
| **Backend API** | [FastAPI 0.115+](https://fastapi.tiangolo.com/) + [Uvicorn](https://www.uvicorn.org/) (Python 3.11+) |
| **Vector Embeddings** | [FastEmbed ONNX](https://github.com/qdrant/fastembed) (`BAAI/bge-small-en-v1.5`, 384-d) |
| **AI Reasoning** | [NVIDIA NIM](https://build.nvidia.com/) (`meta/llama-3.1-70b-instruct`) |
| **Document Parsing** | [PyMuPDF](https://pymupdf.readthedocs.io/) (`fitz`) + OpenXML DOCX + UTF-8 fallback |
| **Database & Vector Index** | [Supabase PostgreSQL 15](https://supabase.com/) (`pgvector` HNSW, RLS) |
| **Auth & Security** | [Firebase Auth](https://firebase.google.com/docs/auth) + `PyJWT[crypto]` RS256 Google X.509 cert verification |
| **Observability** | Prometheus (`/metrics`), `monitoring/alerts.yml`, `monitoring/grafana_dashboard.json`, JSON logs |

---

## 🚀 Quickstart

### Prerequisites
* Python 3.11+
* Node.js 20+ & npm
* Supabase project with `pgvector` enabled and `backend/infrastructure/persistence/schema.sql` applied
* NVIDIA NIM API Key ([build.nvidia.com](https://build.nvidia.com/))

### 1. Clone & Setup Backend
```bash
git clone https://github.com/hemasaivattikuti25/getArole.git
cd getArole

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure Environment Variables
Create a `.env` file in the repository root:
```bash
# Runtime Environment ("development" | "testing" | "production")
APP_ENV="development"

# NVIDIA NIM AI Reasoning
NVIDIA_NIM_API_KEY="nvapi-your-key-here"

# Supabase Persistence (use service_role key on backend for RLS-protected tables)
SUPABASE_URL="https://your-project.supabase.co"
SUPABASE_SERVICE_ROLE_KEY="your-service-role-key"
SUPABASE_KEY="your-service-role-or-anon-key"

# Firebase JWT Audience Verification
FIREBASE_PROJECT_ID="your-firebase-project-id"

# Fail-Closed Admin Key for /api/scrape and /api/admin/*
SCRAPER_ADMIN_KEY="your-secure-admin-token"
```

### 3. Build Frontend Static Export
```bash
cd frontend
npm ci
npm run build
cd ..
```
*(Exports static Next.js routes and assets into `frontend/out/`.)*

### 4. Automated Verification
```bash
./venv/bin/pytest -q --tb=short
```
Verified test pyramid (**136 passed, 0 failed**):
* `tests/unit/` — **49 passed** (5D Drafter-Reviewer, extraction quality, scraper resilience, SDET hardening)
* `tests/integration/` — **81 passed** (API edge cases, architecture hardening, OWASP security, CRM access, audit compliance, pre-release regression)
* `tests/e2e/` — **6 passed** (UI layout & utility regression specs)

### 5. Launch Locally or via Docker
```bash
# Local development server
./venv/bin/python main.py

# Or production 3-stage hardened container (UID 10001, --workers 1)
docker build -t getarole-api:latest .
docker run -p 8000:8000 --env-file .env getarole-api:latest
```
Open **[http://localhost:8000](http://localhost:8000)** in your browser.

---

## 📖 API Reference

### SRE & Health Endpoints
* `GET /healthz` — Zero-dependency liveness probe returning `{"status": "alive", "pid": ...}`.
* `GET /readyz` — Deep readiness probe validating Supabase connectivity, FastEmbed 384-d inference, and `NVIDIA_NIM_API_KEY` presence.
* `GET /metrics` — Prometheus exposition endpoint.

### Job Discovery & Resume Matching
* `GET /api/jobs` (alias: `GET /api/v1/jobs`) — Pre-pagination filtering (`query`, `location`, `city`, `category`, `workplace_type`, `limit`, `offset`).
* `GET /api/jobs/{job_id}` (alias: `GET /api/v1/jobs/{job_id}`) — Single job detail lookup.
* `POST /api/match-resume` / `POST /api/parse-resume` (aliases: `POST /api/v1/resumes/match`, `POST /api/v1/resumes/parse`) — Multipart `.pdf`/`.docx`/`.txt` upload (10 MB limit, 10 req/min); returns `candidate_profile`, `resume_text`, and cosine-ranked `matched_jobs`.

### AI Screening & Tailoring
* `POST /api/v1/screener/screen` (alias: `POST /api/v1/screening/batch`) — Bulk recruiter PDF screening (1–50 `.pdf` files, 10 MB/file, 10 req/min).
* `POST /api/ai/deep-evaluate` (alias: `POST /api/v1/screening/evaluate`) — 5-dimensional candidate evaluation with circuit-breaker fallback.
* `POST /api/ai/tailor-application-drafter-reviewer` (alias: `POST /api/v1/screening/tailor`) — Two-pass Drafter-Reviewer bullet and cover letter synthesis.
* `POST /api/ai/architect-resume` — Structured ATS resume summary & skill section generation.
* `POST /api/enhance-bullet`, `POST /api/ai/suggest-skills`, `POST /api/ai/generate-summary`, `POST /api/ai/tailor-resume`, `POST /api/ai/polish-cover-letter`, `POST /api/generate-cover-letter` (SSE).

### Authenticated User & Fail-Closed Admin Endpoints
* `GET/POST/PATCH /api/user/profile` (also `/api/v1/profile`), `GET/POST /api/user/preferences`, `GET/POST /api/user/resume`, `DELETE /api/user/account` (also `/api/v1/account`) — Require verified identity (`Authorization: Bearer <Firebase JWT>` in production).
* `POST /api/scrape`, `GET /api/candidates` (`/api/v1/admin/candidates`), `GET /api/candidate/{cand_id}`, `GET /api/admin/crm/users`, `GET /api/admin/crm/export.csv`, `GET /api/admin/sync-status` (`/api/v1/admin/sync-status`), `POST /api/admin/sync-jobs` (`/api/v1/admin/sync`) — Protected by fail-closed `X-Admin-Key` verification.

---

## 👤 Author & Maintainer

**Hemasai Vattikuti**
* B.Tech Computer Science & Engineering (Batch 2027) · VIT-AP University
* Creator & Lead System Architect — getArole AI
* GitHub: [@hemasaivattikuti25](https://github.com/hemasaivattikuti25)

---

## 📄 License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.
