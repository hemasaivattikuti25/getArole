"""In-memory sliding window rate limiter for DoS & LLM quota protection."""
from collections import defaultdict
import ipaddress
import logging
import os
import threading
import time
from typing import Dict, List, Tuple

from fastapi import HTTPException, Request, status

logger = logging.getLogger("sre.rate_limit")

_DEFAULT_TRUSTED_CIDRS = "127.0.0.1/32,::1/128,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"


def _parse_trusted_networks() -> List[ipaddress._BaseNetwork]:
    raw = os.getenv("TRUSTED_PROXY_CIDRS", _DEFAULT_TRUSTED_CIDRS)
    networks: List[ipaddress._BaseNetwork] = []
    for item in raw.split(","):
        cidr = item.strip()
        if not cidr:
            continue
        try:
            networks.append(ipaddress.ip_network(cidr, strict=False))
        except ValueError:
            logger.warning("invalid_trusted_proxy_cidr", extra={"cidr": cidr})
    return networks


def _is_trusted_proxy(host: str) -> bool:
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    if addr.is_loopback:
        return True
    return any(addr in net for net in _parse_trusted_networks())


class SlidingWindowRateLimiter:
    """Thread-safe sliding window rate limiter."""

    def __init__(self) -> None:
        self._history: Dict[str, list] = defaultdict(list)
        self._cleanup_interval = 60.0
        self._last_cleanup = time.time()
        self._lock = threading.Lock()

    def is_allowed(
        self,
        key: str,
        max_requests: int = 15,
        window_seconds: float = 60.0,
    ) -> Tuple[bool, int, float]:
        now = time.time()
        with self._lock:
            self._periodic_cleanup(now)

            timestamps = [ts for ts in self._history[key] if now - ts < window_seconds]
            self._history[key] = timestamps

            if len(timestamps) >= max_requests:
                oldest = timestamps[0]
                retry_after = max(1.0, round(window_seconds - (now - oldest), 1))
                return False, 0, retry_after

            timestamps.append(now)
            remaining = max_requests - len(timestamps)
            return True, remaining, 0.0

    def _periodic_cleanup(self, now: float) -> None:
        if now - self._last_cleanup <= self._cleanup_interval:
            return
        self._last_cleanup = now
        stale_keys = []
        for key, timestamps in self._history.items():
            recent = [ts for ts in timestamps if now - ts < 300.0]
            if recent:
                self._history[key] = recent
            else:
                stale_keys.append(key)
        for key in stale_keys:
            del self._history[key]


RATE_LIMITER = SlidingWindowRateLimiter()


def get_client_ip(request: Request) -> str:
    """Extracts client IP; honors proxy headers only when explicitly trusted."""
    client_host = request.client.host if request.client and request.client.host else "127.0.0.1"
    trust_proxy = os.getenv("TRUST_PROXY_HEADERS", "").lower() == "true"
    if trust_proxy and _is_trusted_proxy(client_host):
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip.strip()
    return client_host


def enforce_ai_rate_limit(request: Request, max_requests: int = 20, window_seconds: float = 60.0) -> None:
    """Enforces sliding-window rate limit on AI endpoints; raises HTTP 429 on breach."""
    client_ip = get_client_ip(request)
    endpoint = request.url.path
    key = f"{client_ip}:{endpoint}"

    allowed, _, retry_after = RATE_LIMITER.is_allowed(
        key, max_requests=max_requests, window_seconds=window_seconds
    )
    if not allowed:
        logger.warning(
            "rate_limit_exceeded",
            extra={
                "client_ip": client_ip,
                "path": endpoint,
                "retry_after": retry_after,
                "request_id": getattr(request.state, "request_id", "unknown"),
            },
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded for AI generation. Please wait {int(retry_after)} seconds before trying again.",
            headers={
                "Retry-After": str(int(retry_after)),
                "X-RateLimit-Limit": str(max_requests),
                "X-RateLimit-Remaining": "0",
            },
        )
