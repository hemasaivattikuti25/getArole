"""Authentication, UID sanitization, and fail-closed admin/recruiter authorization."""
import hmac
import logging
import os
import re
import threading
import time
from typing import Dict, Optional, Tuple

from cryptography.x509 import load_pem_x509_certificate
from fastapi import HTTPException, Request, status
import httpx
import jwt

from core.rate_limit import get_client_ip

logger = logging.getLogger("sre.auth")

AUTHORIZED_CRM_EMAILS = {
    "admingetarole@gmail.com",
    "admin@getarole.in",
}

FIREBASE_CERTS_URL = (
    "https://www.googleapis.com/robot/v1/metadata/x509/"
    "securetoken@system.gserviceaccount.com"
)
_CERT_CACHE_LOCK = threading.Lock()
_CERT_CACHE: Dict[str, str] = {}
_CERT_CACHE_EXPIRES_AT: float = 0.0


class CertFetchError(RuntimeError):
    """Raised when Google X.509 public certificates cannot be fetched."""


class FirebaseTokenVerifier:
    """
    Validates incoming user identity tokens/UIDs.
    Verifies Firebase RS256 JWTs against Google X.509 public keys and
    gates unverified/test UID headers strictly to non-production environments.
    """

    @staticmethod
    def sanitize_identifier(raw_uid: Optional[str]) -> str:
        if not raw_uid:
            return "guest_user"
        cleaned = str(raw_uid).strip()
        if not re.match(r"^[a-zA-Z0-9_\-\.]{1,128}$", cleaned):
            logger.warning("invalid_uid_format_blocked", extra={"raw_uid": cleaned[:30]})
            return "guest_user"
        return cleaned

    @staticmethod
    def _is_jwt_format(token: str) -> bool:
        return token.count(".") == 2 and len(token) > 128

    @classmethod
    def _fetch_firebase_certs(cls, force_refresh: bool = False) -> Dict[str, str]:
        """Fetches and caches Google SecureToken X.509 certificates."""
        global _CERT_CACHE, _CERT_CACHE_EXPIRES_AT
        now = time.time()
        with _CERT_CACHE_LOCK:
            if not force_refresh and _CERT_CACHE and now < _CERT_CACHE_EXPIRES_AT:
                return dict(_CERT_CACHE)

        try:
            resp = httpx.get(FIREBASE_CERTS_URL, timeout=5.0)
            resp.raise_for_status()
            certs = resp.json()
            if not isinstance(certs, dict) or not certs:
                raise CertFetchError("Empty certificate map returned by Google endpoint")
        except Exception as exc:
            raise CertFetchError(f"Failed to fetch Firebase certificates: {exc}") from exc

        ttl = 3600.0
        cache_ctrl = resp.headers.get("Cache-Control", "")
        match = re.search(r"max-age=(\d+)", cache_ctrl)
        if match:
            ttl = max(60.0, float(match.group(1)))

        with _CERT_CACHE_LOCK:
            _CERT_CACHE = {str(k): str(v) for k, v in certs.items()}
            _CERT_CACHE_EXPIRES_AT = time.time() + ttl
            return dict(_CERT_CACHE)

    @classmethod
    def _verify_firebase_jwt(cls, token: str) -> str:
        """Verifies Firebase ID token RS256 signature, expiry, issuer, and audience."""
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if not kid:
            raise jwt.InvalidTokenError("Missing key ID (kid) in JWT header")

        certs = cls._fetch_firebase_certs()
        pem_cert = certs.get(kid)
        if not pem_cert:
            certs = cls._fetch_firebase_certs(force_refresh=True)
            pem_cert = certs.get(kid)
        if not pem_cert:
            raise jwt.InvalidTokenError("Unknown Firebase signing key ID")

        cert_obj = load_pem_x509_certificate(pem_cert.encode("utf-8"))
        public_key = cert_obj.public_key()
        project_id = (os.getenv("FIREBASE_PROJECT_ID") or "getarole-359ce").strip()
        payload = jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],
            audience=project_id,
            issuer=f"https://securetoken.google.com/{project_id}",
            options={"require": ["exp", "iat", "sub"]},
        )
        raw_sub = payload.get("sub") or payload.get("user_id")
        uid = cls.sanitize_identifier(raw_sub)
        if uid == "guest_user":
            raise jwt.InvalidTokenError("Invalid or empty subject claim")
        return uid

    @classmethod
    def _decode_unverified_uid(cls, token: str, request: Request) -> str:
        """Non-production fallback when Google X.509 cert fetch is offline."""
        try:
            payload = jwt.decode(
                token,
                options={"verify_signature": False, "verify_exp": False},
            )
            raw_sub = payload.get("sub") or payload.get("user_id")
            uid = cls.sanitize_identifier(raw_sub)
            if uid != "guest_user":
                return uid
        except jwt.InvalidTokenError:
            return "guest_user"
        uid_header = request.headers.get("X-Firebase-UID")
        return cls.sanitize_identifier(uid_header) if uid_header else "guest_user"

    @classmethod
    def extract_uid(cls, request: Request) -> str:
        is_prod = os.getenv("APP_ENV", "").lower() == "production"
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
            if not token:
                return "guest_user"
            if cls._is_jwt_format(token):
                try:
                    return cls._verify_firebase_jwt(token)
                except jwt.InvalidTokenError as exc:
                    logger.warning("invalid_firebase_jwt_rejected", extra={"reason": str(exc)})
                    return "guest_user"
                except Exception as exc:
                    logger.warning("firebase_cert_verification_unavailable", extra={"error": str(exc)})
                    return "guest_user" if is_prod else cls._decode_unverified_uid(token, request)
            return "guest_user" if is_prod else cls.sanitize_identifier(token)

        uid_header = request.headers.get("X-Firebase-UID")
        if uid_header:
            return "guest_user" if is_prod else cls.sanitize_identifier(uid_header)

        return "guest_user"


