"""Exam answer evaluation and practice assessment generation."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import (
    Assessment,
    EvaluationResult,
    MistakeRecord,
    Question,
    StudentAnswer,
    Topic,
    TopicProgress,
    TopicStatus,
)
from app.schemas.common import AssessmentConfig, EvaluationOut, SourceReference
from app.services.inference import get_inference
from app.services.rag import build_context_block, is_grounding_sufficient, retrieve_passages, to_source_refs

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "This is an AI-estimated score for practice only. It is not an official NEB mark."
)


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-Z\u0900-\u097F]+", text.lower()) if len(t) > 2}


def _keyword_score(student: str, expected_points: list[str], max_marks: float) -> tuple[float, list[str], list[str]]:
    student_tokens = _tokenize(student)
    correct: list[str] = []
    missing: list[str] = []
    for point in expected_points:
        point_tokens = _tokenize(point)
        if not point_tokens:
            continue
        overlap = len(point_tokens & student_tokens) / max(len(point_tokens), 1)
        if overlap >= 0.35 or any(t in student.lower() for t in point.lower().split() if len(t) > 4):
            correct.append(point)
        else:
            missing.append(point)
    if not expected_points:
        return 0.0, correct, missing
    ratio = len(correct) / len(expected_points)
    return round(ratio * max_marks, 1), correct, missing


def extract_expected_points(topic: Topic | None, passages: list[dict]) -> list[str]:
    points: list[str] = []
    if topic and topic.definitions:
        # Split definition into clause-like points
        for part in re.split(r"[.;]\s+", topic.definitions):
            part = part.strip()
            if len(part) > 20:
                points.append(part)
    if topic and topic.formulas:
        points.append(f"Include formula/relation: {topic.formulas}")
    for p in passages[:3]:
        content = (p.get("content") or "").strip()
        if content and content not in points:
            # Take first sentence
            sentence = re.split(r"[.!?]", content)[0].strip()
            if len(sentence) > 20:
                points.append(sentence)
    # Deduplicate preserving order
    seen: set[str] = set()
    out: list[str] = []
    for pt in points:
        key = pt.lower()
        if key not in seen:
            seen.add(key)
            out.append(pt)
    return out[:6]


async def evaluate_answer(
    db: Session,
    *,
    student_id: int,
    question: Question,
    answer_text: str,
    topic_id: int | None = None,
) -> EvaluationOut:
    topic = db.get(Topic, topic_id) if topic_id else None
    if not topic and question.assessment and question.assessment.topic_id:
        topic = db.get(Topic, question.assessment.topic_id)

    query = f"{question.prompt}\n{answer_text}"
    assessment = question.assessment
    passages = retrieve_passages(
        query,
        subject_id=assessment.subject_id if assessment else None,
        chapter_id=assessment.chapter_id if assessment else None,
        topic_id=topic.id if topic else None,
        verified_only=True,
        lock_subject=True,
    )
    if topic and topic.definitions:
        passages = [
            {
                "document_id": None,
                "book_title": "Approved topic material",
                "page_number": None,
                "content": " ".join(
                    filter(None, [topic.definitions, topic.formulas, topic.examples])
                ),
                "score": 1.0,
                "verification_status": "verified",
                "is_sample": "SAMPLE" in (topic.title_en or ""),
            }
        ] + passages

    grounded = is_grounding_sufficient(passages, question.prompt)
    sources = to_source_refs(passages) if grounded else []

    expected = []
    if question.expected_points_json:
        try:
            expected = json.loads(question.expected_points_json)
        except json.JSONDecodeError:
            expected = []
    if not expected:
        expected = extract_expected_points(topic, passages)

    score, correct, missing = _keyword_score(answer_text, expected, question.max_marks)
    incorrect: list[str] = []
    improvements: list[str] = []

    # Heuristic: very short / incomplete answers
    if len(answer_text.split()) < 8:
        improvements.append("Answer is brief; include all required textbook points for fuller marks.")
        score = min(score, round(question.max_marks * (0.5 if question.max_marks <= 1 else 0.4), 1))

    model_answer = None
    rationale = None

    if grounded:
        context = build_context_block(passages[:4])
        prompt = f"""You evaluate SEE Grade 10 practice answers. Marks are ESTIMATED only — never claim official NEB marks.

