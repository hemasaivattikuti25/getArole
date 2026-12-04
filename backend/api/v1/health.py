"""SRE Health, Readiness & Prometheus Metrics Endpoints."""
import asyncio
import os

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from infrastructure.persistence.supabase_client import supabase_client_manager
from services.semantic_matcher import embedding_service

router = APIRouter(tags=["SRE & Observability"])


@router.get("/metrics")
async def metrics_endpoint() -> Response:
    """Prometheus metrics scrape endpoint."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@router.get("/healthz")
async def liveness_probe() -> JSONResponse:
    """Liveness probe: verifies ASGI process is alive (<5ms)."""
    return JSONResponse({"status": "alive", "pid": os.getpid()})


@router.get("/readyz")
async def readiness_probe(response: Response) -> JSONResponse:
    """Readiness probe validating Supabase connectivity and FastEmbed 384-d embeddings."""
    checks = {}
    overall = "ready"

    try:
        async with asyncio.timeout(1.5):
            client = await supabase_client_manager.get_async_client()
            if client:
                await client.table("jobs").select("id").limit(1).execute()
                checks["supabase"] = "ok"
            else:
                checks["supabase"] = "missing_credentials"
                overall = "degraded"
    except Exception as exc:
        checks["supabase"] = f"degraded: {type(exc).__name__}"
        overall = "degraded"

    try:
        if hasattr(embedding_service, "model") and embedding_service.model is not None:
            probe = list(embedding_service.model.embed(["probe"]))[0]
            assert len(probe) == 384, f"Dimension mismatch: expected 384, got {len(probe)}"
            checks["fastembed_384dim"] = "ok"
        else:
            checks["fastembed_384dim"] = "model_not_loaded"
            overall = "not_ready"
    except Exception as exc:
        checks["fastembed_384dim"] = f"failed: {type(exc).__name__}"
        overall = "not_ready"

    checks["nvidia_api_key"] = "configured" if bool(os.getenv("NVIDIA_NIM_API_KEY", "")) else "missing"

    if overall == "not_ready":
        response.status_code = 503
        return JSONResponse(status_code=503, content={"status": "not_ready", "checks": checks})
    if overall == "degraded":
        return JSONResponse(status_code=200, content={"status": "degraded", "degraded": True, "checks": checks})
    return JSONResponse(status_code=200, content={"status": "ready", "degraded": False, "checks": checks})
