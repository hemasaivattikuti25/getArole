"""Shared Async & Pooled Sync Supabase client lifecycle manager."""
import asyncio
import logging
import os
import threading
from typing import Any, Dict, Optional

from dotenv import load_dotenv
import httpx

load_dotenv()

logger = logging.getLogger("sre.supabase")


class SupabaseClientManager:
    """Manages per-event-loop Supabase async clients and pooled sync PostgREST HTTP connections."""

    def __init__(self) -> None:
        self.url = (os.getenv("SUPABASE_URL") or "").strip().strip("'\"").rstrip("/")
        self.key = (
            os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or ""
        ).strip().strip("'\"")
        self._clients_by_loop: Dict[Any, Any] = {}
        self._init_locks_by_loop: Dict[Any, asyncio.Lock] = {}
        self._thread_lock = threading.Lock()
        self._rest_http_client: Optional[httpx.Client] = None
        self._sync_client: Optional[Any] = None

    def is_connected(self) -> bool:
        return bool(self.url and self.key)

    def _get_init_lock(self) -> asyncio.Lock:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        with self._thread_lock:
            if loop not in self._init_locks_by_loop:
                self._init_locks_by_loop[loop] = asyncio.Lock()
            return self._init_locks_by_loop[loop]

    async def get_async_client(self) -> Optional[Any]:
        if not self.is_connected():
            return None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop in self._clients_by_loop:
            return self._clients_by_loop[loop]

        async with self._get_init_lock():
            if loop in self._clients_by_loop:
                return self._clients_by_loop[loop]
            try:
                from supabase import create_async_client

                client = await create_async_client(self.url, self.key)
                self._clients_by_loop[loop] = client
                return client
            except Exception as exc:
                logger.warning(f"[Supabase] Async client initialization failed: {exc}")
                return None

    def get_sync_client(self) -> Any:
        if not self.is_connected():
            raise RuntimeError("Missing SUPABASE_URL or SUPABASE_KEY/SUPABASE_SERVICE_ROLE_KEY")
        if self._sync_client is None:
            from supabase import create_client

            self._sync_client = create_client(self.url, self.key)
        return self._sync_client

    def get_rest_http_client(self) -> httpx.Client:
        if self._rest_http_client is None or getattr(self._rest_http_client, "is_closed", False):
            self._rest_http_client = httpx.Client(
                timeout=httpx.Timeout(15.0, connect=5.0),
                limits=httpx.Limits(max_keepalive_connections=20, max_connections=50),
            )
        return self._rest_http_client

    def close_rest_http_client(self) -> None:
        if self._rest_http_client and not getattr(self._rest_http_client, "is_closed", False):
            try:
                self._rest_http_client.close()
            except Exception as exc:
                logger.debug(f"Error closing REST HTTP client: {exc}")
            finally:
                self._rest_http_client = None

    async def close(self) -> None:
        for _, client in list(self._clients_by_loop.items()):
            try:
                if hasattr(client, "aclose"):
                    await client.aclose()
                elif hasattr(client, "postgrest") and hasattr(client.postgrest, "aclose"):
                    await client.postgrest.aclose()
            except Exception as exc:
                logger.debug(f"Error closing Supabase client: {exc}")
        self._clients_by_loop.clear()
        self.close_rest_http_client()


supabase_client_manager = SupabaseClientManager()
