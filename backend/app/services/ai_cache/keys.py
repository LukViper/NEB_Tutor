"""SHA-256 cache keys from canonical generation parameters."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.config import get_settings
from app.services.ai_cache.normalize import normalize_language, normalize_question
from app.services.ai_cache.types import GenerationCacheSpec


def _canonical_generation_dict(spec: GenerationCacheSpec) -> dict[str, Any]:
    settings = get_settings()
    return {
        "cache_version": settings.ai_cache_version,
        "purpose": spec.purpose.value,
        "grade": spec.grade,
        "curriculum_version": spec.curriculum_version or settings.ai_cache_curriculum_version,
        "subject_code": (spec.subject_code or "").upper(),
        "chapter_id": spec.chapter_id,
        "topic_id": spec.topic_id,
        "question": normalize_question(spec.normalized_question),
        "language": normalize_language(spec.language),
        "teaching_phase": spec.teaching_phase or "",
        "answer_style": spec.answer_style or "",
        "difficulty": spec.difficulty or "",
        "system_prompt_version": spec.system_prompt_version,
        "prompt_template_version": spec.prompt_template_version,
        "model": spec.model_identifier,
        "generation_parameters": spec.generation_parameters,
        "context_fingerprint": spec.context_fingerprint,
    }


def cache_key_digest(spec: GenerationCacheSpec) -> str:
    payload = _canonical_generation_dict(spec)
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def redis_value_key(digest: str) -> str:
    settings = get_settings()
    return f"neb:ai:{settings.ai_cache_version}:v:{digest}"


def redis_lock_key(digest: str) -> str:
    return f"{redis_value_key(digest)}:lock"


def redis_subject_index_key(subject_code: str) -> str:
    settings = get_settings()
    code = (subject_code or "").upper()
    return f"neb:ai:{settings.ai_cache_version}:idx:subject:{code}"


def redis_curriculum_index_key(curriculum_version: str) -> str:
    settings = get_settings()
    return f"neb:ai:{settings.ai_cache_version}:idx:curriculum:{curriculum_version}"


def context_fingerprint_from_text(context: str) -> str:
    if not context:
        return ""
    normalized = normalize_question(context)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]