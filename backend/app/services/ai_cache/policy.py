"""Explicit cache eligibility and TTL policies."""

from __future__ import annotations

from app.config import get_settings
from app.services.ai_cache.types import CachePurpose, GenerationCacheSpec

_runtime_enabled_override: bool | None = None


def set_cache_enabled_override(enabled: bool | None) -> None:
    """Runtime toggle for admin (None = use environment)."""
    global _runtime_enabled_override
    _runtime_enabled_override = enabled


def cache_effectively_enabled() -> bool:
    settings = get_settings()
    if _runtime_enabled_override is not None:
        return _runtime_enabled_override
    return settings.ai_cache_enabled


def is_cache_eligible(spec: GenerationCacheSpec) -> bool:
    if not cache_effectively_enabled():
        return False
    if spec.includes_student_answer or spec.includes_student_private_context:
        return False
    if spec.has_dialogue_history:
        return False
    if spec.purpose == CachePurpose.EVALUATION:
        return False
    if spec.purpose == CachePurpose.TUTOR_FIRST_TURN:
        return bool(spec.normalized_question.strip())
    if spec.purpose == CachePurpose.CHAPTER_PRACTICE_QUESTIONS:
        return spec.chapter_id is not None and bool(spec.context_fingerprint)
    if spec.purpose == CachePurpose.OTHER:
        return False
    return False


def ttl_seconds_for(spec: GenerationCacheSpec) -> int:
    settings = get_settings()  # noqa: F841 — kept for symmetry with future per-env TTL
    if spec.purpose == CachePurpose.CHAPTER_PRACTICE_QUESTIONS:
        return settings.ai_cache_ttl_practice_questions
    return settings.ai_cache_default_ttl