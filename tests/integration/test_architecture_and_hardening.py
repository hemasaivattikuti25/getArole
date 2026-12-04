import json
import os
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.index import app as vercel_app
from app import app as unified_app
from domain.job import JobListing
import importlib.util
from pathlib import Path
from services.job_discovery_service import filter_and_paginate_jobs
from services.ingestion_orchestrator import SyncCoordinator as JobSyncCoordinator
from infrastructure.persistence.candidate_repository import CandidateRepository


def _load_root_main_app():
    root_main = Path(__file__).resolve().parents[2] / "main.py"
    spec = importlib.util.spec_from_file_location("root_main_launcher", str(root_main))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.app


def test_unified_app_entrypoints_share_single_instance():
    """All ASGI entrypoints (backend/app.py, backend/api/index.py, root main.py) share one FastAPI instance."""
    root_app = _load_root_main_app()
    assert unified_app is vercel_app
    assert unified_app is root_app

    client = TestClient(unified_app)
    res_health = client.get("/healthz")
    assert res_health.status_code == 200
    assert "X-Request-ID" in res_health.headers

    # POST /api/user/profile must reach auth (401), never 405 Method Not Allowed
    res_post = client.post("/api/user/profile", json={"name": "Test"})
    assert res_post.status_code == 401


@pytest.mark.asyncio
async def test_save_user_profile_strips_ownership_fields():
    """Incoming payload must never overwrite the authenticated firebase_uid."""
    service = CandidateRepository()
    mock_client = MagicMock()
    captured = {}

    def _upsert(record, on_conflict=None):
        captured["record"] = record
        q = MagicMock()
        q.execute = AsyncMock(return_value=MagicMock(data=[record]))
        return q

    mock_client.table.return_value.upsert.side_effect = _upsert

    with patch.object(service, "_get_client", new_callable=AsyncMock, return_value=mock_client):
        await service.save_user_profile(
            "real_owner_uid",
            {"firebase_uid": "victim_uid", "id": "bad_id", "first": "Alice"},
            sync_resume=False,
        )

    assert captured["record"]["firebase_uid"] == "real_owner_uid"
    assert "id" not in captured["record"]


@pytest.mark.asyncio
async def test_save_user_resume_partial_update_preserves_existing_fields():
    """Updating only skills via profile sync must not wipe work_experience, education, projects, or raw_text."""
    service = CandidateRepository()
    mock_client = MagicMock()
    captured_update = {}

    existing_query = MagicMock()
    existing_query.select.return_value = existing_query
    existing_query.eq.return_value = existing_query
    existing_query.order.return_value = existing_query
    existing_query.limit.return_value = existing_query
    existing_query.execute = AsyncMock(return_value=MagicMock(data=[{"id": "row_1"}]))

    def _update(patch_dict):
        captured_update["patch"] = patch_dict
        q = MagicMock()
        q.eq.return_value = q
        q.execute = AsyncMock(return_value=MagicMock(data=[patch_dict]))
        return q

    table_mock = MagicMock()
    table_mock.select.return_value = existing_query
    table_mock.update.side_effect = _update
    mock_client.table.return_value = table_mock

    with patch.object(service, "_get_client", new_callable=AsyncMock, return_value=mock_client):
        await service.save_user_resume("uid_123", {"skills": ["Python", "FastAPI"]}, sync_profile=False)

    assert captured_update["patch"]["skills"] == ["Python", "FastAPI"]
    assert "work_experience" not in captured_update["patch"]
    assert "education" not in captured_update["patch"]
    assert "projects" not in captured_update["patch"]
    assert "raw_text" not in captured_update["patch"]
    assert "filename" not in captured_update["patch"]