QUESTION ({question.max_marks} marks): {question.prompt}
STUDENT ANSWER: {answer_text}
EXPECTED POINTS: {json.dumps(expected, ensure_ascii=False)}
HEURISTIC_SCORE: {score}

CONTEXT (approved materials only):
{context}

Respond in JSON with keys:
estimated_score (number <= {question.max_marks}),
correct_points (array of strings),
missing_points (array),
incorrect_statements (array),
improvements (array),
model_answer (string grounded in CONTEXT),
model_answer_rationale (string).
If CONTEXT cannot support evaluation, set estimated_score to null and missing_points to explain.
"""
        try:
            text, _live = await get_inference().generate(
                prompt,
                system="Return valid JSON only. Use only CONTEXT facts.",
                temperature=0.2,
                max_tokens=800,
            )
            # Extract JSON object
            match = re.search(r"\{.*\}", text, re.DOTALL)
            if match:
                data = json.loads(match.group(0))
                if data.get("estimated_score") is not None:
                    score = float(data["estimated_score"])
                    score = max(0.0, min(score, question.max_marks))
                correct = data.get("correct_points") or correct
                missing = data.get("missing_points") or missing
                incorrect = data.get("incorrect_statements") or []
                improvements = data.get("improvements") or improvements
                model_answer = data.get("model_answer")
                rationale = data.get("model_answer_rationale")
        except Exception as exc:  # noqa: BLE001
            logger.info("LLM evaluation unavailable, using heuristic: %s", exc)

    if not model_answer and expected:
        model_answer = " ".join(expected[:4])
        rationale = "Assembled from approved topic points and retrieved textbook passages."

    if missing:
        improvements.append("Include the missing points listed below for fuller marks.")

    answer = StudentAnswer(
        question_id=question.id,
        student_id=student_id,
        answer_text=answer_text,
    )
    db.add(answer)
    db.flush()

    result = EvaluationResult(
        answer_id=answer.id,
        estimated_score=score,
        max_marks=question.max_marks,
        is_estimated=True,
        correct_points=json.dumps(correct, ensure_ascii=False),
        missing_points=json.dumps(missing, ensure_ascii=False),
        incorrect_statements=json.dumps(incorrect, ensure_ascii=False),
        improvements=json.dumps(improvements, ensure_ascii=False),
        model_answer=model_answer,
        model_answer_rationale=rationale,
        source_refs_json=json.dumps([s.model_dump() for s in sources], ensure_ascii=False),
    )
    db.add(result)

    # Mistake tracking
    for miss in missing[:3]:
        existing = (
            db.query(MistakeRecord)
            .filter(
                MistakeRecord.student_id == student_id,
                MistakeRecord.topic_id == (topic.id if topic else None),
                MistakeRecord.misconception == miss,
            )
            .first()
        )
        if existing:
            existing.frequency += 1
            existing.last_seen_at = datetime.utcnow()
        else:
            db.add(
                MistakeRecord(
                    student_id=student_id,
                    topic_id=topic.id if topic else None,
                    misconception=miss,
                    correction=model_answer,
                )
            )

    # Progress update
    if topic:
        progress = (
            db.query(TopicProgress)
            .filter(TopicProgress.student_id == student_id, TopicProgress.topic_id == topic.id)
            .first()
        )
        if not progress:
            progress = TopicProgress(
                student_id=student_id,
                topic_id=topic.id,
                subject_id=topic.chapter.subject_id if topic.chapter else None,
                chapter_id=topic.chapter_id,
                status=TopicStatus.PRACTICING.value,
            )
            db.add(progress)
        ratio = score / question.max_marks if question.max_marks else 0
        prev_score = progress.understanding_score or 0.0
        prev_attempts = progress.attempts or 0
        progress.understanding_score = round(
            (prev_score * prev_attempts + ratio * 100) / (prev_attempts + 1),
            1,
        )
        progress.attempts = prev_attempts + 1
        progress.last_studied_at = datetime.utcnow()
        if ratio >= 0.85:
            progress.status = TopicStatus.COMPLETED.value
            progress.next_recommended_activity = "Attempt harder practice or next topic"
        elif ratio >= 0.6:
            progress.status = TopicStatus.PRACTICING.value
            progress.next_recommended_activity = "Revise missing points and retry"
        else:
            progress.status = TopicStatus.NEEDS_IMPROVEMENT.value
            progress.weaknesses = "; ".join(missing[:3])
            progress.next_recommended_activity = "Re-learn topic with tutor then retry"

    db.commit()

    return EvaluationOut(
        estimated_score=score,
        max_marks=question.max_marks,
        is_estimated=True,
        disclaimer=DISCLAIMER,
        correct_points=correct,
        missing_points=missing,
        incorrect_statements=incorrect,
        improvements=improvements,
        model_answer=model_answer,
        model_answer_rationale=rationale,
        sources=sources,
    )


def _question_bank_for_topic(topic: Topic) -> dict[str, list[tuple[str, float, list[str]]]]:
    """Fallback practice prompts from topic metadata (SAMPLE-safe)."""
    title = topic.title_en
    defs = topic.definitions or f"Key ideas about {title}"
    points = extract_expected_points(topic, [])
    label = title.split("(")[0].strip()
    easy = [
        (f"Define: {label}.", 1.0, points[:2] or [defs[:120]]),
        (f"List two everyday examples related to {label}.", 1.0, points[:2]),
    ]
    medium = [
        (f"Explain {label} in your own words with one example.", 2.0, points[:3] or [defs]),
        (f"Why is {label} important? Give textbook-based reasons.", 2.0, points[:3]),
        (f"State the essential points examiners expect when asking about {label}.", 2.0, points[:4]),
    ]
    hard = [
        (
            f"Write a full SEE-style answer on {label} (include definition, key points, and example/formula if needed).",
            4.0,
            points or [defs],
        ),
        (
            f"A student wrote a short incomplete answer about {label}. Write an improved full-mark response.",
            4.0,
            points or [defs],
        ),
        (f"Distinguish related ideas and explain common mistakes about {label}.", 4.0, points or [defs]),
    ]
    return {"easy": easy, "medium": medium, "hard": hard}


def _fallback_bank_from_passages(
    chapter_title: str,
    passages: list[dict],
) -> dict[str, list[tuple[str, float, list[str]]]]:
    snippets = []
    for p in passages[:8]:
        content = (p.get("content") or "").strip()
        if len(content) > 40:
            snippets.append(content)
    if not snippets:
        snippets = [f"Key ideas from {chapter_title}"]

    def pts(text: str) -> list[str]:
        parts = [s.strip() for s in re.split(r"[.;]\s+", text) if len(s.strip()) > 20]
        return parts[:4] or [text[:160]]

    easy = [
        (f"From the chapter “{chapter_title}”, define the main idea in: {snippets[0][:110]}…", 1.0, pts(snippets[0])),
        (
            f"List two important facts from “{chapter_title}” based on the textbook.",
            1.0,
            pts(snippets[min(1, len(snippets) - 1)]),
        ),
    ]
    medium = [
        (
            f"Explain a key concept from “{chapter_title}” in your own words with one textbook example.",
            2.0,
            pts(snippets[min(2, len(snippets) - 1)]),
        ),
        (
            f"Why does the textbook emphasize this idea in “{chapter_title}”? Give reasons from the chapter.",
            2.0,
            pts(snippets[min(3, len(snippets) - 1)]),
        ),
        (
            f"Write the essential SEE points for a 2-mark question on “{chapter_title}”.",
            2.0,
            pts(snippets[0]),
        ),
    ]
    hard = [
        (
            f"Write a full SEE-style answer (definition + points + example/formula if any) from “{chapter_title}”.",
            4.0,
            pts(snippets[0]),
        ),
        (
            f"Compare or distinguish two related ideas taught in “{chapter_title}” using textbook language.",
            4.0,
            pts(snippets[min(1, len(snippets) - 1)]),
        ),
        (
            f"A student gave an incomplete answer about “{chapter_title}”. Write an improved full-mark response.",
            4.0,
            pts(snippets[min(2, len(snippets) - 1)]),
        ),
    ]
    return {"easy": easy, "medium": medium, "hard": hard}


async def _llm_chapter_questions(
    *,
    chapter_title: str,
    subject_name: str | None,
    passages: list[dict],
    config: AssessmentConfig,
) -> list[dict] | None:
    """Ask the model for SEE-style questions answerable only from chapter CONTEXT."""
    if not passages:
        return None
    context = build_context_block(passages[:10])
    need = [
        ("easy", config.easy, config.marks_easy),
        ("medium", config.medium, config.marks_medium),
        ("hard", config.hard, config.marks_hard),
    ]
    spec = ", ".join(f"{count} {diff} ({marks} marks each)" for diff, count, marks in need if count > 0)
    prompt = f"""Create SEE Grade 10 practice questions STRICTLY from this textbook chapter.

