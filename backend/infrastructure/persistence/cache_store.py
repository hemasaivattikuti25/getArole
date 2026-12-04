"""Stampede-safe L1 TTL memory cache and bounded-LRU per-user async mutex registry."""
import asyncio
from collections import OrderedDict
import threading
import time
from typing import Any, Dict, List, Optional


class L1MemoryCache:
    """In-memory write-through TTL cache with per-event-loop anti-stampede locking."""

    def __init__(self, ttl_seconds: float = 15.0) -> None:
        self.ttl_seconds = ttl_seconds
        self._items: List[Dict[str, Any]] = []
        self._timestamp: float = 0.0
        self._fetched_limit: int = 0
        self._fetch_locks: Dict[Any, asyncio.Lock] = {}

    def get(self, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        if not self._items:
            return []
        return self._items[:limit] if limit is not None else list(self._items)

    def is_fresh(self, min_limit: int = 0) -> bool:
        return (
            bool(self._items)
            and (time.time() - self._timestamp < self.ttl_seconds)
            and self._fetched_limit >= min_limit
        )

    def age_seconds(self) -> float:
        return round(time.time() - self._timestamp, 1) if self._timestamp else 0.0

    def set(self, items: List[Dict[str, Any]], fetched_limit: Optional[int] = None) -> None:
        self._items = list(items)
        self._timestamp = time.time()
        self._fetched_limit = fetched_limit if fetched_limit is not None else len(items)

    def get_fetch_lock(self) -> asyncio.Lock:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop not in self._fetch_locks:
            self._fetch_locks[loop] = asyncio.Lock()
        return self._fetch_locks[loop]


JOB_L1_CACHE = L1MemoryCache(ttl_seconds=15.0)

# Global User Mutex Registry with Bounded LRU Eviction (Max 5,000 active locks)
_USER_LOCKS: OrderedDict = OrderedDict()
_MAX_MUTEX_LOCKS = 5000
_USER_LOCKS_MUTEX = threading.Lock()


def get_user_lock(uid: str) -> asyncio.Lock:
    """Returns an async lock bound to the active running event loop with LRU bounded capacity."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    key = (loop, uid)
    with _USER_LOCKS_MUTEX:
        if key in _USER_LOCKS:
            _USER_LOCKS.move_to_end(key)
            return _USER_LOCKS[key]
        if len(_USER_LOCKS) >= _MAX_MUTEX_LOCKS:
            _USER_LOCKS.popitem(last=False)
        lock = asyncio.Lock()
        _USER_LOCKS[key] = lock
        return lock
