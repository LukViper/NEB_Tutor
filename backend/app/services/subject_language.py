"""Teaching language locked by NEB subject (not app language preference)."""

from __future__ import annotations

import re

_ENGLISH_REQUEST = re.compile(
    r"(?i)\b("
    r"in\s+english(?:\s+please)?"
    r"|english\s+please"
    r"|please\s+(?:reply|answer|explain|give(?:\s+the)?\s+answer)\s+in\s+english"
    r"|give\s+answer\s+in\s+english"
    r"|answer\s+in\s+english"
    r"|reply\s+in\s+english"
    r")\b"
)
_NEPALI_REQUEST = re.compile(
    r"(?i)(\b(in\s+nepali(?:\s+please)?|nepali\s+please|answer\s+in\s+nepali|नेपालीमा)\b|नेपालीमा\s+भन्नु)"
)


def requested_reply_language(message: str | None) -> str | None:
    """If the student explicitly asks for English or Nepali, honor that turn."""
    text = (message or "").strip()
    if not text:
        return None
    if _ENGLISH_REQUEST.search(text):
        return "en"
    if _NEPALI_REQUEST.search(text):
        return "ne"
    return None


def teaching_language_for_subject_code(subject_code: str | None) -> str | None:
    """Return mandated reply language for this subject, or None to use student preference."""
    code = (subject_code or "").strip().upper()
    if not code:
        return None
    if code.startswith("ENG") or code.startswith("COMP"):
        return "en"
    if code.startswith("NEP") or code.startswith("SOC") or code.startswith("ECON"):
        return "ne"
    return None


def resolve_teaching_language(
    *,
    subject_code: str | None,
    user_language: str = "en",
    message: str | None = None,
    recent_student_messages: list[str] | None = None,
) -> str:
    """Explicit student language request wins; else subject mandate; else settings."""
    for text in [message, *(recent_student_messages or [])]:
        requested = requested_reply_language(text)
        if requested:
            return requested
    mandated = teaching_language_for_subject_code(subject_code)
    if mandated:
        return mandated
    lang = (user_language or "en").strip().lower()
    return "ne" if lang.startswith("ne") else "en"


def language_display_name(language: str) -> str:
    return "Nepali" if (language or "").startswith("ne") else "English"