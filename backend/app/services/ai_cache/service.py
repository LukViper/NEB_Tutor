"""Shared AI cache — get-or-generate with single-flight."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import get_settings
from app.services.ai_cache import coalesce
from app.services.ai_cache.backend import NoopBackend, RedisCacheBackend, get_cache_backend
from app.services.ai_cache.keys import (
    cache_key_digest,
    redis_curriculum_index_key,
    redis_lock_key,
    redis_subject_index_key,
    redis_value_key,
)
from app.services.ai_cache.metrics import LookupTimer, get_metrics
from app.services.ai_cache.policy import cache_effectively_enabled, is_cache_eligible, ttl_seconds_for
from app.services.ai_cache.types import CachedGenerationPayload, CacheLookupMeta, GenerationCacheSpec

logger = logging.getLogger(__name__)

GenerateFn = Callable[[], Awaitable[tuple[str, bool]]]


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _valid_generation(text: str) -> bool:
    from app.services.ai_cache.quality import is_degenerate_reply

    t = (text or "").strip()
    return bool(t) and not is_degenerate_reply(t)


async def get_or_generate(
    spec: GenerationCacheSpec,
    generate_fn: GenerateFn,
    *,
    prompt_for_token_estimate: str = "",
) -> tuple[str, bool, CacheLookupMeta]:
    settings = get_settings()
    metrics = get_metrics()
    metrics.total_ai_requests += 1
    meta = CacheLookupMeta(cache_enabled=cache_effectively_enabled())

    if not is_cache_eligible(spec):
        meta.cache_eligible = False
        t0 = time.perf_counter()
        text, used = await generate_fn()
        metrics.record_generation((time.perf_counter() - t0) * 1000)
        meta.generation_performed = True
        return text, used, meta

    meta.cache_eligible = True
    digest = cache_key_digest(spec)
    meta.cache_key_digest = digest
    value_key = redis_value_key(digest)
    lock_key = redis_lock_key(digest)

    backend = await get_cache_backend()
    if isinstance(backend, NoopBackend):
        t0 = time.perf_counter()
        text, used = await generate_fn()
        metrics.record_generation((time.perf_counter() - t0) * 1000)
        meta.generation_performed = True
        return text, used, meta

    with LookupTimer():
        cached = await backend.get_payload(value_key)
    if cached is not None:
        metrics.record_hit(cached.input_tokens_est, cached.output_tokens_est)
        meta.cache_hit = True
        return cached.text, cached.used_live_model, meta

    metrics.record_miss()

    is_leader, inflight = await coalesce.register_waiter(digest)
    if not is_leader:
        metrics.coalesced_waits += 1
        try:
            text, used = await coalesce.wait_on_follower(inflight, settings.ai_cache_wait_timeout)
            metrics.duplicate_prevented += 1
            meta.coalesced = True
            meta.cache_hit = True
            return text, used, meta
        except Exception as exc:  # noqa: BLE001
            logger.info("Coalesce wait failed (%s); falling back to direct generation", exc)
            t0 = time.perf_counter()
            text, used = await generate_fn()
            metrics.record_generation((time.perf_counter() - t0) * 1000)
            meta.generation_performed = True
            return text, used, meta

    lock_token: str | None = None
    try:
        lock_token = await backend.acquire_lock(lock_key, settings.ai_cache_lock_ttl)
        if lock_token:
            with LookupTimer():
                cached = await backend.get_payload(value_key)
            if cached is not None:
                metrics.record_hit(cached.input_tokens_est, cached.output_tokens_est)
                meta.cache_hit = True
                await coalesce.complete_leader(digest, inflight, (cached.text, cached.used_live_model), None)
                return cached.text, cached.used_live_model, meta
        else:
            # Another worker holds the lock — poll Redis
            cached = await _wait_for_cache_value(backend, value_key, settings.ai_cache_wait_timeout)
            if cached is not None:
                metrics.record_hit(cached.input_tokens_est, cached.output_tokens_est)
                metrics.duplicate_prevented += 1
                meta.cache_hit = True
                meta.coalesced = True
                await coalesce.complete_leader(digest, inflight, (cached.text, cached.used_live_model), None)
                return cached.text, cached.used_live_model, meta

        t0 = time.perf_counter()
        try:
            text, used = await generate_fn()
        except Exception as exc:
            await coalesce.complete_leader(digest, inflight, None, exc)
            raise
        elapsed = (time.perf_counter() - t0) * 1000
        metrics.record_generation(elapsed)
        meta.generation_performed = True

        if not _valid_generation(text):
            await coalesce.complete_leader(digest, inflight, (text, used), None)
            return text, used, meta

        payload = CachedGenerationPayload(
            text=text,
            used_live_model=used,
            input_tokens_est=_estimate_tokens(prompt_for_token_estimate),
            output_tokens_est=_estimate_tokens(text),
        )
        ttl = ttl_seconds_for(spec)
        await backend.set_payload(
            value_key,
            payload,
            ttl,
            subject_code=spec.subject_code,
            curriculum_version=spec.curriculum_version,
            digest=digest,
        )
        await coalesce.complete_leader(digest, inflight, (text, used), None)
        return text, used, meta
    finally:
        if lock_token:
            await backend.release_lock(lock_key, lock_token)


async def _wait_for_cache_value(backend: Any, value_key: str, timeout: float) -> CachedGenerationPayload | None:
    deadline = time.perf_counter() + timeout
    delay = 0.05
    while time.perf_counter() < deadline:
        with LookupTimer():
            hit = await backend.get_payload(value_key)
        if hit is not None:
            return hit
        await asyncio.sleep(delay + random.uniform(0, delay * 0.3))
        delay = min(delay * 1.5, 1.0)
    return None


async def cache_health() -> dict[str, Any]:
    settings = get_settings()
    backend = await get_cache_backend()
    base = await backend.health()
    base["enabled"] = cache_effectively_enabled()
    base["env_enabled"] = settings.ai_cache_enabled
    base["redis_configured"] = bool((settings.redis_url or "").strip())
    base["cache_version"] = settings.ai_cache_version
    base["metrics"] = get_metrics().snapshot()
    return base


async def clear_all_cache() -> int:
    backend = await get_cache_backend()
    if isinstance(backend, RedisCacheBackend):
        return await backend.flush_all_ai_keys()
    return 0


async def clear_cache_for_subject(subject_code: str) -> int:
    backend = await get_cache_backend()
    if not isinstance(backend, RedisCacheBackend):
        return 0
    settings = get_settings()
    idx = redis_subject_index_key(subject_code)
    digests = await backend.members_of_index(idx)
    keys = [redis_value_key(d) for d in digests]
    keys.append(idx)
    deleted = await backend.delete_keys(keys)
    return deleted


async def clear_cache_for_curriculum(curriculum_version: str) -> int:
    backend = await get_cache_backend()
    if not isinstance(backend, RedisCacheBackend):
        return 0
    idx = redis_curriculum_index_key(curriculum_version or get_settings().ai_cache_curriculum_version)
    digests = await backend.members_of_index(idx)
    keys = [redis_value_key(d) for d in digests]
    keys.append(idx)
    return await backend.delete_keys(keys)