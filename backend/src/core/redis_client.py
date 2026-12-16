"""Redis cache, job status, and rate-limiter with clean local memory fallback."""

from __future__ import annotations

import json
import time
from typing import Any, Optional

from ..config import get_settings


class CacheStore:
    def __init__(self, redis_url: str) -> None:
        self._memory: dict[str, tuple[str, float]] = {}
        self._client = None
        try:
            import redis  # type: ignore

            client = redis.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=1.5)
            client.ping()
            self._client = client
        except Exception:
            self._client = None

    def ping(self) -> bool:
        if self._client is not None:
            try:
                return bool(self._client.ping())
            except Exception:
                return False
        return False

    def get_json(self, key: str) -> Optional[Any]:
        if self._client is not None:
            try:
                raw = self._client.get(key)
                return json.loads(raw) if raw else None
            except Exception:
                pass
        item = self._memory.get(key)
        if not item:
            return None
        raw, exp = item
        if exp < time.time():
            self._memory.pop(key, None)
            return None
        return json.loads(raw)

    def set_json(self, key: str, value: Any, ttl_seconds: int = 900) -> None:
        raw = json.dumps(value, default=str)
        if self._client is not None:
            try:
                self._client.setex(key, ttl_seconds, raw)
                return
            except Exception:
                pass
        self._memory[key] = (raw, time.time() + ttl_seconds)

    def delete(self, key: str) -> None:
        if self._client is not None:
            try:
                self._client.delete(key)
            except Exception:
                pass
        self._memory.pop(key, None)

    def check_rate_limit(self, key: str, limit: int = 20, window_seconds: int = 60) -> bool:
        if self._client is not None:
            try:
                cnt = self._client.incr(key)
                if cnt == 1:
                    self._client.expire(key, window_seconds)
                return int(cnt) <= limit
            except Exception:
                pass
        now = time.time()
        raw = self._memory.get(key)
        if not raw or raw[1] < now:
            self._memory[key] = ("1", now + window_seconds)
            return True
        cnt = int(raw[0]) + 1
        self._memory[key] = (str(cnt), raw[1])
        return cnt <= limit


_store: Optional[CacheStore] = None


def get_cache() -> CacheStore:
    global _store
    if _store is None:
        _store = CacheStore(get_settings().redis_url)
    return _store


def reset_cache_for_tests() -> None:
    global _store
    _store = CacheStore("redis://invalid-test-fallback:6379/0")
