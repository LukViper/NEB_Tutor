"""In-memory cache backend for unit tests only (single process)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any

from app.services.ai_cache.types import CachedGenerationPayload


class MemoryCacheBackend:
    """Test double with Redis-like locking semantics in one process."""

    def __init__(self) -> None:
        self._values: dict[str, tuple[str, float | None]] = {}
        self._locks: dict[str, tuple[str, float]] = {}
        self._indices: dict[str, set[str]] = {}
        self._guard = asyncio.Lock()

    async def ping(self) -> bool:
        return True

    async def get_payload(self, value_key: str) -> CachedGenerationPayload | None:
        async with self._guard:
            item = self._values.get(value_key)
            if not item:
                return None
            raw, expires = item
            if expires is not None and time.monotonic() > expires:
                del self._values[value_key]
                return None
            data = json.loads(raw)
            text = (data.get("text") or "").strip()
            if not text:
                return None
            return CachedGenerationPayload(
                text=text,
                used_live_model=bool(data.get("used_live_model", True)),
                input_tokens_est=int(data.get("input_tokens_est") or 0),
                output_tokens_est=int(data.get("output_tokens_est") or 0),
            )

    async def set_payload(
        self,
        value_key: str,
        payload: CachedGenerationPayload,
        ttl_seconds: int,
        *,
        subject_code: str | None = None,
        curriculum_version: str | None = None,
        digest: str = "",
    ) -> bool:
        from app.services.ai_cache.keys import redis_curriculum_index_key, redis_subject_index_key

        body = json.dumps(
            {
                "text": payload.text,
                "used_live_model": payload.used_live_model,
                "input_tokens_est": payload.input_tokens_est,
                "output_tokens_est": payload.output_tokens_est,
            },
            ensure_ascii=False,
        )
        expires = time.monotonic() + ttl_seconds if ttl_seconds > 0 else None
        async with self._guard:
            self._values[value_key] = (body, expires)
            if digest:
                if subject_code:
                    self._indices.setdefault(redis_subject_index_key(subject_code), set()).add(digest)
                if curriculum_version:
                    self._indices.setdefault(redis_curriculum_index_key(curriculum_version), set()).add(digest)
        return True

    async def acquire_lock(self, lock_key: str, ttl_seconds: int) -> str | None:
        token = uuid.uuid4().hex
        now = time.monotonic()
        async with self._guard:
            existing = self._locks.get(lock_key)
            if existing and existing[1] > now:
                return None
            self._locks[lock_key] = (token, now + ttl_seconds)
            return token

    async def release_lock(self, lock_key: str, token: str) -> None:
        async with self._guard:
            existing = self._locks.get(lock_key)
            if existing and existing[0] == token:
                del self._locks[lock_key]

    async def delete_keys(self, keys: list[str]) -> int:
        async with self._guard:
            n = 0
            for k in keys:
                if k in self._values:
                    del self._values[k]
                    n += 1
                if k in self._locks:
                    del self._locks[k]
                    n += 1
                if k in self._indices:
                    del self._indices[k]
                    n += 1
            return n

    async def members_of_index(self, index_key: str) -> list[str]:
        async with self._guard:
            return list(self._indices.get(index_key, set()))

    async def health(self) -> dict[str, Any]:
        return {"available": True, "backend": "memory-test"}

    async def flush_all_ai_keys(self) -> int:
        async with self._guard:
            n = len(self._values) + len(self._locks) + len(self._indices)
            self._values.clear()
            self._locks.clear()
            self._indices.clear()
            return n