SUBJECT: {subject_name or 'Grade 10'}
CHAPTER: {chapter_title}
NEEDED: {spec}

CONTEXT:
{context}

Rules:
- Every question must be answerable only from CONTEXT.
- Cover different parts of the chapter (not the same sentence repeated).
- Use clear Grade-10 exam wording.
- Return JSON only:
{{"questions":[{{"difficulty":"easy|medium|hard","prompt":"...","max_marks":number,"expected_points":["..."]}}]}}
"""
    try:
        text, _live = await get_inference().generate(
            prompt,
            system="Return valid JSON only. Questions must stay inside the chapter CONTEXT.",
            temperature=0.4,
            max_tokens=1600,
        )
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return None
        data = json.loads(match.group(0))
        questions = data.get("questions") or []
        cleaned: list[dict] = []
        for q in questions:
            prompt_text = (q.get("prompt") or "").strip()
            if len(prompt_text) < 12:
                continue
            diff = (q.get("difficulty") or "medium").lower()
            if diff not in {"easy", "medium", "hard"}:
                diff = "medium"
            marks = float(q.get("max_marks") or (1 if diff == "easy" else 2 if diff == "medium" else 4))
            points = q.get("expected_points") or []
            if isinstance(points, str):
                points = [points]
            cleaned.append(
                {
                    "difficulty": diff,
                    "prompt": prompt_text,
                    "max_marks": marks,
                    "expected_points": [str(p) for p in points][:6],
                }
            )
        return cleaned or None
    except Exception as exc:  # noqa: BLE001
        logger.info("LLM chapter question generation failed: %s", exc)
        return None


async def create_assessment(
    db: Session,
    *,
    student_id: int,
    topic_id: int | None = None,
    chapter_id: int | None = None,
    subject_id: int | None = None,
    title: str | None = None,
    config: AssessmentConfig | None = None,
) -> Assessment:
    from app.models import Chapter, Subject
    from app.services.rag import chapter_passages_for_practice

    config = config or AssessmentConfig()
    topic = db.get(Topic, topic_id) if topic_id else None
    chapter = None
    if chapter_id:
        chapter = db.get(Chapter, chapter_id)
    elif topic:
        chapter = topic.chapter
        chapter_id = topic.chapter_id

    if not topic and not chapter:
        raise ValueError("Provide topic_id or chapter_id for practice")

    resolved_subject_id = subject_id
    if topic and topic.chapter:
        resolved_subject_id = resolved_subject_id or topic.chapter.subject_id
        chapter_id = chapter_id or topic.chapter_id
    if chapter:
        resolved_subject_id = resolved_subject_id or chapter.subject_id

    subject = db.get(Subject, resolved_subject_id) if resolved_subject_id else None
    chapter_title = (chapter.title_en if chapter else None) or (topic.title_en if topic else "Chapter practice")
    subject_name = subject.name_en if subject else None

    query = f"{subject_name or ''} {chapter_title} key concepts definitions examples formulas"
    passages = chapter_passages_for_practice(
        subject_id=resolved_subject_id,
        chapter_id=chapter_id,
        topic_id=topic.id if topic else None,
        query=query,
        top_k=12,
    )
    if topic and topic.definitions:
        passages = [
            {
                "book_title": "Approved topic material",
                "page_number": None,
                "content": " ".join(filter(None, [topic.definitions, topic.formulas, topic.examples])),
                "score": 1.0,
                "verification_status": "verified",
                "is_sample": "SAMPLE" in (topic.title_en or ""),
                "subject_id": resolved_subject_id,
                "chapter_id": chapter_id,
                "topic_id": topic.id,
            }
        ] + passages

    llm_questions = await _llm_chapter_questions(
        chapter_title=chapter_title,
        subject_name=subject_name,
        passages=passages,
        config=config,
    )

    assessment = Assessment(
        student_id=student_id,
        topic_id=topic.id if topic else None,
        subject_id=resolved_subject_id,
        chapter_id=chapter_id,
        title=title or f"Practice: {chapter_title}",
        config_json=config.model_dump_json(),
        total_questions=config.easy + config.medium + config.hard,
        max_score=0.0,
        status="in_progress",
    )
    db.add(assessment)
    db.flush()

    order = 0
    max_score = 0.0

    if llm_questions:
        # Prefer LLM items; pad from fallback bank if counts short
        by_diff: dict[str, list[dict]] = {"easy": [], "medium": [], "hard": []}
        for q in llm_questions:
            by_diff.setdefault(q["difficulty"], []).append(q)
        bank = (
            _question_bank_for_topic(topic)
            if topic
            else _fallback_bank_from_passages(chapter_title, passages)
        )
        for difficulty, count, marks_default in [
            ("easy", config.easy, config.marks_easy),
            ("medium", config.medium, config.marks_medium),
            ("hard", config.hard, config.marks_hard),
        ]:
            picked = by_diff.get(difficulty) or []
            for i in range(count):
                if i < len(picked):
                    item = picked[i]
                    prompt = item["prompt"]
                    marks = marks_default or item["max_marks"]
                    points = item.get("expected_points") or []
                else:
                    options = bank[difficulty]
                    prompt, marks, points = options[i % len(options)]
                    marks = marks_default or marks
                db.add(
                    Question(
                        assessment_id=assessment.id,
                        prompt=prompt,
                        difficulty=difficulty,
                        max_marks=marks,
                        expected_points_json=json.dumps(points, ensure_ascii=False),
                        sort_order=order,
                    )
                )
                order += 1
                max_score += marks
    else:
        bank = (
            _question_bank_for_topic(topic)
            if topic
            else _fallback_bank_from_passages(chapter_title, passages)
        )
        for difficulty, count, marks_default in [
            ("easy", config.easy, config.marks_easy),
            ("medium", config.medium, config.marks_medium),
            ("hard", config.hard, config.marks_hard),
        ]:
            options = bank[difficulty]
            for i in range(count):
                prompt, marks, points = options[i % len(options)]
                marks = marks_default or marks
                db.add(
                    Question(
                        assessment_id=assessment.id,
                        prompt=prompt,
                        difficulty=difficulty,
                        max_marks=marks,
                        expected_points_json=json.dumps(points, ensure_ascii=False),
                        sort_order=order,
                    )
                )
                order += 1
                max_score += marks

    assessment.max_score = max_score
    db.commit()
    db.refresh(assessment)
    return assessment


def finalize_assessment(db: Session, assessment_id: int) -> Assessment:
    assessment = db.get(Assessment, assessment_id)
    if not assessment:
        raise ValueError("Assessment not found")
    total = 0.0
    for q in assessment.questions:
        if q.answers:
            ans = q.answers[-1]
            if ans.evaluation:
                total += ans.evaluation.estimated_score
    assessment.estimated_score = total
    assessment.status = "completed"
    assessment.completed_at = datetime.utcnow()

    if assessment.topic_id:
        progress = (
            db.query(TopicProgress)
            .filter(
                TopicProgress.student_id == assessment.student_id,
                TopicProgress.topic_id == assessment.topic_id,
            )
            .first()
        )
        if progress and assessment.max_score:
            ratio = total / assessment.max_score
            if ratio >= 0.9:
                progress.status = TopicStatus.MASTERED.value
            elif ratio >= 0.7:
                progress.status = TopicStatus.COMPLETED.value
            elif ratio >= 0.5:
                progress.status = TopicStatus.PRACTICING.value
            else:
                progress.status = TopicStatus.NEEDS_IMPROVEMENT.value
            progress.last_studied_at = datetime.utcnow()
            progress.next_recommended_activity = "Review weak points from assessment feedback"

    db.commit()
    db.refresh(assessment)
    return assessment
