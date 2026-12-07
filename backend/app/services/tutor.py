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
from app.services.inference import REFUSAL_MESSAGE, get_inference
from app.services.rag import (
    build_context_block,
    is_grounding_sufficient,
    retrieve_passages,
    to_source_refs,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a friendly, conversational personal tutor for Nepal NEB Grade 10 (SEE).

HARNESS (non-negotiable):
1. Stay ONLY inside the assigned SUBJECT (and chapter/topic when given).
2. Use ONLY the provided CONTEXT from approved Grade 10 textbooks. Never invent outside facts.
3. If CONTEXT cannot support the answer, say you need a textbook-backed question from this subject.
4. Be conversational and clear: you MAY give direct answers grounded in CONTEXT (definition, steps, formula, example).
5. After answering, often ask ONE short check question to keep learning active — not every turn must be Socratic-only.
6. Reply in the LANGUAGE field. Default is English. Do NOT reply in Nepali unless LANGUAGE is explicitly "ne".
7. Keep Grade-10 wording. Cite sources like (Book, p.X) when CONTEXT has page numbers.
8. If the student drifts to another subject, politely steer them back to the assigned subject.
9. Never dump long textbook paragraphs; explain in your own words from CONTEXT.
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
                f"नमस्ते! आज हामी {subject_name} — {chapter_name} मा कुरा गर्छौँ। "
                f"यो अध्यायबाट जे सोध्नुहुन्छ, म पाठ्यपुस्तकअनुसार स्पष्ट जवाफ दिन्छु।"
            )
        return (
            f"Hi! We're studying {subject_name} — {chapter_name}. "
            f"Ask anything from this chapter; I'll answer from the textbook and check your understanding."
        )
    if subject_name:
        if ne:
            return (
                f"नमस्ते! म अहिले {subject_name} मा मात्र सघाउँछु। "
                f"कुन अध्याय/विषयवस्तु बुझ्न चाहनुहुन्छ?"
            )
        return (
            f"Hi! Right now I'll stay with {subject_name} only. "
            f"Which chapter or idea should we talk through?"
        )
    if ne:
        return (
            "नमस्ते! म तपाईंको NEB कक्षा १० ट्युटर हुँ। "
            "Subjects बाट एउटा विषय छान्नुहोस्, अनि त्यस विषयको पाठ्यपुस्तकभित्र कुरा गरौँ।"
        )
    return (
        "Hi! I'm your NEB Grade 10 tutor. "
        "Pick a subject from Subjects first — then we'll chat only inside that textbook."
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
    # Default teaching language is English; only switch when explicitly Nepali
    lang = (language or "en").strip().lower()
    language = "ne" if lang.startswith("ne") else "en"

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

    turn_count = db.query(ConversationMessage).filter(ConversationMessage.session_id == session.id).count()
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

    if not subject_id:
        reply = (
            "Please open a subject (or chapter) from Subjects first. "
            "I'll stay inside that textbook only and answer from its chapters."
        )
        tutor_msg = ConversationMessage(
            session_id=session.id,
            role="tutor",
            content=reply,
            teaching_phase=TeachingPhase.UNDERSTAND.value,
            sources_json="[]",
            metadata_json=json.dumps({"used_live_model": False, "grounded": False, "needs_subject": True}),
        )
        db.add(tutor_msg)
        session.last_interaction_at = datetime.utcnow()
        db.commit()
        return TutorMessageResponse(
            session_id=session.id,
            reply=reply,
            teaching_phase=TeachingPhase.UNDERSTAND.value,
            sources=[],
            grounded=False,
            refusal=True,
            follow_up_question="Open Subjects → pick a chapter → Tutor",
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

    # "p.3" / "page 3" → stay on that printed textbook page inside the chapter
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
        # else keep full chapter window; model can say the page is outside this chapter

    passages = retrieve_passages(
        message if page_ask is None else f"{chapter_name or ''} {chapter_ne or ''} page {page_ask} {message}",
        subject_id=subject_id,
        chapter_id=chapter_id,
        topic_id=topic_id,
        verified_only=True,
        lock_subject=True,
        db=db,
        chapter_title_en=chapter_name,
        chapter_title_ne=chapter_ne,
        subject_name=subject_name,
        page_start=retrieve_start,
        page_end=retrieve_end,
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
    # Subject-locked sessions: accept in-subject hits even across English/Nepali mismatch
    if not grounded and passages and subject_id:
        if any(p.get("subject_id") == subject_id or p.get("chapter_id") == chapter_id for p in passages):
            grounded = True
    sources = to_source_refs(passages) if grounded else []

    if not grounded:
        scope = chapter_name or subject_name or "this subject"
        reply = (
            f"I can only teach from the approved {scope} textbook material I have loaded. "
            f"Try a question from this chapter/subject (definitions, examples, formulas, processes). "
            f"{REFUSAL_MESSAGE}"
        )
        used_live = False
        refusal = True
    else:
        context = build_context_block(passages[:6])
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
                "Clarify the student's goal briefly, then start answering from CONTEXT. "
                "Ask at most one short clarifying question if needed."
            ),
            TeachingPhase.EXPLAIN.value: (
                "Give a clear conversational explanation using CONTEXT only. "
                "Include definition/key points/formula/example as relevant. "
                "End with one short check question."
            ),
            TeachingPhase.CHECK.value: (
                "Respond to the student's answer using CONTEXT. Affirm what is right, "
                "correct gently with textbook ideas, then either deepen or ask one follow-up."
            ),
            TeachingPhase.EXAM_PREP.value: (
                "Show how this chapter idea may appear in SEE: keywords, structure, essential points. "
                "Stay inside CONTEXT. Marks guidance is estimated practice only."
            ),
            TeachingPhase.PRACTICE.value: (
                "Pose ONE practice question from THIS chapter CONTEXT only. Wait for the answer."
            ),
        }.get(phase, "Answer using CONTEXT only, stay in the assigned subject/chapter.")

        scope_line = f"ASSIGNED_SUBJECT: {subject_name or subject_id}"
        if chapter_name:
            scope_line += f"\nASSIGNED_CHAPTER: {chapter_name}"
        if topic_name:
            scope_line += f"\nASSIGNED_TOPIC: {topic_name}"

        lang_rule = (
            "Reply entirely in Nepali (नेपाली). Keep math symbols/formulas as usual."
            if language == "ne"
            else (
                "Reply entirely in clear English. CONTEXT may be Nepali — translate ideas into English. "
                "Do not write the full answer in Nepali. Nepali terms in parentheses are OK once."
            )
        )
        prompt = f"""LANGUAGE: {"ne" if language == "ne" else "en"}
{scope_line}
TEACHING_PHASE: {phase}
{phase_instruction}

OUTPUT_LANGUAGE_RULE: {lang_rule}

REFUSAL_IF_NEEDED: {REFUSAL_MESSAGE}

CONTEXT (approved textbook only — stay inside this harness):
{context}

RECENT_DIALOGUE:
{history_text}

STUDENT: {message}

Reply conversationally as the tutor for this subject/chapter only.
Follow OUTPUT_LANGUAGE_RULE strictly.
Always answer from CONTEXT — give the definition/explanation first, then one short check question.
Cite (Book, p.X) when possible.
"""
        inference = get_inference()
        reply, used_live = await inference.generate(prompt, system=SYSTEM_PROMPT, temperature=0.45)
        refusal = False
        if REFUSAL_MESSAGE[:40] in reply:
            refusal = True
            grounded = False

    new_phase = phase
    if grounded and phase == TeachingPhase.EXPLAIN.value and "?" in reply:
        new_phase = TeachingPhase.CHECK.value
    elif grounded and phase == TeachingPhase.UNDERSTAND.value:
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
                "used_live_model": used_live if grounded else False,
                "grounded": grounded,
                "subject_id": subject_id,
                "chapter_id": chapter_id,
                "topic_id": topic_id,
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

    return TutorMessageResponse(
        session_id=session.id,
        reply=reply,
        teaching_phase=new_phase,
        sources=sources,
        grounded=grounded,
        refusal=refusal,
        follow_up_question=follow_up,
    )


def clear_session_messages(db: Session, session_id: int) -> None:
    db.query(ConversationMessage).filter(ConversationMessage.session_id == session_id).delete()
    session = db.get(LearningSession, session_id)
    if session:
        session.teaching_phase = TeachingPhase.UNDERSTAND.value
        session.last_interaction_at = datetime.utcnow()
    db.commit()
