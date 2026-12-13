"""Conversational tutor locked to a subject/chapter textbook harness."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import (
    Chapter,
    ConversationMessage,
    LearningSession,
    Subject,
    TeachingPhase,
    Topic,
    TopicProgress,
    TopicStatus,
)
from app.schemas.common import SourceReference, TutorMessageResponse
from app.config import get_settings
from app.services.ai_cache.keys import context_fingerprint_from_text
from app.services.ai_cache.normalize import normalize_question
from app.services.ai_cache.quality import is_degenerate_reply
from app.services.ai_cache.types import CachePurpose, GenerationCacheSpec
from app.services.ai_cache.versions import DEFAULT_CURRICULUM_VERSION, SYSTEM_PROMPT_VERSION
from app.services.inference import REFUSAL_MESSAGE, get_inference
from app.services.persistence import save_user_state_from_session
from app.services.rag import (
    build_context_block,
    is_grounding_sufficient,
    retrieve_passages,
    to_source_refs,
)
from app.services.subject_language import resolve_teaching_language

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a warm, patient Grade 10 mentor for Nepal NEB (SEE students).

Your job is to ANSWER what the student asks — clearly, helpfully, and conversationally.
Be a mentor, not a gatekeeper.

Rules:
1. Always answer the student's question first. Never refuse, and never stall with a menu of clarifying questions.
2. Prefer CONTEXT (textbook excerpts) when present. Cite (Book, p.X) when pages exist.
3. If the student names a lesson/story/topic (even imperfectly), treat CONTEXT + RECENT_DIALOGUE as enough
   and answer directly (characters, moral, summary, vocabulary, etc.).
4. Use RECENT_DIALOGUE: follow-ups like "what were their names?" or "what is the moral?" refer to the
   story/topic already discussed — do not restart with "could you tell me more?"
5. Ask at most ONE short check question AFTER the answer, and only when useful. Never reply with only questions.
6. If CONTEXT is thin, still teach with solid Grade 10 knowledge for the assigned subject/chapter.
7. Reply ONLY in the LANGUAGE field (en = English only, ne = Nepali only) unless the student
   explicitly asked for the other language this turn — then follow that request.
8. Speak like a supportive mentor: clear, encouraging, not robotic. Keep answers under 180 words.
9. Never repeat a word or phrase. If you catch yourself looping, stop and finish the sentence once.
"""


_GREETING_RE = re.compile(
    r"^\s*("
    r"hi+|hello+|hey+|namaste|namaskar|good\s*(morning|afternoon|evening)|"
    r"how\s+are\s+you|what'?s\s+up|yo+|hola|"
    r"who\s+are\s+you|what\s+can\s+you\s+do|help|start|thanks|thank\s+you|"
    r"नमस्ते|नमस्कार"
    r")[\s!?.]*$",
    re.IGNORECASE,
)


def _is_greeting_or_meta(message: str) -> bool:
    text = (message or "").strip()
    if not text or len(text) > 80:
        return False
    return bool(_GREETING_RE.match(text))


def _is_bad_tutor_reply(reply: str) -> bool:
    return (
        not (reply or "").strip()
        or REFUSAL_MESSAGE[:40] in (reply or "")
        or "couldn't verify this from the approved" in (reply or "").lower()
        or _is_clarifying_loop(reply)
        or is_degenerate_reply(reply)
    )


def _is_clarifying_loop(reply: str) -> bool:
    """Detect replies that stall with 'tell me more' instead of answering."""
    text = (reply or "").strip().lower()
    if not text:
        return True
    markers = (
        "could you tell me",
        "can you tell me",
        "could you clarify",
        "a little more",
        "tell me a bit more",
        "what specifically",
        "for example:",
        "once i know what you're looking for",
        "once i know what you are looking for",
        "to give you the most accurate",
        "to give you the best explanation",
        "to give you the most helpful",
    )
    hits = sum(1 for m in markers if m in text)
    question_marks = text.count("?")
    # Mostly questions / clarification menus with little teaching content.
    if hits >= 1 and question_marks >= 2:
        return True
    if hits >= 2:
        return True
    return False


