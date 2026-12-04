"""Single ASGI Application Factory shared across local, Docker, and Vercel deployments."""
import asyncio
from contextlib import asynccontextmanager
import logging
import os
import sys

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)
for _path in (BACKEND_DIR, PROJECT_ROOT):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from api.v1.pages import mount_static_directories
from api.v1.router import api_v1_router, root_router
from core.config import settings
from core.telemetry import RequestIDMiddleware, configure_logging
from infrastructure.persistence.supabase_client import supabase_client_manager
from services.ingestion_orchestrator import periodic_scraper_loop
from services.job_discovery_service import load_cached_jobs

configure_logging()
logger = logging.getLogger("sre.app")


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    """Unified application lifespan: warms snapshot cache, runs periodic sync, and closes pools cleanly."""
    load_cached_jobs()
    scraper_task = asyncio.create_task(periodic_scraper_loop())
    try:
        yield
    finally:
        scraper_task.cancel()
        try:
            await scraper_task
        except asyncio.CancelledError:
            pass
        try:
            await supabase_client_manager.close()
        except Exception as exc:
            logger.debug(f"Error closing Supabase client manager: {exc}")


def _register_exception_handlers(app_instance: FastAPI) -> None:
    @app_instance.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.error(f"[Global Exception Boundary] Unhandled error at {request.url.path}: {exc}")
        if request.url.path.startswith("/api/"):
            return JSONResponse(
                status_code=500,
                content={"success": False, "error": "An internal server error occurred. Please try again."},
            )
        return HTMLResponse(
            """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>500 — Server Error | getArole</title>
  <link rel="icon" type="image/svg+xml" href="/logo.svg">
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f172a; color: #f8fafc; display: flex; align-items: center; justify-content: center; min-height: 100vh; padding: 24px; text-align: center; }
    .card { background: #1e293b; border: 1px solid #334155; border-radius: 16px; padding: 48px 32px; max-width: 480px; width: 100%; box-shadow: 0 25px 50px -12px rgba(0,0,0,0.5); }
    .icon { font-size: 56px; margin-bottom: 16px; }
    h1 { font-size: 28px; font-weight: 800; margin-bottom: 12px; color: #ffffff; }
    p { font-size: 15px; color: #94a3b8; line-height: 1.6; margin-bottom: 28px; }
    .btn { display: inline-flex; align-items: center; justify-content: center; background: #4f46e5; color: #ffffff; padding: 12px 24px; border-radius: 8px; font-weight: 700; text-decoration: none; font-size: 15px; transition: background 0.2s; border: none; cursor: pointer; }
    .btn:hover { background: #4338ca; }
  </style>
</head>
<body>
  <div class="card">
    <div class="icon">⚠️</div>
    <h1>500 — Something Went Wrong</h1>
    <p>We encountered an unexpected server error while processing your request. Please retry or head back to the dashboard.</p>
    <div style="display: flex; gap: 12px; justify-content: center;">
      <button onclick="window.location.reload()" class="btn" style="background: #334155;">Retry Action</button>
      <a href="/dashboard" class="btn">Go to Dashboard</a>
    </div>
  </div>
</body>
</html>""",
            status_code=500,
        )

    @app_instance.exception_handler(404)
    async def custom_404_handler(request: Request, exc: Exception):
        if request.url.path.startswith("/api/"):
            return JSONResponse(status_code=404, content={"success": False, "error": "API route not found."})
        return HTMLResponse(
            """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>404 — Page Not Found | getArole</title>
  <link rel="icon" type="image/svg+xml" href="/logo.svg">
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #0f172a; color: #f8fafc; display: flex; align-items: center; justify-content: center; min-height: 100vh; padding: 24px; text-align: center; }
    .card { background: #1e293b; border: 1px solid #334155; border-radius: 16px; padding: 48px 32px; max-width: 480px; width: 100%; box-shadow: 0 25px 50px -12px rgba(0,0,0,0.5); }
    .icon { font-size: 56px; margin-bottom: 16px; }
    h1 { font-size: 28px; font-weight: 800; margin-bottom: 12px; color: #ffffff; }
    p { font-size: 15px; color: #94a3b8; line-height: 1.6; margin-bottom: 28px; }
    .btn { display: inline-flex; align-items: center; justify-content: center; background: #4f46e5; color: #ffffff; padding: 12px 24px; border-radius: 8px; font-weight: 700; text-decoration: none; font-size: 15px; transition: background 0.2s; }
    .btn:hover { background: #4338ca; }
  </style>
</head>
<body>
  <div class="card">
    <div class="icon">🔍</div>
    <h1>404 — Page Not Found</h1>
    <p>The page you are looking for might have been removed, had its name changed, or is temporarily unavailable.</p>
    <a href="/dashboard" class="btn">Return to Dashboard</a>
  </div>
</body>
</html>""",
            status_code=404,
        )


def create_app() -> FastAPI:
    """Single canonical FastAPI application factory shared across local, Docker, and Vercel."""
    application = FastAPI(
        title=settings.PROJECT_NAME,
        description="Multi-platform job aggregator, local vector matcher, and AI recruiter resume screening pipeline",
        version=settings.VERSION,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    application.add_middleware(RequestIDMiddleware)
    application.add_middleware(GZipMiddleware, minimum_size=500)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.ALLOWED_ORIGINS or ["https://getarole.com"],
        allow_origin_regex=r"^https:\/\/([a-zA-Z0-9-]+\.)?vercel\.app$",
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    _register_exception_handlers(application)
    application.include_router(api_v1_router, prefix=settings.API_V1_STR)
    application.include_router(root_router)
    mount_static_directories(application)

    return application


app = create_app()
