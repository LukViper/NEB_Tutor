"""Socratic teaching engine with curriculum-grounded responses."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import (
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

SYSTEM_PROMPT = """You are a patient but demanding personal tutor for Nepal NEB Grade 10 (SEE).

STRICT RULES:
1. Use ONLY the provided CONTEXT from approved Grade 10 materials. Never add outside facts.
2. If CONTEXT is insufficient, reply exactly with the refusal sentence provided.
3. Teach like a Socratic tutor: short explanations, then ONE check question.
4. Keep language Grade-10 appropriate. Support English and Nepali when asked.
5. For exam prep, mention keywords, structure, and what earns marks — without inventing official schemes.
6. Never dump long textbook paragraphs. Explain briefly, then check understanding.
7. Label AI marks as estimated only when scoring.
8. Greetings / "who are you" / help requests are allowed without CONTEXT. Be brief and invite a Grade 10 topic.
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


def _greeting_reply(language: str) -> str:
    if (language or "en").lower().startswith("ne"):
        return (
            "नमस्ते! म तपाईंको NEB कक्षा १० (SEE) ट्युटर हुँ। "
            "अंग्रेजी, नेपाली, गणित, विज्ञान, सामाजिक, ऐच्छिक गणित वा लेखाबाट "
            "कुनै विषय/पाठ सोध्नुहोस् — म स्वीकृत पाठ्यपुस्तकबाट मात्र सिकाउँछु।"
        )
    return (
        "Hi! I'm your NEB Grade 10 (SEE) tutor. "
        "Ask about English, Nepali, Math, Science, Social, Optional Math, or Account — "
        "I'll teach only from the approved textbooks. What topic should we start with?"
    )

PHASE_ORDER = [
    TeachingPhase.UNDERSTAND.value,
    TeachingPhase.EXPLAIN.value,
    TeachingPhase.CHECK.value,
    TeachingPhase.EXAM_PREP.value,
    TeachingPhase.PRACTICE.value,
]


def _next_phase(current: str) -> str:
    try:
        idx = PHASE_ORDER.index(current)
        return PHASE_ORDER[min(idx + 1, len(PHASE_ORDER) - 1)]
    except ValueError:
        return TeachingPhase.EXPLAIN.value


