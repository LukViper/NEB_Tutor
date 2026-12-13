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
    Student,
    StudentAnswer,
    Topic,
    TopicProgress,
    TopicStatus,
)
from app.schemas.common import AssessmentConfig, EvaluationOut, SourceReference
from app.config import get_settings
from app.services.ai_cache.keys import context_fingerprint_from_text
from app.services.ai_cache.normalize import normalize_question
from app.services.ai_cache.types import CachePurpose, GenerationCacheSpec
from app.services.ai_cache.versions import DEFAULT_CURRICULUM_VERSION, PRACTICE_PROMPT_TEMPLATE_VERSION
from app.services.inference import get_inference
from app.services.rag import (
    build_context_block,
    clean_passage_text,
    filter_readable_passages,
    is_grounding_sufficient,
    is_readable_passage,
    retrieve_passages,
    to_source_refs,
)
from app.services.see_question_bank import (
    grid_summary,
    is_repeat,
    match_templates,
    practice_config_for,
    templates_for_prompt,
    vary_template,
)
from app.services.subject_language import resolve_teaching_language

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "This is an AI-estimated score for practice only. It is not an official NEB mark."
)


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-Z\u0900-\u097F]+", text.lower()) if len(t) > 2}


def _as_str_list(value: object, fallback: list[str]) -> list[str]:
    if value is None:
        return fallback
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return fallback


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
    chapter = None
    if assessment and assessment.chapter_id:
        from app.models import Chapter

        chapter = db.get(Chapter, assessment.chapter_id)
    passages = retrieve_passages(
        query,
        subject_id=assessment.subject_id if assessment else None,
        chapter_id=assessment.chapter_id if assessment else None,
        topic_id=topic.id if topic else None,
        verified_only=True,
        lock_subject=True,
        db=db,
        chapter_title_en=chapter.title_en if chapter else None,
        chapter_title_ne=chapter.title_ne if chapter else None,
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
    from app.models import Subject

    subject = db.get(Subject, assessment.subject_id) if assessment and assessment.subject_id else None
    student = db.get(Student, student_id)
    eval_language = resolve_teaching_language(
        subject_code=subject.code if subject else None,
        user_language=student.preferred_language if student else "en",
    )
    ne_eval = eval_language == "ne"

    if len(answer_text.split()) < 8:
        improvements.append(
            "उत्तर छोटो छ; पूर्ण अंकका लागि पाठ्यपुस्तकका सबै मुख्य बुँदाहरू समावेश गर्नुहोस्।"
            if ne_eval
            else "Answer is brief; include all required textbook points for fuller marks."
        )
        score = min(score, round(question.max_marks * (0.5 if question.max_marks <= 1 else 0.4), 1))

    model_answer = None
    rationale = None

    if grounded:
        context = build_context_block(passages[:4])
        feedback_lang = (
            "All string values in the JSON (correct_points, missing_points, improvements, model_answer, "
            "model_answer_rationale) must be written entirely in Nepali (नेपाली), even if the student answered in English."
            if ne_eval
            else
            "All string values in the JSON must be written entirely in English, even if the question or student answer used Nepali."
        )
        prompt = f"""You evaluate SEE Grade 10 practice answers. Marks are ESTIMATED only — never claim official NEB marks.

QUESTION ({question.max_marks} marks): {question.prompt}
STUDENT ANSWER: {answer_text}
EXPECTED POINTS: {json.dumps(expected, ensure_ascii=False)}
HEURISTIC_SCORE: {score}

CONTEXT (approved materials only):
{context}

{feedback_lang}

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
                correct = _as_str_list(data.get("correct_points"), correct)
                missing = _as_str_list(data.get("missing_points"), missing)
                incorrect = _as_str_list(data.get("incorrect_statements"), [])
                improvements = _as_str_list(data.get("improvements"), improvements)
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


def _question_bank_for_topic(
    topic: Topic, *, language: str = "en"
) -> dict[str, list[tuple[str, float, list[str]]]]:
    """Fallback practice prompts from topic metadata (SAMPLE-safe)."""
    title = topic.title_en
    ne_label = topic.title_ne or title
    defs = topic.definitions or f"Key ideas about {title}"
    points = extract_expected_points(topic, [])
    label = re.sub(r"\s*[—\-]\s*Overview\s*$", "", title.split("(")[0].strip(), flags=re.I).strip()
    if language == "ne":
        easy = [
            (f"पाठ्यपुस्तकअनुसार «{ne_label}» को परिभाषा लेख्नुहोस्।", 1.0, points[:2] or [defs[:120]]),
            (f"«{ne_label}» सँग सम्बन्धित पाठ्यपुस्तकका दुई उदाहरण लेख्नुहोस्।", 1.0, points[:2]),
        ]
        medium = [
            (f"«{ne_label}» आफ्नै शब्दमा एक उदाहरणसहित व्याख्या गर्नुहोस्।", 2.0, points[:3] or [defs]),
            (f"यो अध्यायमा «{ne_label}» किन महत्त्वपूर्ण छ — दुई कारण लेख्नुहोस्।", 2.0, points[:3]),
            (f"«{ne_label}» बारे SEE उत्तरका अनिवार्य बुँदाहरू लेख्नुहोस्।", 2.0, points[:4]),
        ]
        hard = [
            (f"«{ne_label}» बारे पूर्ण SEE-शैलीको उत्तर लेख्नुहोस् (परिभाषा, मुख्य बुँदा, उदाहरण)।", 4.0, points or [defs]),
            (f"विद्यार्थीले «{ne_label}» बारे अपूर्ण उत्तर लेखेको छ — पूर्ण अंकयोग्य उत्तर लेख्नुहोस्।", 4.0, points or [defs]),
            (f"«{ne_label}» सँग सम्बन्धित दुई विचार छुट्याउनुहोस् र सामान्य गल्ती लेख्नुहोस्।", 4.0, points or [defs]),
        ]
        return {"easy": easy, "medium": medium, "hard": hard}
    easy = [
        (f"Define {label} as used in the Grade 10 textbook.", 1.0, points[:2] or [defs[:120]]),
        (f"List two textbook examples related to {label}.", 1.0, points[:2]),
    ]
    medium = [
        (f"Explain {label} in your own words with one textbook example.", 2.0, points[:3] or [defs]),
        (f"State two textbook reasons that make {label} important in this chapter.", 2.0, points[:3]),
        (f"Write the essential SEE points for a question on {label}.", 2.0, points[:4]),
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


def _snippet_prompt(content: str, max_len: int = 140) -> str:
    text = clean_passage_text(content)
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def _recent_practice_prompts(
    db: Session,
    *,
    student_id: int,
    chapter_id: int | None,
    topic_id: int | None,
    limit: int = 40,
) -> list[str]:
    q = (
        db.query(Question.prompt)
        .join(Assessment, Question.assessment_id == Assessment.id)
        .filter(Assessment.student_id == student_id)
    )
    if chapter_id:
        q = q.filter(Assessment.chapter_id == chapter_id)
    elif topic_id:
        q = q.filter(Assessment.topic_id == topic_id)
    rows = q.order_by(Question.id.desc()).limit(limit).all()
    return [r[0] for r in rows if r[0]]


def _bank_from_templates(
    chapter_title: str,
    templates: list[dict],
    *,
    language: str = "en",
    avoided: list[str] | None = None,
) -> dict[str, list[tuple[str, float, list[str]]]]:
    avoided = avoided or []
    buckets: dict[str, list[tuple[str, float, list[str]]]] = {"easy": [], "medium": [], "hard": []}
    for i, item in enumerate(templates):
        stem = vary_template(item["stem"], salt=i + len(avoided))
        if is_repeat(stem, avoided):
            stem = vary_template(item["stem"], salt=i + 7 + len(avoided))
        diff = item.get("difficulty") or "medium"
        if diff not in buckets:
            diff = "medium"
        buckets[diff].append((stem, float(item["marks"]), [chapter_title]))
    if language == "ne":
        for diff, rows in buckets.items():
            buckets[diff] = [
                (f"{prompt} पाठ्यपुस्तकअनुसार उत्तर लेख्नुहोस्।", marks, pts) for prompt, marks, pts in rows
            ]
    return buckets


def _fallback_bank_from_passages(
    chapter_title: str,
    passages: list[dict],
    *,
    language: str = "en",
) -> dict[str, list[tuple[str, float, list[str]]]]:
    # Skip exercise-menu / MCQ banner lines that aren't teachable body text
    _skip = re.compile(
        r"तलका प्रश्न|सही विकल्प|कारण दिनुहोस्|छनोट गर्नुहोस्|अल्पवृष्टि|एन्टि इन्फ्लामेटरी|जलवायु परिवर्तन",
        re.I,
    )
    snippets = []
    for p in filter_readable_passages(passages)[:16]:
        content = clean_passage_text(p.get("content"))
        if not is_readable_passage(content):
            continue
        if _skip.search(content):
            continue
        snippets.append(content)
    clean_title = re.sub(r"\s*[—\-]\s*Overview\s*$", "", chapter_title, flags=re.I).strip()
    if not snippets:
        if language == "ne":
            return {
                "easy": [
                    (f"«{clean_title}» को मुख्य विचार पाठ्यपुस्तकअनुसार परिभाषा गर्नुहोस्।", 1.0, [clean_title]),
                    (f"«{clean_title}» बाट पाठ्यपुस्तकका दुई उदाहरण लेख्नुहोस्।", 1.0, [clean_title]),
                ],
                "medium": [
                    (f"«{clean_title}» बाट एउटा मुख्य अवधारणा उदाहरणसहित व्याख्या गर्नुहोस्।", 2.0, [clean_title]),
                    (f"«{clean_title}» मा सिकाइएका दुई महत्वपूर्ण बुँदाहरू लेख्नुहोस्।", 2.0, [clean_title]),
                    (f"«{clean_title}» बाट SEE उत्तरका अनिवार्य बुँदाहरू लेख्नुहोस्।", 2.0, [clean_title]),
                ],
                "hard": [
                    (f"«{clean_title}» बाट पूर्ण SEE-शैलीको उत्तर लेख्नुहोस्।", 4.0, [clean_title]),
                    (f"«{clean_title}» मा दुई सम्बन्धित विचार छुट्याउनुहोस् र सामान्य गल्ती उल्लेख गर्नुहोस्।", 4.0, [clean_title]),
                    (f"विद्यार्थीले «{clean_title}» बारे अपूर्ण उत्तर दिएको छ — सुधारिएको उत्तर लेख्नुहोस्।", 4.0, [clean_title]),
                ],
            }
        return {
            "easy": [
                (f"Define the main idea of “{clean_title}” as used in the Grade 10 textbook.", 1.0, [clean_title]),
                (f"List two textbook examples from “{clean_title}”.", 1.0, [clean_title]),
            ],
            "medium": [
                (f"Explain one key concept from “{clean_title}” with a textbook example.", 2.0, [clean_title]),
                (f"State two important textbook points taught in “{clean_title}”.", 2.0, [clean_title]),
                (f"Write the essential SEE points for a question from “{clean_title}”.", 2.0, [clean_title]),
            ],
            "hard": [
                (
                    f"Write a full SEE-style answer from “{clean_title}” (definition, key points, example/formula).",
                    4.0,
                    [clean_title],
                ),
                (
                    f"Distinguish two related ideas in “{clean_title}” and mention a common student mistake.",
                    4.0,
                    [clean_title],
                ),
                (
                    f"A student gave a short incomplete answer from “{clean_title}”. Write an improved full-mark response.",
                    4.0,
                    [clean_title],
                ),
            ],
        }

    def pts(text: str) -> list[str]:
        parts = [s.strip() for s in re.split(r"[.;।]\s+", text) if len(s.strip()) > 18]
        return parts[:4] or [text[:160]]

    s0 = snippets[0]
    s1 = snippets[min(1, len(snippets) - 1)]
    s2 = snippets[min(2, len(snippets) - 1)]
    s3 = snippets[min(3, len(snippets) - 1)]

    if language == "ne":
        easy = [
            (f"«{clean_title}» अनुसार पाठ्यपुस्तकले यसलाई के भन्छ: «{_snippet_prompt(s0)}»? छोटो परिभाषा लेख्नुहोस्।", 1.0, pts(s0)),
            (f"«{clean_title}» मा «{_snippet_prompt(s1, 100)}» बारे पाठ्यपुस्तकले दिएका दुई तथ्य लेख्नुहोस्।", 1.0, pts(s1)),
        ]
        medium = [
            (f"«{clean_title}» बाट यो विचार उदाहरणसहित व्याख्या गर्नुहोस्: «{_snippet_prompt(s2)}»।", 2.0, pts(s2)),
            (f"SEE शैलीमा (लगभग २ अंक) किन यो बुँदा महत्वपूर्ण छ भन्नुहोस्: «{_snippet_prompt(s3, 110)}»।", 2.0, pts(s3)),
            (f"«{_snippet_prompt(s0, 100)}» बारे पाठ्यपुस्तकका अनिवार्य बुँदाहरू लेख्नुहोस्।", 2.0, pts(s0)),
        ]
        hard = [
            (f"«{_snippet_prompt(s0, 90)}» बारे «{clean_title}» बाट पूर्ण SEE उत्तर लेख्नुहोस्।", 4.0, pts(s0)),
            (f"«{clean_title}» मा दुई विचार तुलना गर्नुहोस्: (१) «{_snippet_prompt(s1, 80)}» (२) «{_snippet_prompt(s2, 80)}»।", 4.0, pts(s1) + pts(s2)),
            (f"कमजोर उत्तरलाई पूर्ण अंकयोग्य उत्तरमा सुधार गर्नुहोस्: «{_snippet_prompt(s3)}»।", 4.0, pts(s3)),
        ]
        return {"easy": easy, "medium": medium, "hard": hard}

    easy = [
        (
            f"From “{clean_title}”, what does the textbook mean by: “{_snippet_prompt(s0)}”? Give a short definition.",
            1.0,
            pts(s0),
        ),
        (
            f"List two facts the textbook gives in “{clean_title}” about: “{_snippet_prompt(s1, 100)}”.",
            1.0,
            pts(s1),
        ),
    ]
    medium = [
        (
            f"Explain this idea from “{clean_title}” in your own words with one example: “{_snippet_prompt(s2)}”.",
            2.0,
            pts(s2),
        ),
        (
            f"In SEE style (about 2 marks), state why this “{clean_title}” point matters: “{_snippet_prompt(s3, 110)}”.",
            2.0,
            pts(s3),
        ),
        (
            f"State the essential textbook points from “{clean_title}” for: “{_snippet_prompt(s0, 100)}”.",
            2.0,
            pts(s0),
        ),
    ]
    hard = [
        (
            f"Write a full SEE answer from “{clean_title}” (definition, key points, example/formula) on: “{_snippet_prompt(s0, 90)}”.",
            4.0,
            pts(s0),
        ),
        (
            f"Compare these two ideas from “{clean_title}”: (1) “{_snippet_prompt(s1, 80)}” (2) “{_snippet_prompt(s2, 80)}”.",
            4.0,
            pts(s1) + pts(s2),
        ),
        (
            f"Improve a weak student answer on this “{clean_title}” point into a full-mark response: “{_snippet_prompt(s3)}”.",
            4.0,
            pts(s3),
        ),
    ]
    return {"easy": easy, "medium": medium, "hard": hard}


async def _llm_chapter_questions(
    *,
    chapter_title: str,
    subject_name: str | None,
    subject_code: str | None,
    chapter_id: int | None,
    passages: list[dict],
    config: AssessmentConfig,
    language: str = "en",
    templates: list[dict] | None = None,
    avoided_prompts: list[str] | None = None,
) -> list[dict] | None:
    """SEE-grid questions: same templates as the bank, new numbers/examples, no repeats."""
    if not passages and not templates:
        return None
    context = build_context_block(passages[:10]) if passages else "(no textbook excerpt — still follow SEE templates)"
    need = [
        ("easy", config.easy, config.marks_easy),
        ("medium", config.medium, config.marks_medium),
        ("hard", config.hard, config.marks_hard),
    ]
    spec = ", ".join(f"{count} {diff} ({marks} marks each)" for diff, count, marks in need if count > 0)
    if language == "ne":
        lang_block = (
            "OUTPUT_LANGUAGE: ne (Nepali / नेपाली) ONLY.\n"
            "Write every question prompt and every expected_point entirely in Nepali, even if CONTEXT mixes English.\n"
            "Do not write student-facing questions in English."
        )
    else:
        lang_block = (
            "OUTPUT_LANGUAGE: en (English) ONLY.\n"
            "Write every question prompt and every expected_point entirely in English.\n"
            "If CONTEXT is Nepali, translate ideas into English questions — do not write full questions in Nepali."
        )
    grid = grid_summary(subject_code, chapter_title)
    template_block = templates_for_prompt(templates or [])
    if not template_block:
        template_block = "(no printed templates for this heading — still use the SEE mark types above)"
    avoided = [p for p in (avoided_prompts or []) if p][:20]
    avoided_block = "\n".join(f"- {p}" for p in avoided) or "(none yet)"
    prompt = f"""Create SEE Grade 10 practice questions for this chapter.

SUBJECT: {subject_name or 'Grade 10'}
CHAPTER: {chapter_title}
NEEDED: {spec}

SEE PAPER GRID AND TOPIC WEIGHT:
{grid}

{lang_block}

PRINTED QUESTION-BANK TEMPLATES (skill + mark only — do NOT copy wording, names, or numbers):
{template_block}

ALREADY ASKED THIS STUDENT (do not repeat or lightly rephrase):
{avoided_block}

CONTEXT (textbook excerpts):
{context}

Rules:
- Match max_marks exactly to NEEDED (those are the real SEE item sizes for this paper).
- Write NEW isomorphic questions: same skill as a template (MCQ/fact/2-point/4-step), different example, numbers, organism, or scenario.
- Never reprint a template or an ALREADY ASKED item.
- Every question must be answerable from CONTEXT plus Grade 10 facts for this chapter.
- Do NOT ask vague meta questions like "Why is X — Overview important?".
- Cover different ideas; no two prompts that test the same fact.
- expected_points = short mark-scheme bullets (one bullet per mark).
- Return JSON only:
{{"questions":[{{"difficulty":"easy|medium|hard","prompt":"...","max_marks":number,"expected_points":["..."]}}]}}
"""
    settings = get_settings()
    cache_spec = GenerationCacheSpec(
        purpose=CachePurpose.CHAPTER_PRACTICE_QUESTIONS,
        normalized_question=normalize_question(f"generate_questions:{chapter_title}"),
        language=language,
        curriculum_version=DEFAULT_CURRICULUM_VERSION,
        subject_code=subject_code,
        chapter_id=chapter_id,
        system_prompt_version="practice-eval-system-v1",
        prompt_template_version=PRACTICE_PROMPT_TEMPLATE_VERSION,
        model_identifier=settings.inference_model,
        generation_parameters={
            "temperature": 0.4,
            "max_tokens": 1600,
            "easy": config.easy,
            "medium": config.medium,
            "hard": config.hard,
            "marks_easy": config.marks_easy,
            "marks_medium": config.marks_medium,
            "marks_hard": config.marks_hard,
        },
        context_fingerprint=context_fingerprint_from_text(
            context + "\nT:\n" + template_block + "\nA:\n" + avoided_block
        ),
    )
    try:
        text, _live, _meta = await get_inference().generate_cached(
            cache_spec,
            prompt,
            system="Return valid JSON only. New SEE-template questions; never copy the printed bank.",
            temperature=0.4,
            max_tokens=1600,
            allow_offline=False,
        )
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return None
        raw = match.group(0)
        data = None
        for candidate in (
            raw,
            re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", raw),
            re.sub(r",\s*([}\]])", r"\1", re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", raw)),
        ):
            try:
                data = json.loads(candidate)
                break
            except json.JSONDecodeError:
                continue
        if data is None:
            # Last resort: pull individual question objects
            objs = re.findall(r"\{[^{}]*\"prompt\"[^{}]*\}", raw)
            questions = []
            for chunk in objs:
                try:
                    questions.append(json.loads(re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", chunk)))
                except json.JSONDecodeError:
                    continue
            data = {"questions": questions}
        questions = data.get("questions") or []
        cleaned: list[dict] = []
        for q in questions:
            prompt_text = clean_passage_text(q.get("prompt") or "")
            if len(prompt_text) < 12:
                continue
            if "overview" in prompt_text.lower():
                continue
            if is_repeat(prompt_text, avoided):
                continue
            if templates and is_repeat(prompt_text, [t["stem"] for t in templates], threshold=0.84):
                continue
            if re.search(r"ज्ञ[ठडटछण्]|टघ|्््|(?:\sद्द\s){2,}", prompt_text):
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
    config = practice_config_for(
        subject.code if subject else None,
        (chapter.title_en if chapter else None) or (topic.title_en if topic else ""),
        base=config or AssessmentConfig(),
    )
    chapter_title = (chapter.title_en if chapter else None) or (topic.title_en if topic else "Chapter practice")
    subject_name = subject.name_en if subject else None
    student = db.get(Student, student_id)
    practice_language = resolve_teaching_language(
        subject_code=subject.code if subject else None,
        user_language=student.preferred_language if student else "en",
    )

    clean_title = re.sub(r"\s*[—\-]\s*Overview\s*$", "", chapter_title, flags=re.I).strip()
    query = (
        f"{subject_name or ''} {clean_title} "
        f"{chapter.title_ne if chapter and chapter.title_ne else ''} "
        f"definitions examples formulas बल गति force motion"
    )
    passages = chapter_passages_for_practice(
        subject_id=resolved_subject_id,
        chapter_id=chapter_id,
        topic_id=topic.id if topic else None,
        query=query,
        top_k=14,
        db=db,
        chapter_title_en=clean_title,
        chapter_title_ne=chapter.title_ne if chapter else None,
        subject_name=subject_name,
        page_start=chapter.page_start if chapter else None,
        page_end=chapter.page_end if chapter else None,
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

    templates = match_templates(clean_title, topic.title_en if topic else None)
    avoided = _recent_practice_prompts(
        db,
        student_id=student_id,
        chapter_id=chapter_id,
        topic_id=topic.id if topic else None,
    )
    llm_questions = await _llm_chapter_questions(
        chapter_title=clean_title,
        subject_name=subject_name,
        subject_code=subject.code if subject else None,
        chapter_id=chapter_id,
        passages=passages,
        config=config,
        language=practice_language,
        templates=templates,
        avoided_prompts=avoided,
    )
    # Drop vague meta prompts if the model still emits them
    if llm_questions:
        llm_questions = [
            q
            for q in llm_questions
            if "— overview" not in q["prompt"].lower()
            and " - overview" not in q["prompt"].lower()
            and "why is" not in q["prompt"].lower()[:20]
        ] or None

    assessment = Assessment(
        student_id=student_id,
        topic_id=topic.id if topic else None,
        subject_id=resolved_subject_id,
        chapter_id=chapter_id,
        title=title or f"Practice: {clean_title}",
        config_json=config.model_dump_json(),
        total_questions=config.easy + config.medium + config.hard,
        max_score=0.0,
        status="in_progress",
    )
    db.add(assessment)
    db.flush()

    order = 0
    max_score = 0.0

    passage_bank = _fallback_bank_from_passages(clean_title, passages, language=practice_language)
    template_bank = (
        _bank_from_templates(clean_title, templates, language=practice_language, avoided=avoided)
        if templates
        else {"easy": [], "medium": [], "hard": []}
    )
    topic_bank = _question_bank_for_topic(topic, language=practice_language) if topic else passage_bank
    bank: dict[str, list[tuple[str, float, list[str]]]] = {}
    for key in ("easy", "medium", "hard"):
        bank[key] = (template_bank.get(key) or []) + (passage_bank.get(key) or []) + (topic_bank.get(key) or [])

    by_diff: dict[str, list[dict]] = {"easy": [], "medium": [], "hard": []}
    for q in llm_questions or []:
        by_diff.setdefault(q["difficulty"], []).append(q)

    used_prompts = list(avoided)
    for difficulty, count, marks_default in [
        ("easy", config.easy, config.marks_easy),
        ("medium", config.medium, config.marks_medium),
        ("hard", config.hard, config.marks_hard),
    ]:
        picked = by_diff.get(difficulty) or []
        options = bank[difficulty] or passage_bank[difficulty]
        for i in range(count):
            prompt = None
            points: list[str] = []
            marks = marks_default
            if i < len(picked) and not is_repeat(picked[i]["prompt"], used_prompts):
                item = picked[i]
                prompt = item["prompt"]
                marks = marks_default or item["max_marks"]
                points = item.get("expected_points") or []
            if prompt is None:
                for offset in range(len(options)):
                    cand, cand_marks, cand_points = options[(i + offset) % len(options)]
                    if not is_repeat(cand, used_prompts):
                        prompt, marks, points = cand, marks_default or cand_marks, cand_points
                        break
                if prompt is None:
                    prompt, marks, points = options[i % len(options)]
                    marks = marks_default or marks
                    prompt = vary_template(prompt, salt=len(used_prompts) + i)
            used_prompts.append(prompt)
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