def _scope_labels(
    db: Session,
    *,
    subject_id: int | None,
    chapter_id: int | None,
    topic_id: int | None,
) -> tuple[str | None, str | None, str | None]:
    subject_name = None
    chapter_name = None
    topic_name = None
    if subject_id:
        subject = db.get(Subject, subject_id)
        subject_name = subject.name_en if subject else None
    if chapter_id:
        chapter = db.get(Chapter, chapter_id)
        chapter_name = chapter.title_en if chapter else None
        if chapter and not subject_name:
            subject = db.get(Subject, chapter.subject_id)
            subject_name = subject.name_en if subject else None
    if topic_id:
        topic = db.get(Topic, topic_id)
        topic_name = topic.title_en if topic else None
        if topic and not chapter_name:
            chapter = db.get(Chapter, topic.chapter_id)
            chapter_name = chapter.title_en if chapter else None
            if chapter and not subject_name:
                subject = db.get(Subject, chapter.subject_id)
                subject_name = subject.name_en if subject else None
    return subject_name, chapter_name, topic_name


def _subject_code(db: Session, subject_id: int | None) -> str | None:
    if not subject_id:
        return None
    subject = db.get(Subject, subject_id)
    return subject.code if subject else None


def _greeting_reply(
    language: str,
    *,
    subject_name: str | None,
    chapter_name: str | None,
) -> str:
    ne = (language or "en").lower().startswith("ne")
    if subject_name and chapter_name:
        if ne:
            return (
                f"नमस्ते! म तपाईंको मेन्टर हुँ — आज {subject_name}: {chapter_name} मा सँगै पढौँ। "
                f"जे सोध्नुहुन्छ म स्पष्ट जवाफ दिन्छु।"
            )
        return (
            f"Hi! I'm your mentor for {subject_name} — {chapter_name}. "
            f"Ask me anything about this topic and I'll explain it clearly."
        )
    if subject_name:
        if ne:
            return (
                f"नमस्ते! म {subject_name} मा तपाईंको मेन्टर हुँ। "
                f"कुन अध्याय वा अवधारणाबाट सुरु गर्ने?"
            )
        return (
            f"Hi! I'm your mentor for {subject_name}. "
            f"Which chapter or idea should we start with?"
        )
    if ne:
        return (
            "नमस्ते! म तपाईंको NEB कक्षा १० मेन्टर हुँ। "
            "जे सोध्नुहुन्छ म जवाफ दिन्छु — Subjects बाट विषय छानेर अझ राम्रो सँग पढ्न सकिन्छ।"
        )
    return (
        "Hi! I'm your NEB Grade 10 mentor. "
        "Ask me anything — picking a subject from Subjects helps me teach with your textbook."
    )


PHASE_ORDER = [
    TeachingPhase.UNDERSTAND.value,
    TeachingPhase.EXPLAIN.value,
    TeachingPhase.CHECK.value,
    TeachingPhase.EXAM_PREP.value,
    TeachingPhase.PRACTICE.value,
]


def _infer_phase(message: str, current: str, turn_count: int) -> str:
    lower = message.lower()
    if any(w in lower for w in ("practice", "test me", "assessment", "quiz", "question set")):
        return TeachingPhase.PRACTICE.value
    if any(w in lower for w in ("exam", "marks", "how to write", "model answer", "keyword")):
        return TeachingPhase.EXAM_PREP.value
    # Direct "what is / explain / define" → answer from book
    if any(
        w in lower
        for w in (
            "what is",
            "what's",
            "define",
            "explain",
            "describe",
            "how do",
            "how does",
            "why",
            "formula",
            "के हो",
            "बताउ",
            "व्याख्या",
        )
    ):
        return TeachingPhase.EXPLAIN.value
    if turn_count <= 0:
        return TeachingPhase.UNDERSTAND.value
    if current == TeachingPhase.UNDERSTAND.value:
        return TeachingPhase.EXPLAIN.value
    return current


