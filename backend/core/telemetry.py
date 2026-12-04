"""Centralized Prometheus metrics, structured JSON logging with PII redaction, and RequestID middleware."""
import contextvars
from datetime import datetime, timezone
import json
import logging
import re
import time
import uuid
from typing import Any, Dict

from fastapi import Request, Response
from prometheus_client import Counter, Gauge, Histogram
from starlette.middleware.base import BaseHTTPMiddleware

request_id_ctx = contextvars.ContextVar("request_id", default="system")

# ── Prometheus Metrics ───────────────────────────────────────────────────────
HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency distributions in seconds",
    ["method", "endpoint", "status_code"],
    buckets=[0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0],
)

DEPENDENCY_ERRORS_TOTAL = Counter(
    "dependency_errors_total",
    "Total failures from third-party dependencies",
    ["dependency", "error_type"],
)

LLM_FALLBACK_TOTAL = Counter(
    "llm_fallback_total",
    "Count of LLM fallbacks triggered",
    ["reason"],
)

SCRAPER_FAILURE_TOTAL = Counter(
    "scraper_failure_total",
    "Count of scraper execution failures",
    ["scraper", "reason"],
)

SCRAPER_JOBS_FETCHED = Counter(
    "scraper_jobs_fetched_total",
    "Valid jobs fetched per scraper board",
    ["scraper"],
)

SCRAPER_DLQ_REJECTED = Counter(
    "scraper_dlq_rejected_total",
    "Malformed job records quarantined during scraper validation",
    ["scraper"],
)

EMBEDDING_FALLBACK_TOTAL = Counter(
    "embedding_fallback_total",
    "Times keyword fallback triggered due to vector model failure",
    ["reason"],
)

CACHE_OPERATIONS = Counter(
    "cache_operations_total",
    "Cache hit, miss, and stale serves",
    ["cache", "operation"],
)

SUPABASE_FAILURES_TOTAL = Counter(
    "supabase_failures_total",
    "Count of Supabase database connection and query failures",
    ["error_type"],
)

SUPABASE_QUERY_DURATION = Histogram(
    "supabase_query_duration_seconds",
    "Supabase database query latency distributions in seconds",
    ["operation"],
    buckets=[0.025, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0],
)

CIRCUIT_BREAKER_STATE = Gauge(
    "circuit_breaker_state",
    "Current state of circuit breakers (0=Closed, 1=Half-Open, 2=Open)",
    ["dependency"],
)
CIRCUIT_BREAKER_STATE.labels(dependency="nvidia_nim").set(0)
CIRCUIT_BREAKER_STATE.labels(dependency="supabase").set(0)