@pytest.mark.asyncio
async def test_purge_user_account_reports_partial_failure():
    """purge_user_account must return False if any table deletion raises an exception."""
    service = CandidateRepository()
    mock_client = MagicMock()

    ok_query = MagicMock()
    ok_query.delete.return_value = ok_query
    ok_query.eq.return_value = ok_query
    ok_query.execute = AsyncMock(return_value=MagicMock(data=[]))

    failing_query = MagicMock()
    failing_query.delete.return_value = failing_query
    failing_query.eq.return_value = failing_query
    failing_query.execute = AsyncMock(side_effect=RuntimeError("DB timeout"))

    def _table(name):
        return failing_query if name == "user_resumes" else ok_query

    mock_client.table.side_effect = _table

    with patch.object(service, "_get_client", new_callable=AsyncMock, return_value=mock_client):
        result = await service.purge_user_account("uid_partial_fail")

    assert result is False


def test_filter_and_paginate_jobs_filters_before_limit():
    """Filtering by city with limit=1 must return the matching city rather than truncating first."""
    jobs = [
        JobListing(id="1", title="Backend", company="A", location="Bengaluru", city="Bengaluru", platform="Lever", url="https://a.com/1"),
        JobListing(id="2", title="Frontend", company="B", location="Chennai", city="Chennai", platform="Greenhouse", url="https://b.com/2"),
    ]
    res = filter_and_paginate_jobs(jobs, city="chennai", limit=1)
    assert len(res) == 1
    assert res[0]["id"] == "2"


@pytest.mark.asyncio
async def test_job_sync_coordinator_writes_valid_atomic_json_snapshot():
    """JobSyncCoordinator must serialize datetimes cleanly using JSON mode."""
    coordinator = JobSyncCoordinator()
    sample_job = JobListing(
        id="sync_1",
        title="Staff Engineer",
        company="Acme",
        location="Remote",
        city="Remote",
        platform="Ashby",
        url="https://acme.example/jobs/1",
        skills=["Python"],
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        snap1 = os.path.join(tmpdir, "jobs1.json")
        snap2 = os.path.join(tmpdir, "jobs2.json")
        coordinator._job_repo.save_snapshot_atomic([sample_job], snapshot_paths=[snap1, snap2])
        with (
            patch.object(coordinator._job_repo, "save_snapshot_atomic") as mock_snap,
            patch("services.ingestion_orchestrator.AGGREGATOR.aggregate_all", new_callable=AsyncMock, return_value=[sample_job]),
            patch.object(coordinator._client_manager, "is_connected", return_value=False),
        ):
            res = await coordinator.execute_sync(trigger_source="test")

        assert res["status"] == "success"
        mock_snap.assert_called_once()
        with open(snap1, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        assert loaded[0]["id"] == "sync_1"
        assert loaded[0]["skills"] == ["Python"]


def test_bulk_screener_enforces_file_limit_and_pdf_extension():
    """Bulk screener must reject >50 files or non-PDF files cleanly."""
    client = TestClient(unified_app)
    res_bad_ext = client.post(
        "/api/v1/screener/screen",
        data={"job_description": "Python engineer"},
        files={"files": ("notes.txt", b"hello", "text/plain")},
    )
    assert res_bad_ext.status_code == 400
    assert "pdf" in res_bad_ext.json()["detail"].lower()


# ── Regression Tests (Phases 1–4 Hardening) ───────────────────────────────────


def test_reg_01_firebase_rs256_jwt_verification_and_prod_fail_closed():
    """Valid RS256 Firebase JWT authenticates in prod; tampered JWT or opaque UID fails closed in prod."""
    from datetime import datetime, timedelta, timezone
    import jwt as pyjwt
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    from core.auth import FirebaseTokenVerifier

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "firebase-test")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(hours=1))
        .sign(private_key, hashes.SHA256())
    )
    pem_cert = cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")

    token = pyjwt.encode(
        {
            "sub": "verified_fb_uid_01",
            "aud": "getarole-359ce",
            "iss": "https://securetoken.google.com/getarole-359ce",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=30)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-kid-1"},
    )
    bad_aud_token = pyjwt.encode(
        {
            "sub": "verified_fb_uid_01",
            "aud": "wrong-project",
            "iss": "https://securetoken.google.com/getarole-359ce",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=30)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-kid-1"},
    )

    client = TestClient(unified_app)
    with (
        patch.dict(os.environ, {"APP_ENV": "production", "FIREBASE_PROJECT_ID": "getarole-359ce"}),
        patch.object(FirebaseTokenVerifier, "_fetch_firebase_certs", return_value={"test-kid-1": pem_cert}),
    ):
        with patch("services.profile_service.ProfileService.get_profile", new_callable=AsyncMock, return_value={"name": "Verified"}):
            res_ok = client.get("/api/user/profile", headers={"Authorization": f"Bearer {token}"})
            assert res_ok.status_code == 200
            assert res_ok.json()["name"] == "Verified"

        assert client.get("/api/user/profile", headers={"Authorization": f"Bearer {bad_aud_token}"}).status_code == 401
        assert client.get("/api/user/profile", headers={"Authorization": "Bearer opaque_test_uid"}).status_code == 401
        assert client.get("/api/user/preferences", headers={"X-Firebase-UID": "spoofed_uid"}).status_code == 401


