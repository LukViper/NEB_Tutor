"""Revision notes per chapter/topic from the Grade 10 question-bank PDF."""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.models import Chapter, Topic
from app.services.see_question_bank import (
    _HEADING_RE,
    _SKIP_HEADINGS,
    _clean_stem,
    _norm,
    _parse_section_questions,
    grid_summary,
    load_pdf_pages,
    paper_code,
    topic_weight,
)

logger = logging.getLogger(__name__)

_SOURCE = "Grade 10 Question Bank (NEBians, edition 1.0 · 2082) — study aid, not an official CDC/NEB paper."

_FACTS_RE = re.compile(r"(?is)\bFacts\.\s*(.+?)(?:\n(?:The |Which |Give |Write |What |Describe |Differentiate |A [A-Z])|\[\d+\]|ANSWERS|उत्तर)")
_TOPICS_RE = re.compile(r"(?is)TOPICS COVERED\s*(.+?)(?:\n[A-Z][^\n]{12,}|\nThe |\nHow )")
_ANSWER_SPLIT_RE = re.compile(r"(?im)^(?:ANSWERS|उत्तर)\b[^\n]*\n")
_NUMBERED_RE = re.compile(r"(?m)^(?:\d+|[०-९]+)[\.)]\s+")
_NEXT_HEADING_RE = re.compile(r"(?m)^\d+\.\d+\s+\S")
_FORMULA_RE = re.compile(
    r"[=∝≈]|:\s*\d|\d\s*:\s*\d|m s|kg |N m|Pa\b|J |W |Hz|Ω|cm²|m³|sin |cos |tan |"
    r"kg⁻|°C|HCF|LCM|P\s*=|F\s*=|V\s*=|I\s*=|E\s*=|A\s*=|S\s*=|C\s*=|H\s*=|"
    r"bill|VAT|compound|surface|volume|probability|mean|median|latent heat|specific heat",
    re.I,
)
_UNITISH_TITLE = re.compile(r"s⁻|cm²|kg m|→|grade point", re.I)
_BULLET_RE = re.compile(r"(?m)^\s*[•\-–]\s+")


def _ok_heading(title: str) -> bool:
    t = title.strip()
    low = t.lower()
    if low in _SKIP_HEADINGS:
        return False
    if _UNITISH_TITLE.search(t):
        return False
    if re.match(r"^[\d.→+\-×÷=≤≥\s]+$", t):
        return False
    letters = len(re.findall(r"[A-Za-z\u0900-\u097F]", t))
    if letters < 4 or len(t) > 90:
        return False
    if low.startswith(("for c+", "three answers", "two answers", "and the update")):
        return False
    return True


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.।])\s+", re.sub(r"\s+", " ", text).strip())
    out: list[str] = []
    for p in parts:
        p = p.strip(" •")
        if 24 <= len(p) <= 280:
            out.append(p)
    return out


def _parse_answers(body: str) -> list[str]:
    match = _ANSWER_SPLIT_RE.search(body)
    if not match:
        return []
    rest = body[match.end() :]
    cut = _NEXT_HEADING_RE.search(rest)
    if cut:
        rest = rest[: cut.start()]
    chunks = _NUMBERED_RE.split(rest)
    answers: list[str] = []
    for chunk in chunks[1:]:
        text = _clean_stem(chunk)
        text = re.sub(r"\s+", " ", text).strip()
        if 8 <= len(text) <= 900:
            answers.append(text)
    return answers


def _facts_block(body: str) -> str:
    match = _FACTS_RE.search(body)
    if match:
        return re.sub(r"\s+", " ", match.group(1)).strip()
    return ""


def _topics_covered(body: str) -> list[str]:
    match = _TOPICS_RE.search(body)
    if not match:
        return []
    blob = match.group(1)
    items: list[str] = []
    for line in blob.splitlines():
        line = _BULLET_RE.sub("", line).strip(" •")
        line = re.sub(r"\s+", " ", line)
        if 8 <= len(line) <= 90 and not line.lower().startswith("how to use"):
            items.append(line)
    return items[:10]


def _formulas_from(text: str) -> list[str]:
    if not text:
        return []
    bits = re.split(r"[;•]|(?<=\.)\s+", text)
    out: list[str] = []
    seen: set[str] = set()
    for bit in bits:
        bit = re.sub(r"\s+", " ", bit).strip(" .")
        if 8 <= len(bit) <= 180 and _FORMULA_RE.search(bit):
            key = bit.lower()
            if key not in seen:
                seen.add(key)
                out.append(bit)
    return out


