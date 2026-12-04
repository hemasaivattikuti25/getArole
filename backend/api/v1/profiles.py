"""Candidate Profile, Preferences, Resume, and Account Erasure Endpoints."""
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Header, Request
from fastapi.responses import JSONResponse

from core.auth import extract_authenticated_uid
from services.profile_service import ProfileService

logger = logging.getLogger("sre.profiles")
router = APIRouter(prefix="/api/user", tags=["User Profile & Account"])
v1_profiles_router = APIRouter(tags=["User Profile & Account"])

_profile_service = ProfileService()


def _require_authenticated_uid(request: Request) -> Optional[str]:
    uid = extract_authenticated_uid(request)
    if not uid or uid == "guest_user":
        logging.getLogger("sre.security").warning(
            "auth_missing_uid_header",
            extra={
                "path": request.url.path,
                "client_ip": request.client.host if request.client else "unknown",
            },
        )
        return None
    return uid


@router.get("/profile")
@v1_profiles_router.get("/profile")
async def get_user_profile(
    request: Request,
    x_firebase_uid: Optional[str] = Header(None, alias="X-Firebase-UID"),
):
    uid = _require_authenticated_uid(request)
    if not uid:
        return JSONResponse({"error": "Missing X-Firebase-UID or Authorization header"}, status_code=401)
    data = await _profile_service.get_profile(uid)
    return JSONResponse(data or {})


@router.post("/profile")
@router.patch("/profile")
@v1_profiles_router.patch("/profile")
async def save_user_profile_endpoint(
    request: Request,
    profile: Dict[str, Any] = Body(...),
    x_firebase_uid: Optional[str] = Header(None, alias="X-Firebase-UID"),
):
    uid = _require_authenticated_uid(request)
    if not uid:
        return JSONResponse({"error": "Missing X-Firebase-UID or Authorization header"}, status_code=401)
    result = await _profile_service.save_profile(uid, profile)
    return JSONResponse({"status": "ok", "data": result})


@router.get("/preferences")
async def get_user_preferences(
    request: Request,
    x_firebase_uid: Optional[str] = Header(None, alias="X-Firebase-UID"),
):
    uid = _require_authenticated_uid(request)
    if not uid:
        return JSONResponse({"error": "Missing X-Firebase-UID or Authorization header"}, status_code=401)
    data = await _profile_service.get_preferences(uid)
    return JSONResponse(data or {})


@router.post("/preferences")
async def save_user_preferences_endpoint(
    request: Request,
    prefs: Dict[str, Any] = Body(...),
    x_firebase_uid: Optional[str] = Header(None, alias="X-Firebase-UID"),
):
    uid = _require_authenticated_uid(request)
    if not uid:
        return JSONResponse({"error": "Missing X-Firebase-UID or Authorization header"}, status_code=401)
    result = await _profile_service.save_preferences(uid, prefs)
    return JSONResponse({"status": "ok", "data": result})


@router.get("/resume")
async def get_user_resume(
    request: Request,
    x_firebase_uid: Optional[str] = Header(None, alias="X-Firebase-UID"),
):
    uid = _require_authenticated_uid(request)
    if not uid:
        return JSONResponse({"error": "Missing X-Firebase-UID or Authorization header"}, status_code=401)
    data = await _profile_service.get_resume(uid)
    return JSONResponse(data or {})


@router.post("/resume")
async def save_user_resume_endpoint(
    request: Request,
    resume_data: Dict[str, Any] = Body(...),
    x_firebase_uid: Optional[str] = Header(None, alias="X-Firebase-UID"),
):
    uid = _require_authenticated_uid(request)
    if not uid:
        return JSONResponse({"error": "Missing X-Firebase-UID or Authorization header"}, status_code=401)
    result = await _profile_service.save_resume(uid, resume_data)
    return JSONResponse({"status": "ok", "data": result})


@router.delete("/account")
@v1_profiles_router.delete("/account")
async def delete_user_account_endpoint(
    request: Request,
    x_firebase_uid: Optional[str] = Header(None, alias="X-Firebase-UID"),
):
    """GDPR Cascade Account Erasure."""
    uid = extract_authenticated_uid(request)
    if not uid or uid == "guest_user":
        return JSONResponse({"error": "Authentication required to delete account."}, status_code=401)

    success, db_connected = await _profile_service.delete_account(uid)
    if not success and db_connected:
        return JSONResponse(
            {"status": "error", "message": "Failed to purge all account records. Please retry."},
            status_code=500,
        )
    return JSONResponse(
        {"status": "ok" if success else "error", "message": "Account data purged successfully."}
    )