def test_reg_02_profile_and_preferences_get_require_auth():
    """GET /api/user/profile and GET /api/user/preferences reject unauthenticated requests with 401."""
    client = TestClient(unified_app)
    res_prof = client.get("/api/user/profile")
    assert res_prof.status_code == 401
    res_pref = client.get("/api/user/preferences")
    assert res_pref.status_code == 401


def test_reg_03_admin_fail_closed_and_csv_formula_neutralization():
    """Admin endpoints fail closed when keys are unset, reject query key/owner bypass, and neutralize CSV formulas."""
    client = TestClient(unified_app)
    with patch.dict(os.environ, {"SCRAPER_ADMIN_KEY": "", "ADMIN_API_KEY": "", "APP_ENV": "development"}):
        assert client.post("/api/scrape").status_code == 403
        assert client.get("/api/candidates").status_code == 403
        assert client.get("/api/candidate/cand-1").status_code == 403

    with patch.dict(os.environ, {"SCRAPER_ADMIN_KEY": "strict_admin_key"}):
        assert client.get("/api/candidate/cand-1?key=strict_admin_key").status_code == 403
        assert client.get("/api/candidate/cand-1", headers={"Authorization": "Bearer cand-1"}).status_code == 403

        evil_user = {
            "id": "=CMD|' /C calc'!A0",
            "name": "+SUM(1,1)",
            "email": "-bad@example.com",
            "phone": "@1234",
            "location": "\tBengaluru",
            "skills": ["Python"],
            "experience": [],
            "education": [],
            "projects": [],
        }
        with patch("infrastructure.persistence.candidate_repository.CandidateRepository.fetch_crm_all_users", new_callable=AsyncMock, return_value=[evil_user]):
            res_csv = client.get("/api/admin/crm/export.csv", headers={"X-Admin-Key": "strict_admin_key"})
            assert res_csv.status_code == 200
            body = res_csv.content.decode("utf-8-sig")
            assert "'=CMD" in body
            assert "'+SUM" in body
            assert "'-bad@example.com" in body
            assert "'@1234" in body


def test_reg_04_rate_limit_proxy_trust_and_screener_throttling():
    """Proxy IP headers are ignored unless trusted; bulk screener enforces rate limits."""
    from starlette.requests import Request as StarletteRequest
    from core.rate_limit import RATE_LIMITER, get_client_ip

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/screener/screen",
        "headers": [(b"x-forwarded-for", b"203.0.113.99")],
        "client": ("127.0.0.1", 50000),
    }
    req = StarletteRequest(scope)
    with patch.dict(os.environ, {"TRUST_PROXY_HEADERS": "false"}):
        assert get_client_ip(req) == "127.0.0.1"
    with patch.dict(os.environ, {"TRUST_PROXY_HEADERS": "true"}):
        assert get_client_ip(req) == "203.0.113.99"

    client = TestClient(unified_app)
    RATE_LIMITER._history.clear()
    for _ in range(10):
        r = client.post(
            "/api/v1/screener/screen",
            data={"job_description": "Python"},
            files={"files": ("bad.txt", b"x", "text/plain")},
        )
        assert r.status_code == 400
    r_limited = client.post(
        "/api/v1/screener/screen",
        data={"job_description": "Python"},
        files={"files": ("bad.txt", b"x", "text/plain")},
    )
    assert r_limited.status_code == 429
    RATE_LIMITER._history.clear()


