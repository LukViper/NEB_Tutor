from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import ConversationMessage, LearningSession
from app.schemas.common import MessageOut, SessionOut, TutorMessageRequest, TutorMessageResponse
from app.services.tutor import clear_session_messages, handle_tutor_message

router = APIRouter(prefix="/tutor", tags=["tutor"])


@router.post("/message", response_model=TutorMessageResponse)
async def tutor_message(payload: TutorMessageRequest, db: Session = Depends(get_db)) -> TutorMessageResponse:
    if not payload.message.strip():
        raise HTTPException(400, "Message is required")
    return await handle_tutor_message(
        db,
        student_id=payload.student_id,
        message=payload.message.strip(),
        session_id=payload.session_id,
        subject_id=payload.subject_id,
        chapter_id=payload.chapter_id,
        topic_id=payload.topic_id,
        language=payload.language,
    )


@router.get("/sessions/{student_id}", response_model=list[SessionOut])
def list_sessions(student_id: int, db: Session = Depends(get_db)) -> list[LearningSession]:
    return (
        db.query(LearningSession)
        .filter(LearningSession.student_id == student_id)
        .order_by(LearningSession.last_interaction_at.desc())
        .limit(50)
        .all()
    )


@router.get("/sessions/{session_id}/messages", response_model=list[MessageOut])
def session_messages(session_id: int, db: Session = Depends(get_db)) -> list[ConversationMessage]:
    session = db.get(LearningSession, session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    return (
        db.query(ConversationMessage)
        .filter(ConversationMessage.session_id == session_id)
        .order_by(ConversationMessage.id)
        .all()
    )


@router.delete("/sessions/{session_id}/messages")
def clear_messages(session_id: int, db: Session = Depends(get_db)) -> dict:
    session = db.get(LearningSession, session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    clear_session_messages(db, session_id)
    return {"ok": True}


@router.post("/sessions/{session_id}/end", response_model=SessionOut)
def end_session(session_id: int, db: Session = Depends(get_db)) -> LearningSession:
    from datetime import datetime

    session = db.get(LearningSession, session_id)
    if not session:
        raise HTTPException(404, "Session not found")
    session.is_active = False
    session.ended_at = datetime.utcnow()
    db.commit()
    db.refresh(session)
    return session
