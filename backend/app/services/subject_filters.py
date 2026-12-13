"""Hide SAMPLE shell subjects from student-facing APIs."""

from __future__ import annotations

from app.models import Subject


def is_sample_subject_code(code: str | None) -> bool:
    return "SAMPLE" in (code or "").upper()


def is_student_facing_subject(subject: Subject) -> bool:
    if not subject.is_active:
        return False
    return not is_sample_subject_code(subject.code)