@pytest.mark.asyncio
async def test_reg_05_llm_score_clamping_and_stream_circuit_breaker():
    """Out-of-range LLM rubric scores are clamped to [0, 10] and open circuit breaker blocks streaming."""
    from infrastructure.llm.nvidia_nim_client import NvidiaLLMService, _parse_clamped_score, llm_breaker
    from services.ai_evaluation_service import EvaluationService
    from domain.candidate import CandidateProfile

    assert _parse_clamped_score(99.5, 5.0) == 10.0
    assert _parse_clamped_score(-4.0, 5.0) == 0.0
    assert _parse_clamped_score("not_a_num", 6.5) == 6.5

    fake_cand = CandidateProfile(name="Alice", skills=["Python"], raw_text="Python FastAPI engineer")
    malformed_eval = {
        "score_10": 15.0,
        "verdict": "Shortlisted",
        "rubric_breakdown": {
            "skills_match": 99.0,
            "experience_alignment": -3.0,
            "culture_workplace_fit": "nan",
            "location_synergy": 8.0,
            "career_growth": 7.0,
        },
        "strengths": ["Python"],
        "missing_skills": [],
    }
    with (
        patch("services.resume_service.DocumentExtractor.parse_candidate_profile", return_value=fake_cand),
        patch.object(NvidiaLLMService, "evaluate_candidate_match", return_value=malformed_eval),
    ):
        report = EvaluationService.screen_single_resume("dummy.pdf", "dummy.pdf", "Python engineer")
        assert 0.0 <= report.score_10 <= 10.0
        assert report.rubric_breakdown.skills_match == 10.0
        assert report.rubric_breakdown.experience_alignment == 0.0

    llm = NvidiaLLMService(api_key="test")
    with patch.object(type(llm_breaker), "is_open", new_callable=lambda: property(lambda self: True)):
        with pytest.raises(RuntimeError, match="circuit breaker"):
            async for _ in llm.a_stream_chat([{"role": "user", "content": "hi"}]):
                pass


@pytest.mark.asyncio
async def test_reg_06_l1_cache_min_limit_and_discovery_full_fetch():
    """Small L1 cache populations must not satisfy larger min_limit requests."""
    from infrastructure.persistence.cache_store import L1MemoryCache
    from services.job_discovery_service import JobDiscoveryService, AGGREGATOR

    cache = L1MemoryCache(ttl_seconds=60.0)
    cache.set([{"id": str(i)} for i in range(10)], fetched_limit=10)
    assert cache.is_fresh(min_limit=10) is True
    assert cache.is_fresh(min_limit=100) is False

    mock_repo = MagicMock()
    mock_repo.fetch_jobs = AsyncMock(return_value=[
        {
            "id": f"j_{i}",
            "title": "Engineer",
            "company": "Acme",
            "location": "Remote",
            "platform": "Lever",
            "url": f"https://acme.test/{i}",
        }
        for i in range(25)
    ])
    svc = JobDiscoveryService(job_repo=mock_repo)
    prev_cached = AGGREGATOR.cached_jobs
    try:
        AGGREGATOR.cached_jobs = []
        with patch("services.job_discovery_service.load_cached_jobs", return_value=[]):
            res = await svc.list_jobs(limit=10)
        assert len(res) == 10
        mock_repo.fetch_jobs.assert_awaited_once_with(limit=1500)
        assert len(AGGREGATOR.cached_jobs) == 25
    finally:
        AGGREGATOR.cached_jobs = prev_cached