def _heading_blocks() -> list[dict[str, Any]]:
    pages = load_pdf_pages()
    if not pages:
        return []
    page_map = dict(pages)
    headings: list[tuple[int, int, int, str]] = []
    for page, text in pages:
        for match in _HEADING_RE.finditer(text):
            title = re.sub(r"\s+", " ", match.group(3)).strip()
            if not _ok_heading(title):
                continue
            headings.append((page, int(match.group(1)), int(match.group(2)), title))

    blocks: list[dict[str, Any]] = []
    for i, (page, unit, _sec, title) in enumerate(headings):
        end_page = headings[i + 1][0] if i + 1 < len(headings) else min(page + 3, pages[-1][0])
        blob = "\n".join(page_map.get(p, "") for p in range(page, end_page + 1))
        start = blob.find(title)
        if start >= 0:
            blob = blob[start:]
        next_title = headings[i + 1][3] if i + 1 < len(headings) else None
        if next_title:
            nxt = blob.find(next_title, len(title) + 2)
            if nxt > 0:
                blob = blob[:nxt]
        questions = _parse_section_questions(blob)
        answers = _parse_answers(blob)
        qa: list[dict[str, Any]] = []
        for idx, q in enumerate(questions):
            ans = answers[idx] if idx < len(answers) else ""
            qa.append(
                {
                    "question": q["stem"],
                    "answer": ans,
                    "marks": q["marks"],
                    "kind": "mcq" if q["marks"] <= 1 else "written",
                }
            )
        blocks.append(
            {
                "heading": title,
                "key": _norm(title),
                "unit": unit,
                "facts": _facts_block(blob),
                "topics": _topics_covered(blob),
                "qa": qa,
            }
        )
    return blocks


@lru_cache(maxsize=1)
def load_revision_index() -> dict[str, list[dict[str, Any]]]:
    index: dict[str, list[dict[str, Any]]] = {}
    for block in _heading_blocks():
        if not (block["facts"] or block["qa"] or block["topics"]):
            continue
        index.setdefault(block["key"], []).append(block)
    return index


def _score_key(key: str, needles: list[str]) -> int:
    score = 0
    kset = set(key.split())
    for n in needles:
        if not n or len(n) < 3:
            continue
        if n == key:
            score = max(score, 100)
        elif n in key or key in n:
            score = max(score, 80)
        else:
            overlap = len(set(n.split()) & kset)
            if overlap and overlap >= min(2, len(n.split())):
                score = max(score, 40 + overlap * 10)
    return score


def match_revision_blocks(
    chapter_title: str,
    topic_title: str | None = None,
    *,
    extra_titles: list[str] | None = None,
) -> list[dict[str, Any]]:
    index = load_revision_index()
    needles = [_norm(t) for t in (chapter_title, topic_title, *(extra_titles or [])) if t]
    needles = [n for n in needles if len(n) >= 3]
    if not needles or not index:
        return []
    ranked: list[tuple[int, dict[str, Any]]] = []
    for key, blocks in index.items():
        score = _score_key(key, needles)
        if score:
            for block in blocks:
                ranked.append((score, block))
    ranked.sort(key=lambda x: -x[0])
    return [b for _s, b in ranked[:6]]


