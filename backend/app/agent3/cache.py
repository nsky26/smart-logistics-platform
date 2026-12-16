"""Redis cache & idempotency store with automatic in-memory fallback."""

from __future__ import annotations

import json
import time
from typing import Any, Optional

from app.agent3.config import Agent3Settings, get_agent3_settings


class IdempotencyAndQuoteCache:
    """Caches idempotency keys and live quotes in Redis (or in-memory fallback)."""

    def __init__(self, settings: Agent3Settings | None = None):
        self.settings = settings or get_agent3_settings()
        self._memory: dict[str, tuple[float, str]] = {}
        self._redis = None
        if self.settings.enable_redis:
            try:
                import redis  # type: ignore

                client = redis.Redis.from_url(self.settings.redis_url, decode_responses=True)
                client.ping()
                self._redis = client
            except Exception:
                self._redis = None

    def set_if_absent(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> bool:
        """Atomically set key if not present (used for outreach idempotency)."""
        ttl = ttl_seconds or self.settings.idempotency_ttl_seconds
        payload = json.dumps(value)
        if self._redis is not None:
            return bool(self._redis.set(key, payload, nx=True, ex=ttl))

        now = time.time()
        existing = self._memory.get(key)
        if existing and existing[0] > now:
            return False
        self._memory[key] = (now + ttl, payload)
        return True

    def get(self, key: str) -> Optional[Any]:
        if self._redis is not None:
            raw = self._redis.get(key)
            return json.loads(raw) if raw else None

        existing = self._memory.get(key)
        if not existing:
            return None
        expires_at, payload = existing
        if expires_at <= time.time():
            self._memory.pop(key, None)
            return None
        return json.loads(payload)

    def set(self, key: str, value: Any, ttl_seconds: Optional[int] = None) -> None:
        ttl = ttl_seconds or self.settings.idempotency_ttl_seconds
        payload = json.dumps(value)
        if self._redis is not None:
            self._redis.set(key, payload, ex=ttl)
            return
        self._memory[key] = (time.time() + ttl, payload)
