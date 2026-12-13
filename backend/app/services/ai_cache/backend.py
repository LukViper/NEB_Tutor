"""Optional Redis cache backend."""

from __future__ import annotations

import json
import logging
import uuid
from abc import ABC, abstractmethod
from typing import Any

from app.config import get_settings
from app.services.ai_cache.metrics import get_metrics
from app.services.ai_cache.types import CachedGenerationPayload

logger = logging.getLogger(__name__)

_RELEASE_LOCK_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
  return redis.call("del", KEYS[1])
else
  return 0
end
"""


class CacheBackend(ABC):
    @abstractmethod
    async def ping(self) -> bool: ...

    @abstractmethod
    async def get_payload(self, value_key: str) -> CachedGenerationPayload | None: ...

    @abstractmethod
    async def set_payload(
        self,
        value_key: str,
        payload: CachedGenerationPayload,
        ttl_seconds: int,
        *,
        subject_code: str | None = None,
        curriculum_version: str | None = None,
        digest: str = "",
    ) -> bool: ...

    @abstractmethod
    async def acquire_lock(self, lock_key: str, ttl_seconds: int) -> str | None: ...

    @abstractmethod
    async def release_lock(self, lock_key: str, token: str) -> None: ...

    @abstractmethod
    async def delete_keys(self, keys: list[str]) -> int: ...

    @abstractmethod
    async def members_of_index(self, index_key: str) -> list[str]: ...

    @abstractmethod
    async def health(self) -> dict[str, Any]: ...


class NoopBackend(CacheBackend):
    async def ping(self) -> bool:
        return False

    async def get_payload(self, value_key: str) -> CachedGenerationPayload | None:
        return None

    async def set_payload(self, *args: Any, **kwargs: Any) -> bool:
        return False

    async def acquire_lock(self, lock_key: str, ttl_seconds: int) -> str | None:
        return None

    async def release_lock(self, lock_key: str, token: str) -> None:
        return None

    async def delete_keys(self, keys: list[str]) -> int:
        return 0

    async def members_of_index(self, index_key: str) -> list[str]:
        return []

    async def health(self) -> dict[str, Any]:
        return {"available": False, "reason": "cache_disabled_or_no_redis"}


class RedisCacheBackend(CacheBackend):
    def __init__(self, url: str, socket_timeout: float) -> None:
        from redis.asyncio import Redis

        self._redis = Redis.from_url(url, socket_timeout=socket_timeout, decode_responses=True)
        self._release_script = None

    async def _script(self):
        if self._release_script is None:
            self._release_script = await self._redis.register_script(_RELEASE_LOCK_LUA)
        return self._release_script

    async def ping(self) -> bool:
        try:
            return bool(await self._redis.ping())
        except Exception as exc:  # noqa: BLE001
            logger.warning("Redis ping failed: %s", exc)
            return False

    async def get_payload(self, value_key: str) -> CachedGenerationPayload | None:
        try:
            raw = await self._redis.get(value_key)
            if not raw:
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
        except Exception as exc:  # noqa: BLE001
            get_metrics().cache_read_failures += 1
            logger.warning("Redis cache read failed for %s: %s", value_key, exc)
            return None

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

        try:
            body = json.dumps(
                {
                    "text": payload.text,
                    "used_live_model": payload.used_live_model,
                    "input_tokens_est": payload.input_tokens_est,
                    "output_tokens_est": payload.output_tokens_est,
                },
                ensure_ascii=False,
            )
            ok = await self._redis.set(value_key, body, ex=ttl_seconds)
            if digest:
                if subject_code:
                    await self._redis.sadd(redis_subject_index_key(subject_code), digest)
                if curriculum_version:
                    await self._redis.sadd(redis_curriculum_index_key(curriculum_version), digest)
            return bool(ok)
        except Exception as exc:  # noqa: BLE001
            get_metrics().cache_write_failures += 1
            logger.warning("Redis cache write failed for %s: %s", value_key, exc)
            return False

    async def acquire_lock(self, lock_key: str, ttl_seconds: int) -> str | None:
        token = uuid.uuid4().hex
        try:
            acquired = await self._redis.set(lock_key, token, nx=True, ex=ttl_seconds)
            return token if acquired else None
        except Exception as exc:  # noqa: BLE001
            logger.warning("Redis lock acquire failed: %s", exc)
            return None

    async def release_lock(self, lock_key: str, token: str) -> None:
        try:
            script = await self._script()
            await script(keys=[lock_key], args=[token])
        except Exception as exc:  # noqa: BLE001
            logger.warning("Redis lock release failed: %s", exc)

    async def delete_keys(self, keys: list[str]) -> int:
        if not keys:
            return 0
        try:
            return int(await self._redis.delete(*keys))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Redis delete failed: %s", exc)
            return 0

    async def members_of_index(self, index_key: str) -> list[str]:
        try:
            return list(await self._redis.smembers(index_key))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Redis smembers failed: %s", exc)
            return []

    async def health(self) -> dict[str, Any]:
        ok = await self.ping()
        return {"available": ok, "backend": "redis"}

    async def close(self) -> None:
        try:
            await self._redis.aclose()
        except Exception:  # noqa: BLE001
            pass

    async def flush_all_ai_keys(self) -> int:
        """Delete all neb:ai:* keys (admin)."""
        count = 0
        try:
            async for key in self._redis.scan_iter(match="neb:ai:*", count=200):
                await self._redis.delete(key)
                count += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("Redis flush scan failed: %s", exc)
        return count


_backend: CacheBackend | None = None
_backend_url: str | None = None


async def get_cache_backend() -> CacheBackend:
    global _backend, _backend_url
    settings = get_settings()
    if not settings.ai_cache_enabled or not (settings.redis_url or "").strip():
        return NoopBackend()
    url = settings.redis_url.strip()
    if _backend is not None and _backend_url == url and isinstance(_backend, RedisCacheBackend):
        return _backend
    if _backend is not None and isinstance(_backend, RedisCacheBackend):
        await _backend.close()
    _backend = RedisCacheBackend(url, socket_timeout=settings.redis_socket_timeout_seconds)
    _backend_url = url
    return _backend


async def close_cache_backend() -> None:
    global _backend, _backend_url
    if isinstance(_backend, RedisCacheBackend):
        await _backend.close()
    _backend = None
    _backend_url = None


def reset_cache_backend_for_tests() -> None:
    global _backend, _backend_url
    _backend = None
    _backend_url = None