"""Reject unusable AI generations so they are never cached or shown as-is."""

from __future__ import annotations

import re
from collections import Counter


def is_degenerate_reply(reply: str) -> bool:
    """True for empty replies, runaway length, or token/phrase loops."""
    text = (reply or "").strip()
    if not text:
        return True
    if len(text) > 2500:
        return True
    words = re.findall(r"\S+", text)
    if len(words) < 12:
        return False
    run = 1
    for i in range(1, len(words)):
        if words[i] == words[i - 1]:
            run += 1
            if run >= 8:
                return True
        else:
            run = 1
    word, count = Counter(words).most_common(1)[0]
    if len(word) >= 2 and count >= 12 and count / len(words) >= 0.22:
        return True
    return False