def _merge_blocks(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    points: list[str] = []
    formulas: list[str] = []
    topics: list[str] = []
    qa: list[dict[str, Any]] = []
    seen_q: set[str] = set()
    seen_p: set[str] = set()
    for block in blocks:
        for t in block.get("topics") or []:
            if t.lower() not in seen_p:
                seen_p.add(t.lower())
                topics.append(t)
        facts = block.get("facts") or ""
        for sent in _sentences(facts):
            if sent.lower() not in seen_p:
                seen_p.add(sent.lower())
                points.append(sent)
        formulas.extend(_formulas_from(facts))
        for item in block.get("qa") or []:
            key = item["question"].lower()
            if key in seen_q:
                continue
            seen_q.add(key)
            qa.append(item)
            if item.get("answer") and item.get("marks", 0) >= 2:
                first = _sentences(item["answer"])
                if first and first[0].lower() not in seen_p and len(points) < 14:
                    seen_p.add(first[0].lower())
                    points.append(first[0])
    # Prefer written answers later in the list after MCQ
    qa.sort(key=lambda x: (0 if x["marks"] <= 1 else 1, -x["marks"]))
    uniq_f: list[str] = []
    seen_f: set[str] = set()
    for f in formulas:
        k = f.lower()
        if k not in seen_f:
            seen_f.add(k)
            uniq_f.append(f)
    return {
        "topics": topics[:12],
        "points": points[:12],
        "formulas": uniq_f[:12],
        "qa": qa[:16],
    }


def _textbook_extras(db: Session, chapter: Chapter, topic: Topic | None) -> tuple[list[str], list[str]]:
    points: list[str] = []
    formulas: list[str] = []
    for blob in (
        (topic.learning_objectives if topic else None),
        (topic.definitions if topic else None),
        chapter.learning_objectives,
    ):
        if blob:
            points.extend(_sentences(blob)[:4])
    for blob in ((topic.formulas if topic else None),):
        if blob:
            formulas.extend(_formulas_from(blob) or [re.sub(r"\s+", " ", blob).strip()[:180]])
    if len(points) >= 4:
        return points, formulas
    try:
        from app.services.rag import retrieve_passages

        passages = retrieve_passages(
            chapter.title_en,
            subject_id=chapter.subject_id,
            chapter_id=chapter.id,
            topic_id=topic.id if topic else None,
            verified_only=True,
            top_k=4,
            db=db,
            chapter_title_en=chapter.title_en,
            chapter_title_ne=chapter.title_ne,
            lock_subject=True,
        )
        title_tokens = set(_norm(chapter.title_en).split())
        for p in passages:
            for sent in _sentences(p.get("content") or ""):
                tokens = set(_norm(sent).split())
                if title_tokens & tokens:
                    points.append(sent)
                if len(points) >= 8:
                    break
    except Exception:  # noqa: BLE001
        logger.debug("Textbook extras for notes failed", exc_info=True)
    return points, formulas


def build_revision_notes(
    db: Session,
    *,
    chapter_id: int | None = None,
    topic_id: int | None = None,
) -> dict[str, Any]:
    topic: Topic | None = None
    chapter: Chapter | None = None
    if topic_id is not None:
        topic = (
            db.query(Topic)
            .options(joinedload(Topic.chapter).joinedload(Chapter.subject))
            .filter(Topic.id == topic_id)
            .first()
        )
        if not topic:
            raise ValueError("Topic not found")
        chapter = topic.chapter
    elif chapter_id is not None:
        chapter = (
            db.query(Chapter)
            .options(joinedload(Chapter.subject), joinedload(Chapter.topics))
            .filter(Chapter.id == chapter_id)
            .first()
        )
        if not chapter:
            raise ValueError("Chapter not found")
        topic = chapter.topics[0] if chapter.topics else None
    else:
        raise ValueError("chapter_id or topic_id is required")

    subject = chapter.subject
    extra = [chapter.title_ne or "", topic.title_en if topic else "", topic.title_ne if topic else ""]
    extra = [t for t in extra if t]
    blocks = match_revision_blocks(chapter.title_en, topic.title_en if topic else None, extra_titles=extra)
    merged = _merge_blocks(blocks)
    extra_points, extra_formulas = _textbook_extras(db, chapter, topic)
    points = merged["points"]
    formulas = merged["formulas"]
    topics = merged["topics"]
    for p in extra_points:
        if p.lower() not in {x.lower() for x in points}:
            points.append(p)
        if len(points) >= 12:
            break
    for f in extra_formulas:
        if f.lower() not in {x.lower() for x in formulas}:
            formulas.append(f)

    if not topics and (chapter.title_en or "").strip():
        topics = [chapter.title_en]
        if topic and topic.title_en and _norm(topic.title_en) != _norm(chapter.title_en):
            topics.append(topic.title_en)

    weight = topic_weight(subject.code, chapter.title_en)
    exam_bits = [grid_summary(subject.code, chapter.title_en)]
    if weight and weight.get("marks"):
        exam_bits.append(
            f"On the SEE paper this area is about {weight['marks']} of {weight['paper_total']} marks ({weight['shape']})."
        )

    from_bank = bool(blocks)
    return {
        "subject_code": paper_code(subject.code),
        "subject_name": subject.name_en,
        "chapter_id": chapter.id,
        "chapter_number": chapter.number,
        "chapter_title": chapter.title_en,
        "topic_id": topic.id if topic else None,
        "topic_title": topic.title_en if topic else chapter.title_en,
        "source": _SOURCE,
        "from_question_bank": from_bank,
        "exam_shape": "\n".join(exam_bits),
        "important_topics": topics[:12] or [chapter.title_en],
        "important_points": points[:12],
        "formulas": formulas[:12],
        "questions": merged["qa"][:14],
        "empty_reason": None
        if (points or formulas or merged["qa"])
        else (
            "This subject is not covered in the Grade 10 question-bank PDF. "
            "Use Tutor and Practice with the CDC textbook for now."
            if paper_code(subject.code) in {"ECON", "ACCOUNT"}
            else "No matching revision pack yet for this topic."
        ),
    }