def _infer_phase(message: str, current: str, turn_count: int) -> str:
    lower = message.lower()
    if any(w in lower for w in ("practice", "test me", "assessment", "quiz")):
        return TeachingPhase.PRACTICE.value
    if any(w in lower for w in ("exam", "marks", "how to write", "model answer", "keyword")):
        return TeachingPhase.EXAM_PREP.value
    if turn_count <= 1:
        return TeachingPhase.UNDERSTAND.value
    if current == TeachingPhase.UNDERSTAND.value:
        return TeachingPhase.EXPLAIN.value
    if current == TeachingPhase.EXPLAIN.value:
        return TeachingPhase.CHECK.value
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
            return session
    # Resume active session for same topic if present
    q = db.query(LearningSession).filter(
        LearningSession.student_id == student_id,
        LearningSession.is_active.is_(True),
    )
    if topic_id:
        q = q.filter(LearningSession.topic_id == topic_id)
    session = q.order_by(LearningSession.last_interaction_at.desc()).first()
    if session:
        return session

    title = "Tutoring session"
    if topic_id:
        topic = db.get(Topic, topic_id)
        if topic:
            title = topic.title_en
    elif subject_id:
        subject = db.get(Subject, subject_id)
        if subject:
            title = f"{subject.name_en} tutoring"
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
        progress.next_recommended_activity = "Complete practice assessment"
    elif phase == TeachingPhase.CHECK.value:
        progress.status = TopicStatus.LEARNING.value
        progress.next_recommended_activity = "Answer check question"
    elif phase == TeachingPhase.EXAM_PREP.value:
        progress.next_recommended_activity = "Write a 2-mark exam-style answer"
    else:
        if progress.status == TopicStatus.NOT_STARTED.value:
            progress.status = TopicStatus.LEARNING.value
        progress.next_recommended_activity = "Continue Socratic tutoring"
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
    session = get_or_create_session(
        db,
        student_id=student_id,
        session_id=session_id,
        subject_id=subject_id or None,
        chapter_id=chapter_id,
        topic_id=topic_id,
    )
    subject_id = subject_id or session.subject_id
    chapter_id = chapter_id or session.chapter_id
    topic_id = topic_id or session.topic_id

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
        reply = _greeting_reply(language)
        used_live = False
        refusal = False
        grounded = True
        sources: list[SourceReference] = []
        new_phase = TeachingPhase.UNDERSTAND.value
        tutor_msg = ConversationMessage(
            session_id=session.id,
            role="tutor",
            content=reply,
            teaching_phase=new_phase,
            sources_json="[]",
            metadata_json=json.dumps({"used_live_model": False, "grounded": True, "greeting": True}),
        )
        db.add(tutor_msg)
        session.teaching_phase = new_phase
        session.last_interaction_at = datetime.utcnow()
        db.commit()
        return TutorMessageResponse(
            session_id=session.id,
            reply=reply,
            teaching_phase=new_phase,
            sources=[],
            grounded=True,
            refusal=False,
            follow_up_question="What Grade 10 topic should we study?",
        )

    passages = retrieve_passages(
        message,
        subject_id=subject_id,
        chapter_id=chapter_id,
        topic_id=topic_id,
        verified_only=True,
    )
    # Pull topic definitions only when the question relates to that topic
    if topic_id:
        from app.services.rag import _tokenize

        topic = db.get(Topic, topic_id)
        if topic and topic.definitions:
            topic_blob = " ".join(
                filter(None, [topic.title_en, topic.definitions, topic.formulas, topic.examples])
            ).lower()
            q_tokens = _tokenize(message)
            related = sum(1 for t in q_tokens if t in topic_blob) >= max(1, len(q_tokens) // 5) if q_tokens else False
            if related:
                passages = [
                    {
                        "document_id": None,
                        "book_title": "Topic definition (approved)",
                        "edition": None,
                        "page_number": None,
                        "chapter_id": topic.chapter_id,
                        "topic_id": topic.id,
                        "content": topic.definitions,
                        "score": 1.0,
                        "verification_status": "verified",
                        "is_sample": "SAMPLE" in (topic.title_en or ""),
                    }
                ] + passages

    grounded = is_grounding_sufficient(passages, message)
    sources = to_source_refs(passages) if grounded else []

    if not grounded:
        reply = (
            f"{REFUSAL_MESSAGE}\n\n"
            "Try asking a Grade 10 textbook question, e.g. "
            "“What is photosynthesis?”, “Explain Newton’s first law”, or pick a subject first."
        )
        used_live = False
        refusal = True
    else:
        context = build_context_block(passages[:5])
        history = (
            db.query(ConversationMessage)
            .filter(ConversationMessage.session_id == session.id)
            .order_by(ConversationMessage.id.desc())
            .limit(8)
            .all()
        )
        history = list(reversed(history))
        history_text = "\n".join(f"{m.role.upper()}: {m.content}" for m in history[-6:])

        phase_instruction = {
            TeachingPhase.UNDERSTAND.value: (
                "Phase UNDERSTAND: Clarify which concept is confusing. Ask one clarifying question. "
                "Do not fully explain yet."
            ),
            TeachingPhase.EXPLAIN.value: (
                "Phase EXPLAIN: Give a short Grade-10 explanation using CONTEXT only. "
                "Use a simple analogy if helpful. End with one check question."
            ),
            TeachingPhase.CHECK.value: (
                "Phase CHECK: Evaluate the student's latest answer against CONTEXT. "
                "If wrong, identify the misconception, give a simpler example, ask another question. "
                "Do not reveal a full final answer unless they are clearly stuck after multiple tries."
            ),
            TeachingPhase.EXAM_PREP.value: (
                "Phase EXAM PREP: Explain how this may be asked in SEE, keywords examiners expect, "
                "answer structure, essential points, and whether diagram/formula is needed. "
                "Remind that any marks guidance is estimated practice feedback."
            ),
            TeachingPhase.PRACTICE.value: (
                "Phase PRACTICE: Pose ONE practice question aligned to CONTEXT. Wait for the answer. "
                "Do not reveal the solution yet."
            ),
        }.get(phase, "Teach using CONTEXT only.")

        prompt = f"""LANGUAGE: {language}
TEACHING_PHASE: {phase}
{phase_instruction}

REFUSAL_IF_NEEDED: {REFUSAL_MESSAGE}

CONTEXT:
{context}

RECENT_DIALOGUE:
{history_text}

STUDENT: {message}

Reply as the tutor. Cite sources like (Book, p.X) when possible. Keep response concise.
"""
        inference = get_inference()
        reply, used_live = await inference.generate(prompt, system=SYSTEM_PROMPT, temperature=0.35)
        refusal = False
        if REFUSAL_MESSAGE[:40] in reply:
            refusal = True
            grounded = False

    # Advance phase lightly after explain
    new_phase = phase
    if grounded and phase == TeachingPhase.EXPLAIN.value and "?" in reply:
        new_phase = TeachingPhase.CHECK.value
    elif grounded and phase == TeachingPhase.UNDERSTAND.value and turn_count >= 1:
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
        metadata_json=json.dumps({"used_live_model": used_live, "grounded": grounded}),
    )
    db.add(tutor_msg)
    session.teaching_phase = new_phase
    session.last_interaction_at = datetime.utcnow()
    if not session.subject_id and subject_id:
        session.subject_id = subject_id
    if not session.topic_id and topic_id:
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
