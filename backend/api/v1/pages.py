"""Static Next.js SPA Page Serving & Asset Routing (Single Source: frontend/out -> frontend/public)."""
import asyncio
import logging
import os
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, FastAPI, HTTPException, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from core.config import settings

logger = logging.getLogger("sre.pages")
router = APIRouter(tags=["Frontend & Static Pages"])

FRONTEND_OUT_DIR = settings.FRONTEND_OUT_DIR
PUBLIC_DIR = settings.PUBLIC_DIR

_HTML_PAGE_CACHE: Dict[str, Tuple[float, Any]] = {}

_ROOT_ASSET_MEDIA_TYPES = {
    ".js": "application/javascript",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".txt": "text/plain",
    ".xml": "application/xml",
}

_ROOT_ASSETS = [
    "firebase-auth.js", "logo.svg", "founder.png", "favicon.png", "favicon.ico",
    "apple-touch-icon.png", "apple-icon.png", "icon.svg", "og-image.png",
    "robots.txt", "sitemap.xml", "llms.txt",
]

_PAGE_ROUTE_MAP = {
    "/": "index",
    "/candidate": "crm",
    "/candidate/": "crm",
    "/onboarding": "onboarding",
    "/onboarding/": "onboarding",
    "/dashboard": "dashboard",
    "/dashboard/": "dashboard",
    "/explore": "explore",
    "/explore/": "explore",
    "/matches": "matches",
    "/matches/": "matches",
    "/profile": "profile",
    "/profile/": "profile",
    "/preferences": "preferences",
    "/preferences/": "preferences",
    "/settings": "preferences",
    "/settings/": "preferences",
    "/cover-letter": "cover-letter",
    "/cover-letter/": "cover-letter",
    "/privacy": "privacy",
    "/privacy/": "privacy",
    "/terms": "terms",
    "/terms/": "terms",
    "/crm": "crm",
    "/crm/": "crm",
    "/admin/crm": "crm",
    "/admin/crm/": "crm",
    "/resume-builder": "resume-builder",
    "/resume-builder/": "resume-builder",
    "/resume-builder/index.html": "resume-builder",
}


def _read_cached_file_sync(path: str, binary: bool = False) -> Any:
    """Reads a static file with mtime-keyed in-memory caching."""
    mtime = os.path.getmtime(path)
    cached = _HTML_PAGE_CACHE.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    mode = "rb" if binary else "r"
    kwargs = {} if binary else {"encoding": "utf-8"}
    with open(path, mode, **kwargs) as f:
        content = f.read()
    _HTML_PAGE_CACHE[path] = (mtime, content)
    return content


async def _read_cached_file(path: str, binary: bool = False) -> Optional[Any]:
    if not os.path.exists(path):
        return None
    try:
        return await asyncio.to_thread(_read_cached_file_sync, path, binary)
    except Exception as exc:
        logger.warning(f"Error reading {path}: {exc}")
        return None


def _page_candidates(page_name: str) -> list[str]:
    candidates = []
    if os.path.exists(FRONTEND_OUT_DIR):
        candidates.extend([
            os.path.join(FRONTEND_OUT_DIR, f"{page_name}.html"),
            os.path.join(FRONTEND_OUT_DIR, page_name, "index.html"),
        ])
        if page_name == "index":
            candidates.insert(0, os.path.join(FRONTEND_OUT_DIR, "index.html"))
    return candidates


async def serve_nextjs_page_async(page_name: str) -> HTMLResponse:
    for path in _page_candidates(page_name):
        content = await _read_cached_file(path, binary=False)
        if content is not None:
            return HTMLResponse(content=content)

    return HTMLResponse(
        content=f"<!DOCTYPE html><html><head><title>{page_name.title()} | getArole</title></head><body><h1>getArole — {page_name.title()}</h1></body></html>"
    )


def serve_nextjs_page(page_name: str) -> HTMLResponse:
    for path in _page_candidates(page_name):
        if os.path.exists(path):
            try:
                return HTMLResponse(content=_read_cached_file_sync(path, binary=False))
            except Exception as exc:
                logger.warning(f"Error reading {path}: {exc}")

    return HTMLResponse(
        content=f"<!DOCTYPE html><html><head><title>{page_name.title()} | getArole</title></head><body><h1>getArole — {page_name.title()}</h1></body></html>"
    )


def _register_root_asset_route(filename: str) -> None:
    ext = os.path.splitext(filename)[1].lower()
    media_type = _ROOT_ASSET_MEDIA_TYPES.get(ext)

    @router.get(f"/{filename}", include_in_schema=False)
    async def _serve_root_asset() -> Response:
        for base in (FRONTEND_OUT_DIR, PUBLIC_DIR):
            content = await _read_cached_file(os.path.join(base, filename), binary=True)
            if content is not None:
                return Response(content=content, media_type=media_type)
        raise HTTPException(status_code=404, detail="Not found")


for _asset in _ROOT_ASSETS:
    _register_root_asset_route(_asset)


@router.get("/sw.js", include_in_schema=False)
async def serve_service_worker() -> Response:
    for base in (FRONTEND_OUT_DIR, PUBLIC_DIR):
        content = await _read_cached_file(os.path.join(base, "sw.js"), binary=False)
        if content is not None:
            return Response(
                content=content,
                media_type="application/javascript",
                headers={"Cache-Control": "no-cache, must-revalidate", "Service-Worker-Allowed": "/"},
            )
    raise HTTPException(status_code=404, detail="Service worker not found.")


@router.get("/cover-letter-builder", response_class=HTMLResponse, include_in_schema=False)
@router.get("/cover-letter-builder/", response_class=HTMLResponse, include_in_schema=False)
@router.get("/cover-letter-builder/index.html", response_class=HTMLResponse, include_in_schema=False)
async def serve_cover_letter_builder() -> HTMLResponse:
    for base in (FRONTEND_OUT_DIR, PUBLIC_DIR):
        content = await _read_cached_file(os.path.join(base, "cover-letter-builder", "index.html"), binary=False)
        if content is not None:
            return HTMLResponse(content=content)
    return await serve_nextjs_page_async("cover-letter")


def _register_page_route(route_path: str, page_name: str) -> None:
    @router.get(route_path, response_class=HTMLResponse, include_in_schema=False)
    async def _serve_page() -> HTMLResponse:
        return await serve_nextjs_page_async(page_name)


for _route_path, _page_name in _PAGE_ROUTE_MAP.items():
    _register_page_route(_route_path, _page_name)


def mount_static_directories(app: FastAPI) -> None:
    """Mounts Next.js _next assets and static asset directories from frontend/out (fallback: frontend/public)."""
    next_assets_dir = os.path.join(FRONTEND_OUT_DIR, "_next")
    if os.path.exists(next_assets_dir):
        app.mount("/_next", StaticFiles(directory=next_assets_dir), name="next_assets")

    for mount_path, subdir in (
        ("/js", "js"),
        ("/css", "css"),
        ("/resume-engine", "resume-engine"),
        ("/cover-letter-builder", "cover-letter-builder"),
    ):
        target = os.path.join(FRONTEND_OUT_DIR, subdir)
        if not os.path.exists(target):
            target = os.path.join(PUBLIC_DIR, subdir)
        if os.path.exists(target):
            app.mount(mount_path, StaticFiles(directory=target), name=subdir)

    static_root = FRONTEND_OUT_DIR if os.path.exists(FRONTEND_OUT_DIR) else PUBLIC_DIR
    if os.path.exists(static_root):
        app.mount("/static", StaticFiles(directory=static_root), name="static")