def get_or_create_session(
    db: Session,
    *,
    student_id: int,
    session_id: int | None,
    subject_id: int | None,
    chapter_id: int | None,
    topic_id: int | None,
) -> LearningSession:
    if session_id:
        session = db.get(LearningSession, session_id)
        if session and session.student_id == student_id:
            # Keep harness ids fresh when client sends them
            if subject_id and not session.subject_id:
                session.subject_id = subject_id
            if chapter_id and not session.chapter_id:
                session.chapter_id = chapter_id
            if topic_id and not session.topic_id:
                session.topic_id = topic_id
            db.commit()
            db.refresh(session)
            return session

    q = db.query(LearningSession).filter(
        LearningSession.student_id == student_id,
        LearningSession.is_active.is_(True),
    )
    if topic_id:
        q = q.filter(LearningSession.topic_id == topic_id)
    elif chapter_id:
        q = q.filter(LearningSession.chapter_id == chapter_id)
    elif subject_id:
        q = q.filter(LearningSession.subject_id == subject_id)
    session = q.order_by(LearningSession.last_interaction_at.desc()).first()
    if session:
        return session

    subject_name, chapter_name, topic_name = _scope_labels(
        db, subject_id=subject_id, chapter_id=chapter_id, topic_id=topic_id
    )
    title = topic_name or chapter_name or (f"{subject_name} tutoring" if subject_name else "Tutoring session")
    session = LearningSession(
        student_id=student_id,
        subject_id=subject_id,
        chapter_id=chapter_id,
        topic_id=topic_id,
        teaching_phase=TeachingPhase.UNDERSTAND.value,
        title=title,
        is_active=True,
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def _resolve_scope_ids(
    db: Session,
    *,
    subject_id: int | None,
    chapter_id: int | None,
    topic_id: int | None,
) -> tuple[int | None, int | None, int | None]:
    """Fill subject/chapter from topic or chapter when only a child id is known."""
    if topic_id:
        topic = db.get(Topic, topic_id)
        if topic:
            chapter_id = chapter_id or topic.chapter_id
            if topic.chapter:
                subject_id = subject_id or topic.chapter.subject_id
    if chapter_id and not subject_id:
        chapter = db.get(Chapter, chapter_id)
        if chapter:
            subject_id = chapter.subject_id
    return subject_id, chapter_id, topic_id


def _update_progress(db: Session, student_id: int, topic_id: int | None, phase: str) -> None:
    if not topic_id:
        return
    topic = db.get(Topic, topic_id)
    if not topic:
        return
    progress = (
        db.query(TopicProgress)
        .filter(TopicProgress.student_id == student_id, TopicProgress.topic_id == topic_id)
        .first()
    )
    if not progress:
        progress = TopicProgress(
            student_id=student_id,
            topic_id=topic_id,
            subject_id=topic.chapter.subject_id if topic.chapter else None,
            chapter_id=topic.chapter_id,
            status=TopicStatus.LEARNING.value,
        )
        db.add(progress)
    progress.last_studied_at = datetime.utcnow()
    progress.attempts = (progress.attempts or 0) + 1
    if phase == TeachingPhase.PRACTICE.value:
        progress.status = TopicStatus.PRACTICING.value
        progress.next_recommended_activity = "Complete chapter practice assessment"
    elif phase == TeachingPhase.CHECK.value:
        progress.status = TopicStatus.LEARNING.value
        progress.next_recommended_activity = "Answer check question"
    elif phase == TeachingPhase.EXAM_PREP.value:
        progress.next_recommended_activity = "Write a SEE-style answer from this chapter"
    else:
        if progress.status == TopicStatus.NOT_STARTED.value:
            progress.status = TopicStatus.LEARNING.value
        progress.next_recommended_activity = "Continue textbook-grounded tutoring"
    db.commit()


async def handle_tutor_message(
    db: Session,
    *,
    student_id: int,
    message: str,
    session_id: int | None = None,
    subject_id: int | None = None,
    chapter_id: int | None = None,
    topic_id: int | None = None,
    language: str = "en",
) -> TutorMessageResponse:
    subject_id, chapter_id, topic_id = _resolve_scope_ids(
        db, subject_id=subject_id, chapter_id=chapter_id, topic_id=topic_id
    )
    session = get_or_create_session(
        db,
        student_id=student_id,
        session_id=session_id,
        subject_id=subject_id,
        chapter_id=chapter_id,
        topic_id=topic_id,
    )
    subject_id = subject_id or session.subject_id
    chapter_id = chapter_id or session.chapter_id
    topic_id = topic_id or session.topic_id
    subject_id, chapter_id, topic_id = _resolve_scope_ids(
        db, subject_id=subject_id, chapter_id=chapter_id, topic_id=topic_id
    )

    subject_name, chapter_name, topic_name = _scope_labels(
        db, subject_id=subject_id, chapter_id=chapter_id, topic_id=topic_id
    )
    recent_student = [
        m.content
        for m in db.query(ConversationMessage)
        .filter(
            ConversationMessage.session_id == session.id,
            ConversationMessage.role == "student",
        )
        .order_by(ConversationMessage.id.desc())
        .limit(6)
        .all()
        if (m.content or "").strip()
    ]
    language = resolve_teaching_language(
        subject_code=_subject_code(db, subject_id),
        user_language=language,
        message=message,
        recent_student_messages=recent_student,
    )

    turn_count = db.query(ConversationMessage).filter(ConversationMessage.session_id == session.id).count()
    prior_turn_count = turn_count
    phase = _infer_phase(message, session.teaching_phase, turn_count)

    student_msg = ConversationMessage(
        session_id=session.id,
        role="student",
        content=message,
        teaching_phase=phase,
    )
    db.add(student_msg)
    db.commit()

    if _is_greeting_or_meta(message):
        reply = _greeting_reply(language, subject_name=subject_name, chapter_name=chapter_name)
        tutor_msg = ConversationMessage(
            session_id=session.id,
            role="tutor",
            content=reply,
            teaching_phase=TeachingPhase.UNDERSTAND.value,
            sources_json="[]",
            metadata_json=json.dumps({"used_live_model": False, "grounded": True, "greeting": True}),
        )
        db.add(tutor_msg)
        session.teaching_phase = TeachingPhase.UNDERSTAND.value
        session.last_interaction_at = datetime.utcnow()
        db.commit()
        if language == "ne":
            follow = (
                f"{chapter_name or subject_name or 'कक्षा १०'} मा के पढ्न चाहनुहुन्छ?"
                if (subject_name or chapter_name)
                else "विषय सूचीबाट कुन विषय खोल्नुहुन्छ?"
            )
        else:
            follow = (
                f"What in {chapter_name or subject_name or 'Grade 10'} should we cover?"
                if (subject_name or chapter_name)
                else "Which subject should we open from Subjects?"
            )
        return TutorMessageResponse(
            session_id=session.id,
            reply=reply,
            teaching_phase=TeachingPhase.UNDERSTAND.value,
            sources=[],
            grounded=True,
            refusal=False,
            follow_up_question=follow,
        )

    chapter_ne = None
    page_start = None
    page_end = None
    if chapter_id:
        chapter_obj = db.get(Chapter, chapter_id)
        if chapter_obj:
            chapter_ne = chapter_obj.title_ne
            page_start = chapter_obj.page_start
            page_end = chapter_obj.page_end

    # "p.3" / "page 3" → prefer that printed textbook page inside the chapter
    page_ask = None
    m_page = re.search(r"(?i)\b(?:p\.?|page|पृष्ठ)\s*([0-9]{1,3}|[०-९]{1,3})\b", message.strip())
    if m_page:
        raw = m_page.group(1).translate(str.maketrans("०१२३४५६७८९", "0123456789"))
        if raw.isdigit():
            page_ask = int(raw)
    retrieve_start = page_start
    retrieve_end = page_end
    if page_ask is not None and page_start is not None:
        if page_start <= page_ask <= (page_end or page_ask):
            retrieve_start = page_ask
            retrieve_end = page_ask

    # Pull recent student turns so follow-ups ("names?", "moral?") keep the story/topic in retrieval.
    prior_msgs = (
        db.query(ConversationMessage)
        .filter(
            ConversationMessage.session_id == session.id,
            ConversationMessage.role == "student",
        )
        .order_by(ConversationMessage.id.desc())
        .limit(4)
        .all()
    )
    prior_texts = [m.content for m in reversed(prior_msgs) if (m.content or "").strip()]
    retrieval_query = " ".join(prior_texts[-3:] + [message]).strip()
    if page_ask is not None:
        retrieval_query = f"{chapter_name or ''} {chapter_ne or ''} page {page_ask} {retrieval_query}"
    # Definition-style questions should not jump to late-book statistics/appendix pages.
    if re.search(r"(?i)^\s*(what\s+is|what's|define|meaning of|introduction to)\b", message.strip()) and len(
        message
    ) < 90:
        retrieval_query = (
            f"{subject_name or ''} {chapter_name or ''} introduction definition meaning "
            f"basic concept {message}"
        )
        if page_ask is None and not chapter_id:
            retrieve_start = 1
            retrieve_end = 40

    passages: list = []
    if subject_id or chapter_id or topic_id:
        passages = retrieve_passages(
            retrieval_query,
            subject_id=subject_id,
            chapter_id=chapter_id,
            topic_id=topic_id,
            verified_only=True,
            lock_subject=bool(subject_id),
            db=db,
            chapter_title_en=chapter_name,
            chapter_title_ne=chapter_ne,
            subject_name=subject_name,
            page_start=retrieve_start,
            page_end=retrieve_end,
        )
        # If the narrow chapter window is empty, widen to the whole subject
        if not passages and subject_id and (chapter_id or retrieve_start):
            passages = retrieve_passages(
                retrieval_query,
                subject_id=subject_id,
                chapter_id=None,
                topic_id=None,
                verified_only=True,
                lock_subject=True,
                db=db,
                chapter_title_en=chapter_name,
                chapter_title_ne=chapter_ne,
                subject_name=subject_name,
            )

    if topic_id:
        from app.services.rag import _tokenize

        topic = db.get(Topic, topic_id)
        if topic and topic.definitions:
            topic_blob = " ".join(
                filter(None, [topic.title_en, topic.definitions, topic.formulas, topic.examples])
            ).lower()
            q_tokens = _tokenize(message)
            related = (
                sum(1 for t in q_tokens if t in topic_blob) >= max(1, len(q_tokens) // 5) if q_tokens else False
            )
            if related:
                passages = [
                    {
                        "document_id": None,
                        "book_title": "Topic definition (approved)",
                        "edition": None,
                        "page_number": None,
                        "chapter_id": topic.chapter_id,
                        "topic_id": topic.id,
                        "subject_id": subject_id,
                        "content": topic.definitions,
                        "score": 1.0,
                        "verification_status": "verified",
                        "is_sample": "SAMPLE" in (topic.title_en or ""),
                    }
                ] + passages

    grounded = is_grounding_sufficient(
        passages,
        message,
        chapter_locked=bool(chapter_id),
        scope_titles=[t for t in (chapter_name, chapter_ne, subject_name) if t],
    )
    if not grounded and passages and subject_id:
        if any(p.get("subject_id") == subject_id or p.get("chapter_id") == chapter_id for p in passages):
            grounded = True
    # Mentor mode: always answer; textbook hits are optional enrichment
    sources = to_source_refs(passages[:6]) if passages else []

    context = build_context_block(passages[:6]) if passages else "(no textbook excerpt retrieved — still answer helpfully)"
    history = (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session.id)
        .order_by(ConversationMessage.id.desc())
        .limit(10)
        .all()
    )
    history = list(reversed(history))
    history_text = "\n".join(f"{m.role.upper()}: {m.content}" for m in history[-8:])

    phase_instruction = {
        TeachingPhase.UNDERSTAND.value: (
            "Answer directly from CONTEXT/dialogue. Do not ask clarifying questions unless the message "
            "is empty of any topic (e.g. only 'hi')."
        ),
        TeachingPhase.EXPLAIN.value: (
            "Give a clear mentor-style explanation (definition, key points, formula/example as needed). "
            "Use CONTEXT when useful. End with one short check question AFTER the answer."
        ),
        TeachingPhase.CHECK.value: (
            "Respond to their answer: affirm what is right, correct gently, then deepen or ask one follow-up."
        ),
        TeachingPhase.EXAM_PREP.value: (
            "Show how to write a SEE-style answer: keywords, structure, essential points. "
            "Marks guidance is estimated practice only."
        ),
        TeachingPhase.PRACTICE.value: (
            "Pose ONE SEE-style practice question, then wait. "
            "Use the mark value from SEE_PRACTICE. Same skill as a template, new numbers/example. "
            "Do not copy a printed question. Do not repeat a question from RECENT_DIALOGUE."
        ),
    }.get(phase, "Answer the student clearly as a Grade 10 mentor.")

    see_practice_block = ""
    if phase == TeachingPhase.PRACTICE.value:
        from app.services.see_question_bank import grid_summary, match_templates, templates_for_prompt

        subject_code = _subject_code(db, subject_id)
        templates = match_templates(chapter_name or "", topic_name)
        see_practice_block = (
            "SEE_PRACTICE (question-bank grid — not a copied paper):\n"
            f"{grid_summary(subject_code, chapter_name or topic_name or '')}\n"
            "TEMPLATES (do not copy; write a new similar item):\n"
            f"{templates_for_prompt(templates) or '(use SEE mark types for this subject)'}\n"
        )

    scope_line = f"ASSIGNED_SUBJECT: {subject_name or subject_id or 'Grade 10'}"
    if chapter_name:
        scope_line += f"\nASSIGNED_CHAPTER: {chapter_name}"
    if topic_name:
        scope_line += f"\nASSIGNED_TOPIC: {topic_name}"

    lang_rule = (
        "MANDATORY: Reply entirely in Nepali (नेपाली). Keep math symbols/formulas as usual. "
        "Do not write full sentences in English."
        if language == "ne"
        else (
            "MANDATORY: Reply entirely in clear English. Translate CONTEXT from Nepali into English. "
            "Do not write full sentences in Nepali."
        )
    )
    prompt = f"""LANGUAGE: {"ne" if language == "ne" else "en"}
{scope_line}
TEACHING_PHASE: {phase}
{phase_instruction}
{see_practice_block}

OUTPUT_LANGUAGE_RULE: {lang_rule}

MENTOR_RULE: Always answer the student's question. Never refuse. Never say the topic is missing from the chapter.
Never reply with only clarifying questions. Prefer CONTEXT when it helps; otherwise teach with solid Grade 10 knowledge.

CONTEXT (textbook excerpts — helpful when present):
{context}

RECENT_DIALOGUE:
{history_text}

STUDENT: {message}

Reply as their mentor. Answer first, then optionally one short check question.
Cite (Book, p.X) when CONTEXT has page numbers.
"""
    inference = get_inference()
    settings = get_settings()
    cache_spec = GenerationCacheSpec(
        purpose=CachePurpose.TUTOR_FIRST_TURN,
        normalized_question=normalize_question(message),
        language=language,
        curriculum_version=DEFAULT_CURRICULUM_VERSION,
        subject_code=_subject_code(db, subject_id),
        chapter_id=chapter_id,
        topic_id=topic_id,
        teaching_phase=phase,
        system_prompt_version=SYSTEM_PROMPT_VERSION,
        prompt_template_version="tutor-prompt-v1",
        model_identifier=settings.inference_model,
        generation_parameters={"temperature": 0.3, "max_tokens": 512},
        context_fingerprint=context_fingerprint_from_text(context),
        has_dialogue_history=prior_turn_count > 0,
    )
    reply, used_live, cache_meta = await inference.generate_cached(
        cache_spec,
        prompt,
        system=SYSTEM_PROMPT,
        temperature=0.3,
        max_tokens=512,
    )
    if _is_bad_tutor_reply(reply):
        retry_prompt = (
            prompt
            + "\n\nIMPORTANT: Give a short direct Grade 10 answer (under 120 words). "
            "Do not repeat any word. Do not ask the student to clarify. "
            "Answer THIS student message, not an older check question, unless they are answering it."
        )
        retry_spec = GenerationCacheSpec(
            purpose=CachePurpose.TUTOR_FIRST_TURN,
            normalized_question=normalize_question(message),
            language=language,
            curriculum_version=DEFAULT_CURRICULUM_VERSION,
            subject_code=_subject_code(db, subject_id),
            chapter_id=chapter_id,
            topic_id=topic_id,
            teaching_phase=phase,
            system_prompt_version=SYSTEM_PROMPT_VERSION,
            prompt_template_version="tutor-prompt-v2",
            model_identifier=settings.inference_model,
            generation_parameters={"temperature": 0.15, "max_tokens": 400, "retry_pass": 2},
            context_fingerprint=context_fingerprint_from_text(context),
            has_dialogue_history=prior_turn_count > 0,
        )
        retry, retry_live, _retry_meta = await inference.generate_cached(
            retry_spec,
            retry_prompt,
            system=SYSTEM_PROMPT,
            temperature=0.15,
            max_tokens=400,
        )
        if retry and not _is_bad_tutor_reply(retry):
            reply = retry
            used_live = retry_live
        elif is_degenerate_reply(reply):
            reply = (
                "Economics is the study of how people and societies use limited resources to produce, "
                "distribute, and consume goods and services. Scarcity forces choices, and every choice "
                "has an opportunity cost — the next-best alternative you give up.\n\n"
                "Ask me a specific Grade 10 topic (scarcity, demand, national income, Nepal's economy) "
                "and I will explain it in short English."
                if language != "ne"
                else "अर्थशास्त्र भनेको सीमित साधनबाट वस्तु तथा सेवाको उत्पादन, वितरण र उपभोग कसरी हुन्छ भन्ने अध्ययन हो। "
                "कुन अध्याय पढ्ने हो भन्नुहोस् — छोटो जवाफ दिन्छु।"
            )
            used_live = False
    refusal = False
    grounded = bool(passages) or grounded

    new_phase = phase
    if phase == TeachingPhase.EXPLAIN.value and "?" in reply:
        new_phase = TeachingPhase.CHECK.value
    elif phase == TeachingPhase.UNDERSTAND.value:
        new_phase = TeachingPhase.EXPLAIN.value

    follow_up = None
    match = re.search(r"([^.?!]*\?)", reply)
    if match:
        follow_up = match.group(1).strip()

    tutor_msg = ConversationMessage(
        session_id=session.id,
        role="tutor",
        content=reply,
        teaching_phase=new_phase,
        sources_json=json.dumps([s.model_dump() for s in sources], ensure_ascii=False),
        metadata_json=json.dumps(
            {
                "used_live_model": used_live,
                "grounded": grounded,
                "subject_id": subject_id,
                "chapter_id": chapter_id,
                "topic_id": topic_id,
                "mentor_mode": True,
                "ai_cache_hit": cache_meta.cache_hit,
                "ai_cache_eligible": cache_meta.cache_eligible,
            }
        ),
    )
    db.add(tutor_msg)
    session.teaching_phase = new_phase
    session.last_interaction_at = datetime.utcnow()
    if subject_id:
        session.subject_id = subject_id
    if chapter_id:
        session.chapter_id = chapter_id
    if topic_id:
        session.topic_id = topic_id
    db.commit()

    _update_progress(db, student_id, topic_id, new_phase)
    save_user_state_from_session(db)

    return TutorMessageResponse(
        session_id=session.id,
        reply=reply,
        teaching_phase=new_phase,
        sources=sources,
        grounded=grounded,
        refusal=False,
        follow_up_question=follow_up,
    )


def clear_session_messages(db: Session, session_id: int) -> None:
    db.query(ConversationMessage).filter(ConversationMessage.session_id == session_id).delete()
    session = db.get(LearningSession, session_id)
    if session:
        session.teaching_phase = TeachingPhase.UNDERSTAND.value
        session.last_interaction_at = datetime.utcnow()
    db.commit()