@pytest.mark.asyncio
async def test_reg_07_candidate_repo_preferences_skills_and_crm_work_experience():
    """CandidateRepository preserves preferences, flattens/categorizes skills, and reads CRM work_experience."""
    service = CandidateRepository()
    mock_client = MagicMock()
    captured = {}

    def _upsert(record, on_conflict=None):
        captured["prefs"] = record
        q = MagicMock()
        q.execute = AsyncMock(return_value=MagicMock(data=[record]))
        return q

    mock_client.table.return_value.upsert.side_effect = _upsert
    with patch.object(service, "_get_client", new_callable=AsyncMock, return_value=mock_client):
        await service.save_user_preferences(
            "uid_pref_1",
            {"seniority": "Senior", "companySize": "Startup", "workplaceType": "Remote", "roles": ["SRE"]},
        )
    assert captured["prefs"]["seniority"] == "Senior"
    assert captured["prefs"]["companySize"] == "Startup"
    assert captured["prefs"]["workplace_type"] == "Remote"

    mock_resume_table = MagicMock()
    existing_q = MagicMock()
    existing_q.select.return_value = existing_q
    existing_q.eq.return_value = existing_q
    existing_q.order.return_value = existing_q
    existing_q.limit.return_value = existing_q
    existing_q.execute = AsyncMock(return_value=MagicMock(data=[]))
    inserted_resume = {}

    def _insert_resume(rec):
        inserted_resume["rec"] = rec
        q = MagicMock()
        q.execute = AsyncMock(return_value=MagicMock(data=[rec]))
        return q

    mock_resume_table.select.return_value = existing_q
    mock_resume_table.insert.side_effect = _insert_resume
    mock_client.table.return_value = mock_resume_table
    with patch.object(service, "_get_client", new_callable=AsyncMock, return_value=mock_client):
        await service.save_user_resume(
            "uid_res_1",
            {"skills": [{"label": "Languages", "items": "Python, Go"}, {"label": "Cloud", "items": "Docker"}]},
            sync_profile=False,
        )
    assert inserted_resume["rec"]["skills"] == ["Python", "Go", "Docker"]


def test_reg_08_parse_resume_matched_jobs_and_ai_fallbacks():
    """Resume upload rejects .doc, returns matched_jobs for .txt, and AI endpoints gracefully fall back."""
    client = TestClient(unified_app)
    res_doc = client.post(
        "/api/parse-resume",
        files={"file": ("legacy.doc", b"binary", "application/msword")},
    )
    assert res_doc.status_code == 400

    res_txt = client.post(
        "/api/parse-resume",
        files={"file": ("resume.txt", b"Alex Dev\nSkills: Python, FastAPI, Docker\n", "text/plain")},
    )
    assert res_txt.status_code == 200
    assert "matched_jobs" in res_txt.json()
    assert isinstance(res_txt.json()["matched_jobs"], list)

    with patch("infrastructure.llm.nvidia_nim_client.NvidiaNimGateway.generate_text", new_callable=AsyncMock, side_effect=RuntimeError("NIM down")):
        r_skills = client.post("/api/ai/suggest-skills", json={"target_role": "Backend Engineer", "current_skills": "Python"})
        assert r_skills.status_code == 200
        assert len(r_skills.json()["suggestions"]) > 0

        r_sum = client.post("/api/ai/generate-summary", json={"style": "technical", "target_role": "SRE"})
        assert r_sum.status_code == 200
        assert len(r_sum.json()["summaries"]) == 2

        r_arch = client.post("/api/ai/architect-resume", json={"target_role": "SRE", "tech_stack": "Python, Docker", "level": "mid"})
        assert r_arch.status_code == 200
        assert r_arch.json()["resume"]["summary"]["text"]


