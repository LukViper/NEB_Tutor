"""Types for shared AI response caching."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class CachePurpose(str, Enum):
    TUTOR_FIRST_TURN = "tutor_first_turn"
    CHAPTER_PRACTICE_QUESTIONS = "chapter_practice_questions"
    EVALUATION = "evaluation"
    OTHER = "other"


@dataclass(frozen=True)
class GenerationCacheSpec:
    """Inputs that materially affect a reusable generation."""

    purpose: CachePurpose
    normalized_question: str
    language: str
    grade: str = "10"
    curriculum_version: str = ""
    subject_code: str | None = None
    chapter_id: int | None = None
    topic_id: int | None = None
    teaching_phase: str | None = None
    answer_style: str | None = None
    difficulty: str | None = None
    system_prompt_version: str = ""
    prompt_template_version: str = ""
    model_identifier: str = ""
    generation_parameters: dict[str, Any] = field(default_factory=dict)
    context_fingerprint: str = ""
    # Explicit policy flags (must be false for shared cache)
    has_dialogue_history: bool = False
    includes_student_answer: bool = False
    includes_student_private_context: bool = False


@dataclass
class CachedGenerationPayload:
    text: str
    used_live_model: bool
    input_tokens_est: int = 0
    output_tokens_est: int = 0


@dataclass
class CacheLookupMeta:
    cache_enabled: bool = False
    cache_eligible: bool = False
    cache_hit: bool = False
    cache_key_digest: str | None = None
    coalesced: bool = False
    generation_performed: bool = False