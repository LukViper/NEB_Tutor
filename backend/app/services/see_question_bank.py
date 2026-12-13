"""SEE specification grids + question-bank templates (not a student-facing subject).

The NEBians Grade 10 PDF lives with the textbooks on disk. Practice generation uses it
for paper shape, topic marks, and *templates* — new isomorphic items, not copies.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.schemas.common import AssessmentConfig

logger = logging.getLogger(__name__)

QBANK_FILENAME = "NEB_G10_Question_Bank_Practice_Solutions_2082.pdf"

_SKIP_HEADINGS = {
    "outstanding",
    "excellent",
    "very good",
    "good",
    "satisfactory",
    "acceptable",
    "basic",
    "not graded",
    "what the grid implies",
    "ranked practice priorities",
}

_HEADING_RE = re.compile(r"(?m)^(\d+)\.(\d+)\s+(.+)$")
_MARK_RE = re.compile(r"\[(\d+(?:\s*\+\s*\d+)*)\]")
_CHAPTER_PREFIX_RE = re.compile(
    r"(?i)^(unit|chapter|lesson|अध्याय|एकाइ|पाठ)\s*[\d०-९]+[:.\s\-–—]*"
)


def question_bank_pdf() -> Path:
    repo = Path(__file__).resolve().parents[3]
    return repo / "curriculum" / "grade10" / QBANK_FILENAME


def paper_code(subject_code: str | None) -> str:
    code = (subject_code or "").upper()
    aliases = (
        ("OPTMATH", "OPTMATH"),
        ("ACCOUNT", "ACCOUNT"),
        ("COMP", "COMP"),
        ("ECON", "ECON"),
        ("MATH", "MATH"),
        ("SCI", "SCI"),
        ("SOC", "SOC"),
        ("ENG", "ENG"),
        ("NEP", "NEP"),
    )
    for prefix, key in aliases:
        if code == prefix or code.startswith(prefix + "-") or code.startswith(prefix):
            if prefix == "MATH" and code.startswith("OPT"):
                continue
            return key
    return "GENERIC"


# CDC / SEE grids as printed in the question bank (edition 1.0, 2082).
SEE_PAPERS: dict[str, dict[str, Any]] = {
    "SCI": {
        "external_marks": 75,
        "minutes": 180,
        "groups": [
            {"code": "A", "kind": "mcq", "count": 10, "marks_each": 1, "total": 10},
            {"code": "B", "kind": "very_short", "count": 9, "marks_each": 1, "total": 9},
            {"code": "C", "kind": "short", "count": 14, "marks_each": 2, "total": 28},
            {"code": "D", "kind": "long", "count": 7, "marks_each": 4, "total": 28},
        ],
        "practice_mix": (("easy", 2, 1.0), ("medium", 2, 2.0), ("hard", 1, 4.0)),
        "item_hint": (
            "1-mark: one fact, unit, or MCQ. "
            "2-mark: two distinct points or definition + example. "
            "4-mark: four creditable steps (diagram / comparison / formula-substitution-answer-unit)."
        ),
    },
    "MATH": {
        "external_marks": 75,
        "minutes": 180,
        "groups": [
            {"code": "paper", "kind": "multi_part", "count": 16, "marks_each": None, "total": 75}
        ],
        "areas": {
            "sets": {"marks": 6, "questions": 1, "keys": ("set", "venn")},
            "arithmetic": {
                "marks": 13,
                "questions": 3,
                "keys": (
                    "tax",
                    "vat",
                    "money",
                    "exchange",
                    "compound",
                    "interest",
                    "population",
                    "depreciation",
                    "discount",
                ),
            },
            "mensuration": {
                "marks": 13,
                "questions": 3,
                "keys": (
                    "plane",
                    "cylinder",
                    "sphere",
                    "prism",
                    "pyramid",
                    "surface",
                    "volume",
                ),
            },
            "algebra": {
                "marks": 15,
                "questions": 3,
                "keys": (
                    "hcf",
                    "lcm",
                    "radical",
                    "surd",
                    "indices",
                    "fraction",
                    "equation",
                    "algebra",
                ),
            },
            "geometry": {
                "marks": 13,
                "questions": 3,
                "keys": ("triangle", "quadrilateral", "construction", "circle", "area of"),
            },
            "statistics_probability": {
                "marks": 11,
                "questions": 2,
                "keys": ("statistic", "probability", "mean", "median"),
            },
            "trigonometry": {"marks": 4, "questions": 1, "keys": ("trigono", "sin", "cos", "tan")},
        },
        "practice_mix": (("easy", 1, 1.0), ("medium", 2, 3.0), ("hard", 1, 4.0)),
        "item_hint": (
            "Mathematics items are multi-part. Bank 1-mark recall first, then 3-mark method, "
            "then 4-mark higher-ability. Show formula, substitution, working, and units."
        ),
    },
    "ENG": {
        "external_marks": 75,
        "minutes": 180,
        "groups": [
            {"code": "R", "kind": "reading", "count": 4, "marks_each": None, "total": 40},
            {"code": "W", "kind": "writing", "count": 4, "marks_each": None, "total": 24},
            {"code": "G", "kind": "grammar", "count": 11, "marks_each": 1, "total": 11},
        ],
        "practice_mix": (("easy", 2, 1.0), ("medium", 2, 2.0), ("hard", 1, 5.0)),
        "item_hint": (
            "Easy: grammar / one-word / T-F (1 mark). "
            "Medium: short reading or vocabulary (2 marks). "
            "Hard: a short writing task at 5 marks, SEE style — not a 4-mark science essay."
        ),
    },
    "NEP": {
        "external_marks": 75,
        "minutes": 180,
        "practice_mix": (("easy", 2, 1.0), ("medium", 2, 2.0), ("hard", 1, 5.0)),
        "item_hint": (
            "Follow SEE Nepali skills: शब्दभण्डार/व्याकरण (1), बुँदा/बोध (2), "
            "स्वतन्त्र वा व्यावहारिक लेखन (5)."
        ),
    },
    "SOC": {
        "external_marks": 75,
        "minutes": 180,
        "groups": [
            {"code": "A", "kind": "very_short", "count": 11, "marks_each": 1, "total": 11},
            {"code": "B", "kind": "short", "count": 8, "marks_each": 5, "total": 40},
            {"code": "C", "kind": "long", "count": 3, "marks_each": 8, "total": 24},
        ],
        "practice_mix": (("easy", 2, 1.0), ("medium", 1, 5.0), ("hard", 1, 8.0)),
        "item_hint": (
            "1-mark very short; 5-mark short (about five points); 8-mark long (structured essay)."
        ),
    },
    "OPTMATH": {
        "external_marks": 75,
        "minutes": 180,
        "groups": [
            {"code": "A", "kind": "recall", "count": 10, "marks_each": 1, "total": 10},
            {"code": "B", "kind": "short", "count": 8, "marks_each": 2, "total": 16},
            {"code": "C", "kind": "method", "count": 11, "marks_each": 3, "total": 33},
            {"code": "D", "kind": "long", "count": 4, "marks_each": 4, "total": 16},
        ],
        "practice_mix": (("easy", 2, 1.0), ("medium", 1, 3.0), ("hard", 1, 4.0)),
        "item_hint": "1-mark substitution/recall, 3-mark full method, 4-mark proof or two-triangle problem.",
    },
    "COMP": {
        "external_marks": 50,
        "minutes": 120,
        "groups": [
            {"code": "A", "kind": "mcq", "count": 10, "marks_each": 1, "total": 10},
            {"code": "B", "kind": "short", "count": 10, "marks_each": 2, "total": 20},
            {"code": "C", "kind": "long", "count": 5, "marks_each": 4, "total": 20},
        ],
        "units": {
            "network": {
                "marks": 11,
                "mcq": 3,
                "short": 2,
                "long": 1,
                "keys": ("network", "communication", "ip", "lan"),
            },
            "database": {
                "marks": 8,
                "mcq": 2,
                "short": 1,
                "long": 1,
                "keys": ("database", "sql", "dbms", "table"),
            },
            "multimedia": {
                "marks": 8,
                "mcq": 2,
                "short": 1,
                "long": 1,
                "keys": ("multimedia", "audio", "video", "image"),
            },
            "python": {
                "marks": 12,
                "mcq": 2,
                "short": 3,
                "long": 1,
                "keys": ("python", "program", "function", "loop", "panda"),
            },
            "ai": {
                "marks": 11,
                "mcq": 1,
                "short": 3,
                "long": 1,
                "keys": ("artificial", "ai", "iot", "cloud", "contemporary"),
            },
        },
        "practice_mix": (("easy", 2, 1.0), ("medium", 2, 2.0), ("hard", 1, 4.0)),
        "item_hint": (
            "Written paper is 50 marks / 2 hours. MCQ may ask code output. "
            "2-mark: two differences or definition + example. "
            "4-mark: program, query, or scenario with four key elements."
        ),
    },
    "ECON": {
        "external_marks": 75,
        "practice_mix": (("easy", 2, 1.0), ("medium", 2, 2.0), ("hard", 1, 4.0)),
        "item_hint": "SEE-style 1-mark recall, 2-mark explain, 4-mark long answer with four points.",
    },
    "ACCOUNT": {
        "external_marks": 75,
        "practice_mix": (("easy", 2, 1.0), ("medium", 2, 2.0), ("hard", 1, 4.0)),
        "item_hint": "1-mark term, 2-mark short working, 4-mark ledger/statement style working.",
    },
    "GENERIC": {
        "external_marks": 75,
        "practice_mix": (("easy", 2, 1.0), ("medium", 2, 2.0), ("hard", 1, 4.0)),
        "item_hint": "1-mark fact, 2-mark two points, 4-mark four-step answer.",
    },
}


def _norm(text: str) -> str:
    text = _CHAPTER_PREFIX_RE.sub("", text or "")
    text = re.sub(r"\s*[—\-]\s*Overview\s*$", "", text, flags=re.I)
    text = re.sub(r"[^a-z0-9\u0900-\u097F]+", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def topic_weight(subject_code: str | None, chapter_title: str) -> dict[str, Any] | None:
    """Marks this chapter typically carries on the SEE paper, when the grid names it."""
    code = paper_code(subject_code)
    paper = SEE_PAPERS[code]
    title = _norm(chapter_title)
    if not title:
        return None
    if code == "COMP":
        for name, spec in paper.get("units", {}).items():
            if any(k in title for k in spec["keys"]):
                return {
                    "label": name,
                    "marks": spec["marks"],
                    "paper_total": paper["external_marks"],
                    "shape": f"{spec['mcq']} MCQ + {spec['short']} short + {spec['long']} long",
                }
    if code == "MATH":
        for name, spec in paper.get("areas", {}).items():
            if any(k in title for k in spec["keys"]):
                return {
                    "label": name.replace("_", " "),
                    "marks": spec["marks"],
                    "paper_total": paper["external_marks"],
                    "shape": f"{spec['questions']} question(s) on the paper, about {spec['marks']} marks for the whole area",
                }
    return {
        "label": chapter_title,
        "marks": None,
        "paper_total": paper.get("external_marks"),
        "shape": paper.get("item_hint", ""),
    }


def practice_config_for(
    subject_code: str | None,
    chapter_title: str = "",
    *,
    base: AssessmentConfig | None = None,
) -> AssessmentConfig:
    paper = SEE_PAPERS[paper_code(subject_code)]
    mix = paper["practice_mix"]
    cfg = base.model_copy() if base else AssessmentConfig()
    if base is not None and not base.use_see_grid:
        return cfg
    easy, medium, hard = mix
    cfg.easy, cfg.marks_easy = easy[1], easy[2]
    cfg.medium, cfg.marks_medium = medium[1], medium[2]
    cfg.hard, cfg.marks_hard = hard[1], hard[2]
    cfg.use_see_grid = True
    _ = chapter_title
    return cfg


def grid_summary(subject_code: str | None, chapter_title: str = "") -> str:
    code = paper_code(subject_code)
    paper = SEE_PAPERS[code]
    lines = [
        f"SEE {code} written paper: {paper.get('external_marks', 75)} marks"
        + (f", {paper.get('minutes')} minutes" if paper.get("minutes") else "")
        + "."
    ]
    for g in paper.get("groups") or []:
        each = f" × {g['marks_each']}" if g.get("marks_each") else ""
        lines.append(f"  Group {g['code']}: {g['count']} {g['kind']}{each} = {g['total']}")
    weight = topic_weight(subject_code, chapter_title)
    if weight and weight.get("marks"):
        lines.append(
            f"This topic/area ({weight['label']}) carries about {weight['marks']} of "
            f"{weight['paper_total']} on the real paper ({weight['shape']})."
        )
    elif paper.get("item_hint"):
        lines.append(paper["item_hint"])
    return "\n".join(lines)


def _clean_stem(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip(" •\n\t")
    text = re.sub(r"^(?:\d+\.\s*|[a-d]\)\s*)", "", text, flags=re.I)
    return text.strip()


def _marks_value(raw: str) -> float:
    parts = [int(p) for p in re.findall(r"\d+", raw)]
    return float(sum(parts) or 1)


_TITLE_PREFIX_RE = re.compile(
    r"^(?:[A-Z\u0900-\u097F][\w\u0900-\u097F'’]*(?:\s+[A-Z\u0900-\u097F][\w\u0900-\u097F'’]*){0,8}\s+)"
    r"(?=(?:The |Which |Give |What |Write |Describe |Differentiate |Why |How |Name |State |Define |A |An |If ))"
)


def _drop_facts_before_first_mark(cut: str) -> str:
    """Keep Facts out of the first stem; the MCQ line is the last sentence before [1]."""
    match = _MARK_RE.search(cut)
    if not match or not re.search(r"(?i)\bFacts\.", cut[: match.start()]):
        return cut
    prefix = cut[: match.start()].strip()
    sentences = re.split(r"(?<=[.।])\s+", prefix)
    if len(sentences) >= 2:
        prefix = sentences[-1]
    return prefix + cut[match.start() :]


def _strip_lead_in(stem: str) -> str:
    stem = re.sub(r"(?is)^(?:\d+\.\d+\s+)?[^\n]{0,80}?\bFacts\.\s*", "", stem)
    stem = re.sub(r"^(?:\d+\.\d+\s+)+", "", stem)
    stem = _TITLE_PREFIX_RE.sub("", stem)
    return _clean_stem(stem)


def _parse_section_questions(body: str) -> list[dict[str, Any]]:
    cut = re.split(r"(?i)\bANSWERS\b", body, maxsplit=1)[0]
    cut = _drop_facts_before_first_mark(cut)
    items: list[dict[str, Any]] = []
    last = 0
    for match in _MARK_RE.finditer(cut):
        stem = _strip_lead_in(cut[last : match.start()])
        last = match.end()
        if len(stem) < 18 or len(stem) > 420:
            continue
        if stem.lower().startswith(("how to use", "topics covered", "facts.", "check")):
            continue
        marks = _marks_value(match.group(1))
        if marks <= 1:
            difficulty = "easy"
        elif marks <= 3:
            difficulty = "medium"
        else:
            difficulty = "hard"
        items.append({"stem": stem, "marks": marks, "difficulty": difficulty})
    return items


def _strip_pdf_noise(text: str) -> str:
    text = (text or "").replace("\u2010", "-").replace("\u00ad", "")
    text = re.sub(r"(?m)^QUESTION BANK · GRADE 10.*$", "", text)
    text = re.sub(r"(?m)^NEBians.*$", "", text)
    return text


@lru_cache(maxsize=1)
def load_pdf_pages() -> list[tuple[int, str]]:
    path = question_bank_pdf()
    if not path.exists():
        logger.info("SEE question-bank PDF missing at %s", path)
        return []
    try:
        import pymupdf
    except ImportError:
        return []
    doc = pymupdf.open(path)
    try:
        return [(i + 1, _strip_pdf_noise(doc[i].get_text("text") or "")) for i in range(len(doc))]
    finally:
        doc.close()


@lru_cache(maxsize=1)
def load_bank_index() -> dict[str, list[dict[str, Any]]]:
    """unit_key -> list of {heading, stems...} grouped by normalized heading."""
    pages = load_pdf_pages()
    if not pages:
        return {}

    headings: list[tuple[int, int, int, str, int]] = []
    page_map: dict[int, str] = {}
    for page, text in pages:
        page_map[page] = text
        for match in _HEADING_RE.finditer(text):
            title = re.sub(r"\s+", " ", match.group(3)).strip()
            if title.lower() in _SKIP_HEADINGS:
                continue
            if re.match(r"^[\d.]+$", title):
                continue
            if len(title) < 4 or len(title) > 90:
                continue
            headings.append((page, int(match.group(1)), int(match.group(2)), title, match.start()))

    by_heading: dict[str, list[dict[str, Any]]] = {}
    for i, (page, _u, _s, title, _pos) in enumerate(headings):
        end_page = headings[i + 1][0] if i + 1 < len(headings) else min(page + 2, len(pages))
        blob = []
        for p in range(page, end_page + 1):
            blob.append(page_map.get(p, ""))
        body = "\n".join(blob)
        # Slice from this heading to the next heading text if present
        start = body.find(title)
        if start >= 0:
            body = body[start:]
        next_title = headings[i + 1][3] if i + 1 < len(headings) else None
        if next_title:
            nxt = body.find(next_title, len(title) + 2)
            if nxt > 0:
                body = body[:nxt]
        questions = _parse_section_questions(body)
        if not questions:
            continue
        key = _norm(title)
        by_heading.setdefault(key, []).append({"heading": title, "questions": questions})
    return by_heading


def match_templates(chapter_title: str, topic_title: str | None = None, *, limit: int = 12) -> list[dict[str, Any]]:
    index = load_bank_index()
    if not index:
        return []
    needles = [_norm(t) for t in (chapter_title, topic_title) if t]
    needles = [n for n in needles if len(n) >= 3]
    if not needles:
        return []

    scored: list[tuple[int, list[dict[str, Any]]]] = []
    for key, blocks in index.items():
        score = 0
        for n in needles:
            if n == key or n in key or key in n:
                score = max(score, 100 if n == key else 80)
            else:
                nset, kset = set(n.split()), set(key.split())
                overlap = len(nset & kset)
                if overlap and overlap >= min(2, len(nset)):
                    score = max(score, 40 + overlap * 10)
        if score:
            qs: list[dict[str, Any]] = []
            for block in blocks:
                qs.extend(block["questions"])
            scored.append((score, qs))
    scored.sort(key=lambda x: -x[0])
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _score, qs in scored:
        for q in qs:
            stem = q["stem"]
            if stem.lower() in seen:
                continue
            seen.add(stem.lower())
            out.append(q)
            if len(out) >= limit:
                return out
    return out


def vary_template(stem: str, salt: int = 0) -> str:
    """Change numbers so a fallback item is not a verbatim reprint."""

    def bump(match: re.Match[str]) -> str:
        raw = match.group(0)
        if "." in raw:
            return raw
        n = int(raw)
        if n in {0, 1, 2, 3, 4, 5, 10, 100} and salt % 2 == 0:
            return raw
        return str(n + 1 + (salt % 3))

    varied = re.sub(r"\d+", bump, stem, count=4)
    if varied == stem:
        return f"{stem} (use a fresh example, not the wording of a printed set)."
    return varied


def templates_for_prompt(templates: list[dict[str, Any]], *, limit: int = 8) -> str:
    lines = []
    for item in templates[:limit]:
        lines.append(f"- [{int(item['marks'])}] {item['stem']}")
    return "\n".join(lines)


def similar_enough(a: str, b: str, threshold: float = 0.62) -> bool:
    tok = lambda s: {t for t in re.findall(r"[a-z0-9\u0900-\u097F]+", s.lower()) if len(t) > 2}
    ta, tb = tok(a), tok(b)
    if not ta or not tb:
        return False
    return len(ta & tb) / max(len(ta | tb), 1) >= threshold


def is_repeat(prompt: str, banned: list[str], threshold: float = 0.62) -> bool:
    return any(similar_enough(prompt, prev, threshold=threshold) for prev in banned if prev)