def verify_admin_key_value(
    provided_key: Optional[str],
    *,
    include_admin_api_key: bool = True,
) -> Tuple[bool, str]:
    """Validates an admin API key in constant time, failing closed if unconfigured."""
    expected_key = (os.getenv("SCRAPER_ADMIN_KEY") or "").strip()
    if include_admin_api_key and not expected_key:
        expected_key = (os.getenv("ADMIN_API_KEY") or "").strip()
    if not expected_key:
        return False, "Unauthorized: SCRAPER_ADMIN_KEY is not configured."

    candidate_key = (provided_key or "").strip()
    if not candidate_key or not hmac.compare_digest(candidate_key, expected_key):
        return False, "Unauthorized: Invalid or missing X-Admin-Key header."
    return True, ""


def sanitize_auth_identifier(raw_uid: Optional[str]) -> str:
    return FirebaseTokenVerifier.sanitize_identifier(raw_uid)


def extract_authenticated_uid(request: Request) -> str:
    return FirebaseTokenVerifier.extract_uid(request)


def get_current_user(request: Request) -> str:
    """FastAPI dependency returning authenticated UID or raising HTTP 401."""
    uid = FirebaseTokenVerifier.extract_uid(request)
    if not uid or uid == "guest_user":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Firebase-UID or Authorization header",
        )
    return uid


def get_authorized_crm_emails() -> set:
    emails = set(AUTHORIZED_CRM_EMAILS)
    env_emails = os.getenv("ADMIN_EMAILS", "")
    for item in env_emails.split(","):
        if item.strip():
            emails.add(item.strip().lower())
    return emails


def is_crm_admin_authorized(
    request: Request,
    x_admin_key: Optional[str] = None,
    x_user_email: Optional[str] = None,
) -> bool:
    """Validates admin permissions using constant-time SCRAPER_ADMIN_KEY/ADMIN_API_KEY comparison."""
    expected_key = (os.getenv("SCRAPER_ADMIN_KEY") or os.getenv("ADMIN_API_KEY") or "").strip()
    provided_key = (
        x_admin_key or request.headers.get("X-Admin-Key") or request.headers.get("X-API-Key") or ""
    ).strip()

    if expected_key and provided_key and hmac.compare_digest(provided_key, expected_key):
        auth_emails = get_authorized_crm_emails()
        client_email = (x_user_email or request.headers.get("X-User-Email") or "").strip().lower()
        if client_email and auth_emails and client_email not in auth_emails:
            return False
        return True
    return False


def verify_crm_admin_access(
    request: Request,
    x_admin_key: Optional[str] = None,
    x_user_email: Optional[str] = None,
) -> None:
    """Raises HTTP 403 Forbidden if caller lacks admin credentials."""
    if not is_crm_admin_authorized(request, x_admin_key=x_admin_key, x_user_email=x_user_email):
        logger.warning(
            "unauthorized_crm_access_attempt",
            extra={
                "client_ip": get_client_ip(request),
                "path": request.url.path,
                "attempted_email": x_user_email or request.headers.get("X-User-Email") or request.query_params.get("email") or "anonymous",
            },
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access Denied: You do not have access to this CRM sheet.",
        )


def require_admin(request: Request) -> None:
    verify_crm_admin_access(request)


require_recruiter = require_admin
