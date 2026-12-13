"""Teaching language locked by NEB subject (not app language preference)."""

from __future__ import annotations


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
) -> str:
    """Subject mandate wins over settings (English → en only; Nepali/Social → ne only)."""
    mandated = teaching_language_for_subject_code(subject_code)
    if mandated:
        return mandated
    lang = (user_language or "en").strip().lower()
    return "ne" if lang.startswith("ne") else "en"


def language_display_name(language: str) -> str:
    return "Nepali" if (language or "").startswith("ne") else "English"