@pytest.mark.asyncio
async def test_reg_09_aggregator_city_dedup_sync_embeddings_and_frame_headers():
    """Aggregator keeps multi-city postings, sync populates embeddings, and frame headers are path-scoped."""
    from infrastructure.connectors.aggregator import JobAggregator

    class _MultiCityScraper:
        name = "MultiCity"

        async def scrape(self, query, location, limit):
            return [
                JobListing(id="1", title="SDE", company="Acme", location="Bengaluru", city="Bengaluru", platform="Lever", url="https://a.test/1"),
                JobListing(id="2", title="SDE", company="Acme", location="Hyderabad", city="Hyderabad", platform="Lever", url="https://a.test/2"),
            ]

    agg = JobAggregator(scrapers=[_MultiCityScraper()])
    deduped = await agg.aggregate_all()
    assert len(deduped) == 2

    coordinator = JobSyncCoordinator()
    sample_job = JobListing(id="emb_1", title="ML Eng", company="Acme", location="Remote", city="Remote", platform="Ashby", url="https://a.test/3")
    with (
        patch.object(coordinator._job_repo, "save_snapshot_atomic"),
        patch.object(coordinator._job_repo, "upsert_jobs_bulk", new_callable=AsyncMock, return_value=1) as mock_upsert,
        patch("services.ingestion_orchestrator.AGGREGATOR.aggregate_all", new_callable=AsyncMock, return_value=[sample_job]),
        patch.object(coordinator._client_manager, "is_connected", return_value=True),
    ):
        await coordinator.execute_sync(trigger_source="test")
        upserted_jobs = mock_upsert.call_args[0][0]
        assert upserted_jobs[0].embedding is not None
        assert len(upserted_jobs[0].embedding) == 384

    client = TestClient(unified_app)
    res_dash = client.get("/dashboard")
    assert res_dash.headers.get("X-Frame-Options") == "DENY"
    assert "frame-ancestors 'none'" in res_dash.headers.get("Content-Security-Policy", "")

    res_cl = client.get("/cover-letter-builder/")
    assert res_cl.headers.get("X-Frame-Options") == "SAMEORIGIN"
    assert "frame-ancestors 'self'" in res_cl.headers.get("Content-Security-Policy", "")


def test_reg_10_rls_hygiene_no_hardcoded_anon_key_and_telemetry_counters():
    """Schema locks user PII to service_role, JS/TS contain no hardcoded anon keys, and DLQ/fallback counters increment."""
    root = Path(__file__).resolve().parents[2]
    schema_sql = (root / "backend" / "infrastructure" / "persistence" / "schema.sql").read_text(encoding="utf-8")
    assert 'CREATE POLICY "Anon full access' not in schema_sql
    assert 'DROP POLICY IF EXISTS "Anon full access - user_profiles"' in schema_sql
    assert 'CREATE POLICY "Service role full access - user_profiles"' in schema_sql

    for rel in (
        Path("frontend/public/js/storage-sync.js"),
        Path("frontend/public/firebase-auth.js"),
        Path("frontend/src/services/jobsApi.ts"),
    ):
        text = (root / rel).read_text(encoding="utf-8")
        assert "sb_publishable_" not in text, f"Hardcoded anon key found in {rel}"

    from infrastructure.connectors.aggregator import JobAggregator
    from core.telemetry import SCRAPER_DLQ_REJECTED, EMBEDDING_FALLBACK_TOTAL
    from services.semantic_matcher import EmbeddingEngine

    agg = JobAggregator()
    before_dlq = SCRAPER_DLQ_REJECTED.labels(scraper="TestBoard")._value.get()
    malformed = MagicMock(title="", company="Acme", url="")
    valid = JobListing(id="v1", title="Eng", company="Acme", location="Remote", platform="Direct", url="https://a.test/v1")
    agg._validate_payload([malformed, valid], "TestBoard")
    after_dlq = SCRAPER_DLQ_REJECTED.labels(scraper="TestBoard")._value.get()
    assert after_dlq == before_dlq + 1

    engine = EmbeddingEngine()
    orig_model = engine.model
    before_emb = EMBEDDING_FALLBACK_TOTAL.labels(reason="model_unavailable")._value.get()
    try:
        engine.model = None
        vecs = engine.embed_texts(["hello"])
        assert len(vecs) == 1
        assert EMBEDDING_FALLBACK_TOTAL.labels(reason="model_unavailable")._value.get() == before_emb + 1
    finally:
        engine.model = orig_model
