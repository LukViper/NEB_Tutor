"""Revision notes per chapter/topic from the Grade 10 question-bank PDF.

Notes are exam-coaching packs: marks shape, question types, how to solve,
stepwise answer workflows (SCI / MATH / OPTMATH), and common mark losses.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.models import Chapter, Topic
from app.services.see_question_bank import (
    SEE_PAPERS,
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

_FACTS_RE = re.compile(
    r"(?is)\bFacts\.\s*(.+?)(?:\n(?:The |Which |Give |Write |What |Describe |Differentiate |A [A-Z])|\[\d+\]|ANSWERS|उत्तर)"
)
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

# --- Exam coaching playbooks -------------------------------------------------

_QUESTION_TYPES: dict[str, list[dict[str, Any]]] = {
    "SCI": [
        {
            "marks": 1,
            "label": "MCQ / very short (1 mark)",
            "could_ask": "One fact, unit, definition keyword, or choose the correct option.",
            "how_to_solve": [
                "Read the stem once and underline the asked quantity (unit, name, ratio, order).",
                "Eliminate options that break a textbook fact or SI unit.",
                "Write only the required answer — one word, symbol, or letter.",
            ],
            "lose_marks": ["Changing the unit without converting", "Picking two options", "Leaving MCQ blank"],
        },
        {
            "marks": 2,
            "label": "Short answer (2 marks)",
            "could_ask": "Differentiate in two points, give reason, define + one example, state two uses.",
            "how_to_solve": [
                "Aim for two separate credit points (marker looks for two ticks).",
                "Use the pattern: statement → reason / definition → example.",
                "If asked to differentiate, write two clear contrast pairs.",
            ],
            "lose_marks": ["One long paragraph with only one idea", "Example without definition", "Mixing two points into one vague sentence"],
        },
        {
            "marks": 4,
            "label": "Long answer (4 marks)",
            "could_ask": "Describe a process, path, comparison, derivation, or labeled explanation.",
            "how_to_solve": [
                "Open with the formula / law / definition that unlocks the answer.",
                "Write four countable steps or four labeled parts (diagram + three points also works).",
                "End with the final statement, unit, or conclusion the question asks for.",
            ],
            "lose_marks": [
                "Skipping the formula or diagram when the question implies it",
                "Correct idea with no steps (marker cannot award 4)",
                "Missing SI unit or final boxed answer",
            ],
        },
    ],
    "MATH": [
        {
            "marks": 1,
            "label": "Recall / substitution (≈1 mark)",
            "could_ask": "Write a formula, find a simple value, or fill one blank in a multi-part item.",
            "how_to_solve": [
                "Write the exact formula from the chapter first.",
                "Substitute numbers carefully; keep brackets.",
                "State the answer with unit if the quantity has one.",
            ],
            "lose_marks": ["Formula missing even if arithmetic is right", "Wrong unit", "Arithmetic slip in substitution"],
        },
        {
            "marks": 3,
            "label": "Method / working (≈3 marks)",
            "could_ask": "Full working for arithmetic, algebra, mensuration, or a short geometry step.",
            "how_to_solve": [
                "Step 1: formula / given data.",
                "Step 2: substitution with units.",
                "Step 3: simplify and state the final answer clearly.",
            ],
            "lose_marks": [
                "Jumping to the final number with no working",
                "Mixing rate periods (half-yearly / yearly) in compound interest",
                "Leaving answer without unit (Rs, cm², …)",
            ],
        },
        {
            "marks": 4,
            "label": "Higher-ability / multi-step (≈4 marks)",
            "could_ask": "Linked parts, proof + numerical, construction, or a longer word problem.",
            "how_to_solve": [
                "List what is given and what is asked.",
                "Choose the formula / theorem; show each transformation on its own line.",
                "Check reasonableness (sign, size, unit) before finishing.",
            ],
            "lose_marks": [
                "Dropping a proof reason or construction step",
                "Using an unlabelled figure",
                "Stopping after finding an intermediate value",
            ],
        },
    ],
    "OPTMATH": [
        {
            "marks": 1,
            "label": "Recall (1 mark)",
            "could_ask": "Definition, formula, or a one-line evaluation.",
            "how_to_solve": ["Write the definition/formula exactly", "Substitute once", "Box the value"],
            "lose_marks": ["Incomplete definition", "Sign error"],
        },
        {
            "marks": 2,
            "label": "Short method (2 marks)",
            "could_ask": "Short derivation step, evaluate, or two-line working.",
            "how_to_solve": ["State the rule", "Apply it in one clean working block"],
            "lose_marks": ["Missing intermediate line the marker needs"],
        },
        {
            "marks": 3,
            "label": "Full method (3 marks)",
            "could_ask": "Standard OPTMATH method question (vector, matrix, trig graph, etc.).",
            "how_to_solve": [
                "Write the governing formula / identity.",
                "Show ordered algebra (do not skip rows).",
                "Conclude with the required form (exact value preferred).",
            ],
            "lose_marks": ["Calculator-only answer when exact form is expected", "Wrong quadrant / sign in trig"],
        },
        {
            "marks": 4,
            "label": "Long / proof (4 marks)",
            "could_ask": "Proof, two-triangle problem, or linked long item.",
            "how_to_solve": [
                "State what to prove / find.",
                "Use named theorems with reasons.",
                "Finish with ∴ and the proved statement.",
            ],
            "lose_marks": ["Proof without reasons", "Diagram without marks used in the proof"],
        },
    ],
    "SOC": [
        {
            "marks": 1,
            "label": "Very short (1 mark)",
            "could_ask": "One fact, year, name, or definition keyword.",
            "how_to_solve": ["Answer in one precise sentence or term"],
            "lose_marks": ["Extra irrelevant sentences that confuse the point"],
        },
        {
            "marks": 5,
            "label": "Short (5 marks)",
            "could_ask": "Explain with about five clear points.",
            "how_to_solve": ["Number 1–5 points", "One idea per point", "Add a short example where useful"],
            "lose_marks": ["Fewer than four solid points", "Repeating the same idea"],
        },
        {
            "marks": 8,
            "label": "Long (8 marks)",
            "could_ask": "Structured essay: meaning, causes, effects, measures.",
            "how_to_solve": [
                "Use headings: introduction → body points → conclusion.",
                "Keep Nepal-context examples when the unit is about Nepal.",
            ],
            "lose_marks": ["No structure", "Only listing without explanation"],
        },
    ],
    "COMP": [
        {
            "marks": 1,
            "label": "MCQ (1 mark)",
            "could_ask": "Term, output of a short code, or networking fact.",
            "how_to_solve": ["Trace code line by line if it is a program MCQ"],
            "lose_marks": ["Guessing output without tracing"],
        },
        {
            "marks": 2,
            "label": "Short (2 marks)",
            "could_ask": "Two differences, definition + example, name two tools.",
            "how_to_solve": ["Two separate points or a clean table of differences"],
            "lose_marks": ["One long vague paragraph"],
        },
        {
            "marks": 4,
            "label": "Long (4 marks)",
            "could_ask": "Program, SQL, scenario with four required elements.",
            "how_to_solve": [
                "List the four things the question asks for.",
                "For code: write working syntax and a short comment of purpose.",
            ],
            "lose_marks": ["Pseudo-code when real syntax was asked", "Missing one of the four parts"],
        },
    ],
}

_SOLUTION_WORKFLOWS: dict[str, dict[str, Any]] = {
    "SCI": {
        "title": "Science answer workflow (write like the marker pays)",
        "steps": [
            "Underline the command word: define / give reason / differentiate / describe / calculate.",
            "For calculation: formula → substitution with units → arithmetic → final answer + SI unit.",
            "For 2-mark reason: cause in one sentence, effect/result in the next.",
            "For 4-mark process: number four steps or label a diagram with four credit points.",
            "Re-read the question and tick that every asked part is answered.",
        ],
        "lose_marks": [
            "Correct science with no structure (hard to award full marks)",
            "Missing diagram/labels when the stem says draw / show / path",
            "Wrong or missing unit (Pa, J, °C, N, …)",
            "One mixed paragraph for a differentiate question",
        ],
    },
    "MATH": {
        "title": "Mathematics solution workflow",
        "steps": [
            "Write Given / To find (short).",
            "Write the formula or theorem on its own line.",
            "Substitute numbers; keep one operation per line.",
            "Simplify; box the final answer with unit (Rs, cm, cm², …).",
            "Quick check: does the size of the answer make sense?",
        ],
        "lose_marks": [
            "Final answer only — method marks gone",
            "Formula never written",
            "Unit missing on money, area, volume, interest",
            "Wrong n or r in compound interest / population / depreciation",
            "Venn regions not labelled when the question needs a diagram",
        ],
    },
    "OPTMATH": {
        "title": "Optional Mathematics solution workflow",
        "steps": [
            "Name the tool (identity, matrix rule, vector formula, continuity test, …).",
            "Apply the tool with every intermediate line shown.",
            "State restrictions (domain, determinant ≠ 0, continuity at a point).",
            "Conclude with the exact required form (exact value > rounded decimal unless asked).",
        ],
        "lose_marks": [
            "Skipping algebra rows the marker expects",
            "Sign / quadrant mistakes in trigonometry",
            "Proof without citing the reason for each step",
            "Using a calculator result when an exact surd/fraction is expected",
        ],
    },
}

_DEFAULT_TYPES = [
    {
        "marks": 1,
        "label": "1-mark recall",
        "could_ask": "A short fact or definition.",
        "how_to_solve": ["Answer in one clear sentence or term"],
        "lose_marks": ["Vague wording"],
    },
    {
        "marks": 2,
        "label": "2-mark short",
        "could_ask": "Two points or definition + example.",
        "how_to_solve": ["Write two numbered points"],
        "lose_marks": ["Only one point"],
    },
    {
        "marks": 4,
        "label": "4-mark long",
        "could_ask": "Structured long answer.",
        "how_to_solve": ["Four credit steps or a short structured paragraph"],
        "lose_marks": ["No structure"],
    },
]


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


def _closest_type(code: str, marks: float) -> dict[str, Any]:
    types = _QUESTION_TYPES.get(code) or _DEFAULT_TYPES
    return min(types, key=lambda t: abs(float(t["marks"]) - float(marks)))


def _enrich_qa(code: str, items: list[dict[str, Any]], chapter_title: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in items:
        marks = float(item.get("marks") or 1)
        tip = _closest_type(code, marks)
        steps = list(tip.get("how_to_solve") or [])
        answer = (item.get("answer") or "").strip()
        if answer and marks >= 2:
            steps = steps + [f"Model answer cue: {answer[:220]}{'…' if len(answer) > 220 else ''}"]
        ask_prompt = (
            f"In {chapter_title}, this is a {int(marks) if marks == int(marks) else marks}-mark SEE-style question:\n"
            f"{item.get('question')}\n"
            "Explain what the question is asking, then show how to write a full-mark answer step by step."
        )
        out.append(
            {
                **item,
                "type_label": tip.get("label"),
                "how_to_solve": steps,
                "lose_marks": list(tip.get("lose_marks") or [])[:4],
                "ask_tutor_prompt": ask_prompt,
            }
        )
    return out


def _question_types_for(code: str) -> list[dict[str, Any]]:
    types = _QUESTION_TYPES.get(code) or _DEFAULT_TYPES
    return [
        {
            "marks": t["marks"],
            "label": t["label"],
            "could_ask": t["could_ask"],
            "how_to_solve": list(t["how_to_solve"]),
            "lose_marks": list(t.get("lose_marks") or []),
        }
        for t in types
    ]


def _workflow_for(code: str) -> dict[str, Any] | None:
    flow = _SOLUTION_WORKFLOWS.get(code)
    if not flow:
        return None
    return {
        "title": flow["title"],
        "steps": list(flow["steps"]),
        "lose_marks": list(flow["lose_marks"]),
    }


def _points_with_prompts(points: list[str], chapter_title: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for p in points:
        out.append(
            {
                "text": p,
                "ask_meaning": f"In the chapter {chapter_title}, what does this point mean in simple Grade 10 language?\n\n{p}",
                "ask_how_to_write": (
                    f"In {chapter_title}, how should I write this idea in an SEE answer to get full marks?\n\n{p}"
                ),
            }
        )
    return out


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
    code = paper_code(subject.code)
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
    paper = SEE_PAPERS.get(code, SEE_PAPERS["GENERIC"])
    exam_bits = [grid_summary(subject.code, chapter.title_en)]
    topic_marks = weight.get("marks") if weight else None
    if topic_marks:
        exam_bits.append(
            f"This topic/area carries about {topic_marks} of {weight['paper_total']} marks on the written paper ({weight['shape']})."
        )

    questions = _enrich_qa(code, merged["qa"][:14], chapter.title_en)
    workflow = _workflow_for(code)
    q_types = _question_types_for(code)

    from_bank = bool(blocks)
    return {
        "subject_id": subject.id,
        "subject_code": code,
        "subject_name": subject.name_en,
        "chapter_id": chapter.id,
        "chapter_number": chapter.number,
        "chapter_title": chapter.title_en,
        "topic_id": topic.id if topic else None,
        "topic_title": topic.title_en if topic else chapter.title_en,
        "source": _SOURCE,
        "from_question_bank": from_bank,
        "exam_shape": "\n".join(exam_bits),
        "topic_marks": topic_marks,
        "paper_total": paper.get("external_marks"),
        "important_topics": topics[:12] or [chapter.title_en],
        "important_points": points[:12],
        "point_cards": _points_with_prompts(points[:12], chapter.title_en),
        "formulas": formulas[:12],
        "question_types": q_types,
        "solution_workflow": workflow,
        "questions": questions,
        "tutor_hints": {
            "ask_topic": f"Teach me the important SEE points for {chapter.title_en} and how marks are awarded.",
            "ask_workflow": (
                f"Show me the step-by-step way to write full-mark answers for {chapter.title_en} "
                f"in {subject.name_en}, and where students usually lose marks."
            ),
        },
        "empty_reason": None
        if (points or formulas or questions or workflow)
        else (
            "This subject is not covered in the Grade 10 question-bank PDF. "
            "Use Tutor and Practice with the CDC textbook for now."
            if code in {"ECON", "ACCOUNT"}
            else "No matching revision pack yet for this topic."
        ),
    }
