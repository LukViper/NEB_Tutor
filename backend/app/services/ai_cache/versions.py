"""Cache invalidation versions — bump when prompts or curriculum change materially."""

from __future__ import annotations

# Keep in sync with tutor SYSTEM_PROMPT changes.
SYSTEM_PROMPT_VERSION = "tutor-v2"

# Chapter practice question JSON template.
PRACTICE_PROMPT_TEMPLATE_VERSION = "practice-questions-v2-see-bank"

# Default curriculum bundle id (Grade 10 CDC 2082 set).
DEFAULT_CURRICULUM_VERSION = "neb-g10-cdc-2082"