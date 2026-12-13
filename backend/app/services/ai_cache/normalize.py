"""Deterministic question normalization for cache keys."""

from __future__ import annotations

import re
import unicodedata


_MULTI_SPACE = re.compile(r"\s+")


def normalize_question(text: str) -> str:
    """Normalize harmless formatting without changing meaning."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", text)
    t = t.strip()
    t = _MULTI_SPACE.sub(" ", t)
    return t


def normalize_language(code: str | None) -> str:
    c = (code or "en").strip().lower()
    return c if c in {"en", "ne"} else c[:8]