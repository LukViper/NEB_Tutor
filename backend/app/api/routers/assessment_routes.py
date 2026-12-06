from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from app.db.session import get_db
from app.models import Assessment, Question
from app.schemas.common import (
    AnswerSubmit,
    AssessmentCreate,
    AssessmentOut,
    EvaluationOut,
    QuestionOut,
)
from app.services.evaluation import create_assessment, evaluate_answer, finalize_assessment

router = APIRouter(prefix="/assessments", tags=["assessments"])


@router.post("", response_model=AssessmentOut)
async def start_assessment(payload: AssessmentCreate, db: Session = Depends(get_db)) -> Assessment:
    if not payload.topic_id and not payload.chapter_id:
        raise HTTPException(400, "topic_id or chapter_id is required")
    try:
        assessment = await create_assessment(
            db,
            student_id=payload.student_id,
            topic_id=payload.topic_id,
            chapter_id=payload.chapter_id,
            subject_id=payload.subject_id,
            title=payload.title,
            config=payload.config,
        )
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return (
        db.query(Assessment)
        .options(joinedload(Assessment.questions))
        .filter(Assessment.id == assessment.id)
        .one()
    )


@router.get("/{assessment_id}", response_model=AssessmentOut)
def get_assessment(assessment_id: int, db: Session = Depends(get_db)) -> Assessment:
    assessment = (
        db.query(Assessment)
        .options(joinedload(Assessment.questions))
        .filter(Assessment.id == assessment_id)
        .first()
    )
    if not assessment:
        raise HTTPException(404, "Assessment not found")
    return assessment


@router.get("/{assessment_id}/questions/{index}", response_model=QuestionOut)
def get_question_by_index(assessment_id: int, index: int, db: Session = Depends(get_db)) -> Question:
    assessment = (
        db.query(Assessment)
        .options(joinedload(Assessment.questions))
        .filter(Assessment.id == assessment_id)
        .first()
    )
    if not assessment:
        raise HTTPException(404, "Assessment not found")
    questions = sorted(assessment.questions, key=lambda q: q.sort_order)
    if index < 0 or index >= len(questions):
        raise HTTPException(404, "Question index out of range")
    return questions[index]


@router.post("/questions/{question_id}/answer", response_model=EvaluationOut)
async def submit_answer(
    question_id: int,
    payload: AnswerSubmit,
    db: Session = Depends(get_db),
) -> EvaluationOut:
    question = db.get(Question, question_id)
    if not question:
        raise HTTPException(404, "Question not found")
    if not payload.answer_text.strip():
        raise HTTPException(400, "Answer text required")
    return await evaluate_answer(
        db,
        student_id=payload.student_id,
        question=question,
        answer_text=payload.answer_text.strip(),
        topic_id=question.assessment.topic_id if question.assessment else None,
    )


@router.post("/{assessment_id}/complete", response_model=AssessmentOut)
def complete_assessment(assessment_id: int, db: Session = Depends(get_db)) -> Assessment:
    try:
        assessment = finalize_assessment(db, assessment_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return (
        db.query(Assessment)
        .options(joinedload(Assessment.questions))
        .filter(Assessment.id == assessment.id)
        .one()
    )


@router.get("/student/{student_id}", response_model=list[AssessmentOut])
def list_student_assessments(student_id: int, db: Session = Depends(get_db)) -> list[Assessment]:
    return (
        db.query(Assessment)
        .options(joinedload(Assessment.questions))
        .filter(Assessment.student_id == student_id)
        .order_by(Assessment.created_at.desc())
        .limit(50)
        .all()
    )
