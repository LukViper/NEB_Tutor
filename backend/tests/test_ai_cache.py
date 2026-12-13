"""AI shared cache and single-flight tests."""

from __future__ import annotations

import asyncio
import os
from unittest.mock import patch

import pytest

from app.config import get_settings
from app.services.ai_cache.backend import reset_cache_backend_for_tests
from app.services.ai_cache.keys import cache_key_digest, context_fingerprint_from_text
from app.services.ai_cache.metrics import get_metrics, reset_metrics
from app.services.ai_cache.policy import is_cache_eligible, set_cache_enabled_override
from app.services.ai_cache.service import get_or_generate
from app.services.ai_cache.types import CachedGenerationPayload, CachePurpose, GenerationCacheSpec
from app.services.ai_cache.versions import DEFAULT_CURRICULUM_VERSION, SYSTEM_PROMPT_VERSION


@pytest.fixture(autouse=True)
def _cache_test_env(monkeypatch):
    get_settings.cache_clear()
    reset_cache_backend_for_tests()
    reset_metrics()
    set_cache_enabled_override(None)
    monkeypatch.setenv("AI_CACHE_ENABLED", "true")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/15")
    get_settings.cache_clear()


@pytest.fixture
async def memory_cache_backend(monkeypatch):
    from app.services.ai_cache.memory_backend import MemoryCacheBackend

    backend = MemoryCacheBackend()

    async def _get_backend():
        return backend

    monkeypatch.setattr("app.services.ai_cache.service.get_cache_backend", _get_backend)
    monkeypatch.setattr("app.services.ai_cache.backend.get_cache_backend", _get_backend)
    yield backend


def _tutor_spec(**kwargs) -> GenerationCacheSpec:
    base = dict(
        purpose=CachePurpose.TUTOR_FIRST_TURN,
        normalized_question="What is photosynthesis?",
        language="en",
        curriculum_version=DEFAULT_CURRICULUM_VERSION,
        subject_code="SCI",
        chapter_id=1,
        topic_id=None,
        teaching_phase="understand",
        system_prompt_version=SYSTEM_PROMPT_VERSION,
        prompt_template_version="tutor-prompt-v1",
        model_identifier="test-model",
        generation_parameters={"temperature": 0.35, "max_tokens": 1024},
        context_fingerprint=context_fingerprint_from_text("plants make food using sunlight"),
        has_dialogue_history=False,
    )
    base.update(kwargs)
    return GenerationCacheSpec(**base)


@pytest.mark.asyncio
async def test_cache_hit_on_second_request(memory_cache_backend):
    calls = 0

    async def gen():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return f"answer-{calls}", True

    spec = _tutor_spec()
    t1, _, m1 = await get_or_generate(spec, gen, prompt_for_token_estimate="prompt")
    t2, _, m2 = await get_or_generate(spec, gen, prompt_for_token_estimate="prompt")

    assert t1 == t2 == "answer-1"
    assert calls == 1
    assert m1.generation_performed is True
    assert m2.cache_hit is True


@pytest.mark.asyncio
async def test_different_subjects_different_keys(memory_cache_backend):
    d1 = cache_key_digest(_tutor_spec(subject_code="SCI"))
    d2 = cache_key_digest(_tutor_spec(subject_code="MATH"))
    assert d1 != d2


@pytest.mark.asyncio
async def test_different_languages_different_keys():
    d1 = cache_key_digest(_tutor_spec(language="en"))
    d2 = cache_key_digest(_tutor_spec(language="ne"))
    assert d1 != d2


@pytest.mark.asyncio
async def test_different_curriculum_versions_different_keys():
    d1 = cache_key_digest(_tutor_spec(curriculum_version="v1"))
    d2 = cache_key_digest(_tutor_spec(curriculum_version="v2"))
    assert d1 != d2


@pytest.mark.asyncio
async def test_personalized_evaluation_not_eligible():
    spec = GenerationCacheSpec(
        purpose=CachePurpose.EVALUATION,
        normalized_question="grade this",
        language="en",
        includes_student_answer=True,
    )
    assert is_cache_eligible(spec) is False


@pytest.mark.asyncio
async def test_dialogue_continuation_not_eligible():
    assert is_cache_eligible(_tutor_spec(has_dialogue_history=True)) is False


@pytest.mark.asyncio
async def test_hundred_concurrent_single_generation(memory_cache_backend):
    calls = 0

    async def gen():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.15)
        return "shared-answer", True

    spec = _tutor_spec(normalized_question="Define force in physics?")
    results = await asyncio.gather(*[get_or_generate(spec, gen, prompt_for_token_estimate="p") for _ in range(100)])
    texts = {t for t, _, _ in results}
    assert texts == {"shared-answer"}
    assert calls == 1
    metrics = get_metrics().snapshot()
    assert metrics["ai_generations"] == 1


@pytest.mark.asyncio
async def test_failed_generation_not_cached(memory_cache_backend):
    calls = 0

    async def gen():
        nonlocal calls
        calls += 1
        raise RuntimeError("provider down")

    spec = _tutor_spec(normalized_question="fail case")
    with pytest.raises(RuntimeError):
        await get_or_generate(spec, gen)
    with pytest.raises(RuntimeError):
        await get_or_generate(spec, gen)
    assert calls == 2


@pytest.mark.asyncio
async def test_redis_unavailable_falls_back(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.delenv("REDIS_URL", raising=False)
    os.environ.pop("REDIS_URL", None)
    get_settings.cache_clear()
    reset_cache_backend_for_tests()

    calls = 0

    async def gen():
        nonlocal calls
        calls += 1
        return "direct", True

    spec = _tutor_spec()
    text, _, meta = await get_or_generate(spec, gen)
    assert text == "direct"
    assert meta.cache_hit is False
    assert calls == 1


@pytest.mark.asyncio
async def test_expired_entry_regenerates(memory_cache_backend):
    from app.services.ai_cache.keys import redis_value_key

    spec = _tutor_spec(normalized_question="ttl test")
    digest = cache_key_digest(spec)
    key = redis_value_key(digest)
    await memory_cache_backend.set_payload(
        key,
        CachedGenerationPayload(text="stale", used_live_model=True, input_tokens_est=1, output_tokens_est=1),
        ttl_seconds=1,
    )
    await asyncio.sleep(1.1)

    calls = 0

    async def gen():
        nonlocal calls
        calls += 1
        return "fresh", True

    text, _, meta = await get_or_generate(spec, gen)
    assert text == "fresh"
    assert calls == 1
    assert meta.generation_performed is True