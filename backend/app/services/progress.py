"""Dashboard, progress, and resume helpers."""

from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.models import (
    Assessment,
    Chapter,
    LearningSession,
    Student,
    Subject,
    Topic,
    TopicProgress,
    TopicStatus,
)
from app.schemas.common import (
    DashboardOut,
    ProgressOut,
    SessionOut,
    StudentOut,
    SubjectSummary,
)
from app.services.inference import get_inference
from app.services.subject_filters import is_student_facing_subject


def ensure_default_student(db: Session, name: str = "Student", language: str = "en") -> Student:
    student = db.query(Student).order_by(Student.id).first()
    if student:
        return student
    student = Student(name=name, preferred_language=language, grade="10")
    db.add(student)
    db.commit()
    db.refresh(student)
    return student


def subject_summaries(db: Session, student_id: int) -> list[SubjectSummary]:
    subjects = db.query(Subject).filter(Subject.is_active.is_(True)).order_by(Subject.sort_order).all()
    out: list[SubjectSummary] = []
    for s in subjects:
        if not is_student_facing_subject(s):
            continue
        chapters = db.query(Chapter).filter(Chapter.subject_id == s.id).count()
        topics = (
            db.query(Topic)
            .join(Chapter)
            .filter(Chapter.subject_id == s.id)
            .count()
        )
        completed = (
            db.query(TopicProgress)
            .join(Topic)
            .join(Chapter)
            .filter(
                TopicProgress.student_id == student_id,
                Chapter.subject_id == s.id,
                TopicProgress.status.in_(
                    [TopicStatus.COMPLETED.value, TopicStatus.MASTERED.value]
                ),
            )
            .count()
        )
        pct = (completed / topics * 100.0) if topics else 0.0
        out.append(
            SubjectSummary(
                id=s.id,
                code=s.code,
                name_en=s.name_en,
                name_ne=s.name_ne,
                chapter_count=chapters,
                topic_count=topics,
                completion_pct=round(pct, 1),
            )
        )
    return out


async def build_dashboard(db: Session, student_id: int) -> DashboardOut:
    student = db.get(Student, student_id)
    if not student:
        raise ValueError("Student not found")

    continue_session = (
        db.query(LearningSession)
        .filter(LearningSession.student_id == student_id, LearningSession.is_active.is_(True))
        .order_by(LearningSession.last_interaction_at.desc())
        .first()
    )

    weak = (
        db.query(TopicProgress)
        .filter(
            TopicProgress.student_id == student_id,
            TopicProgress.status.in_(
                [TopicStatus.NEEDS_IMPROVEMENT.value, TopicStatus.LEARNING.value]
            ),
        )
        .order_by(TopicProgress.understanding_score.asc())
        .limit(5)
        .all()
    )

    recent = (
        db.query(Assessment)
        .filter(Assessment.student_id == student_id, Assessment.status == "completed")
        .order_by(Assessment.completed_at.desc())
        .limit(5)
        .all()
    )
    recent_scores = [
        {
            "assessment_id": a.id,
            "title": a.title,
            "estimated_score": a.estimated_score,
            "max_score": a.max_score,
            "completed_at": a.completed_at.isoformat() if a.completed_at else None,
        }
        for a in recent
    ]

    recommendation = "Import an official Grade 10 textbook and start a topic with the tutor."
    if continue_session and continue_session.topic_id:
        topic = db.get(Topic, continue_session.topic_id)
        recommendation = f"Continue: {topic.title_en if topic else continue_session.title}"
    elif weak:
        topic = db.get(Topic, weak[0].topic_id)
        recommendation = f"Revise weak topic: {topic.title_en if topic else 'selected topic'}"

    ai = await get_inference().status()

    return DashboardOut(
        student=StudentOut.model_validate(student),
        continue_learning=SessionOut.model_validate(continue_session) if continue_session else None,
        subjects=subject_summaries(db, student_id),
        weak_topics=[ProgressOut.model_validate(w) for w in weak],
        recent_scores=recent_scores,
        daily_recommendation=recommendation,
        ai_connected=ai.connected,
        ai_model=ai.model if ai.connected else None,
    )


def get_progress_for_student(db: Session, student_id: int) -> list[TopicProgress]:
    return (
        db.query(TopicProgress)
        .filter(TopicProgress.student_id == student_id)
        .order_by(TopicProgress.updated_at.desc())
        .all()
    )