class PIIRedactionFilter(logging.Filter):
    """Redacts emails, phone numbers, SSNs, LinkedIn URLs, street addresses, and credentials."""

    PATTERNS = [
        (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "***@redacted.email"),
        (re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"), "***-PHONE-REDACTED"),
        (re.compile(r"\b\d{3}[-.\s]\d{2}[-.\s]\d{4}\b"), "***-SSN-REDACTED"),
        (re.compile(r"https?://(?:www\.)?linkedin\.com/in/[\w-]+", re.IGNORECASE), "https://linkedin.com/in/[REDACTED]"),
        (re.compile(r"\b\d+\s+[A-Za-z0-9\s.,]+(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr|Way)\b", re.IGNORECASE), "[ADDRESS REDACTED]"),
        (re.compile(r"Bearer\s+[\w\-._~+/]+=*", re.IGNORECASE), "Bearer [REDACTED]"),
        (re.compile(r"nvapi-[\w\-]+", re.IGNORECASE), "nvapi-[REDACTED]"),
        (re.compile(r"sb_publishable_[\w\-]+", re.IGNORECASE), "sb_publishable_[REDACTED]"),
    ]
    BLOCKED_FIELDS = {"resume_text", "cover_letter", "raw_resume", "raw_resume_text", "password", "api_key", "token"}

    def redact_text(self, text: str) -> str:
        if not isinstance(text, str):
            return text
        for pattern, replacement in self.PATTERNS:
            text = pattern.sub(replacement, text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.redact_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: (f"[{k.upper()}_BLOCKED]" if k in self.BLOCKED_FIELDS else (self.redact_text(v) if isinstance(v, str) else v))
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple((self.redact_text(arg) if isinstance(arg, str) else arg) for arg in record.args)
        if hasattr(record, "extra") and isinstance(record.extra, dict):
            for field in self.BLOCKED_FIELDS:
                if field in record.extra:
                    record.extra[field] = f"[{field.upper()}_BLOCKED]"
        return True


class JSONFormatter(logging.Formatter):
    """Formats log records into ISO-8601 structured JSON lines."""

    _STANDARD_KEYS = {
        "args", "asctime", "created", "exc_info", "exc_text", "filename",
        "funcName", "levelname", "levelno", "lineno", "module", "msecs",
        "message", "msg", "name", "pathname", "process", "processName",
        "relativeCreated", "stack_info", "thread", "threadName", "extra",
    }

    def format(self, record: logging.LogRecord) -> str:
        log_obj: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_ctx.get(),
        }
        if record.exc_info:
            log_obj["exception"] = self.formatException(record.exc_info)
        if hasattr(record, "extra") and isinstance(record.extra, dict):
            log_obj.update(record.extra)
        for key, val in record.__dict__.items():
            if key not in self._STANDARD_KEYS:
                log_obj[key] = f"[{key.upper()}_BLOCKED]" if key in PIIRedactionFilter.BLOCKED_FIELDS else val
        return json.dumps(log_obj)


def configure_logging(level: int = logging.INFO) -> None:
    """Configures root logger with JSONFormatter and PII redaction filter."""
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    pii_filter = PIIRedactionFilter()
    formatter = JSONFormatter()

    if not root_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(formatter)
        handler.addFilter(pii_filter)
        root_logger.addHandler(handler)
    else:
        for handler in root_logger.handlers:
            handler.setFormatter(formatter)
            if not any(isinstance(f, PIIRedactionFilter) for f in handler.filters):
                handler.addFilter(pii_filter)


access_logger = logging.getLogger("sre.access")


class RequestIDMiddleware(BaseHTTPMiddleware):
    """ASGI middleware for X-Request-ID correlation, Prometheus latency, security headers, and cache policy."""

    async def dispatch(self, request: Request, call_next) -> Response:
        incoming_id = request.headers.get("X-Request-ID") or request.headers.get("x-request-id")
        request_id = incoming_id or str(uuid.uuid4())
        token = request_id_ctx.set(request_id)
        request.state.request_id = request_id

        start_time = time.time()
        try:
            response: Response = await call_next(request)
        except Exception as exc:
            duration = time.time() - start_time
            HTTP_REQUEST_DURATION_SECONDS.labels(
                method=request.method,
                endpoint=request.url.path,
                status_code="500",
            ).observe(duration)
            access_logger.exception(
                "unhandled_http_exception",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": round(duration * 1000, 2),
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                },
            )
            request_id_ctx.reset(token)
            raise

        duration = time.time() - start_time
        endpoint = request.url.path
        HTTP_REQUEST_DURATION_SECONDS.labels(
            method=request.method,
            endpoint=endpoint,
            status_code=str(response.status_code),
        ).observe(duration)

        allow_iframe = endpoint.startswith(("/resume-engine", "/cover-letter-builder"))
        frame_options = "SAMEORIGIN" if allow_iframe else "DENY"
        frame_ancestors = "'self'" if allow_iframe else "'none'"

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = frame_options
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com https://cdn.jsdelivr.net https://www.gstatic.com https://apis.google.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: https:; "
            "connect-src 'self' https://*.supabase.co https://*.firebaseio.com https://identitytoolkit.googleapis.com https://securetoken.googleapis.com; "
            f"frame-ancestors {frame_ancestors}; "
            "object-src 'none'; "
            "base-uri 'self';"
        )

        if "Cache-Control" not in response.headers:
            if re.search(r"\.[a-f0-9]{8,}\.(js|css|woff2)$", endpoint):
                response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            elif endpoint.endswith((".js", ".css")):
                response.headers["Cache-Control"] = "public, max-age=3600, must-revalidate"
            elif endpoint.endswith((".svg", ".png", ".jpg", ".ico", ".woff2")):
                response.headers["Cache-Control"] = "public, max-age=86400"
            elif endpoint.startswith("/api/") or endpoint.endswith((".html", "/")) or endpoint in {
                "/dashboard", "/explore", "/matches", "/profile", "/onboarding", "/candidate"
            }:
                response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"

        access_logger.info(
            "http_request_completed",
            extra={
                "method": request.method,
                "path": endpoint,
                "status_code": response.status_code,
                "duration_ms": round(duration * 1000, 2),
                "client_ip": request.client.host if request.client else "unknown",
            },
        )
        request_id_ctx.reset(token)
        return response


ObservabilityMiddleware = RequestIDMiddleware
