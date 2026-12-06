from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Topic
from app.schemas.common import OCRConfirmRequest, OCRResult
from app.services.curriculum import save_upload
from app.services.evaluation import create_assessment, evaluate_answer
from app.services.ocr import extract_text_from_image
from app.services.tutor import handle_tutor_message

router = APIRouter(prefix="/ocr", tags=["ocr"])


@router.post("/extract", response_model=OCRResult)
async def ocr_extract(file: UploadFile = File(...)) -> OCRResult:
    content = await file.read()
    if not content:
        raise HTTPException(400, "Empty image")
    path = save_upload(file.filename or "scan.jpg", content)
    return extract_text_from_image(path)


@router.post("/confirm")
async def ocr_confirm(payload: OCRConfirmRequest, db: Session = Depends(get_db)) -> dict:
    text = payload.corrected_text.strip()
    if not text:
        raise HTTPException(400, "Corrected text required")

    looks_like_question = text.endswith("?") or text.lower().startswith(
        ("define", "explain", "what", "why", "describe", "state", "write", "differentiate")
    )

    if payload.action == "evaluate" and payload.topic_id and not looks_like_question:
        topic = db.get(Topic, payload.topic_id)
        if not topic:
            raise HTTPException(404, "Topic not found")
        assessment = await create_assessment(
            db, student_id=payload.student_id, topic_id=topic.id, title="OCR answer evaluation"
        )
        question = sorted(assessment.questions, key=lambda q: q.sort_order)[0]
        evaluation = await evaluate_answer(
            db,
            student_id=payload.student_id,
            question=question,
            answer_text=text,
            topic_id=topic.id,
        )
        return {"mode": "evaluate", "result": evaluation.model_dump()}

    tutor = await handle_tutor_message(
        db,
        student_id=payload.student_id,
        message=text,
        subject_id=payload.subject_id,
        topic_id=payload.topic_id,
    )
    return {"mode": "explain", "result": tutor.model_dump()}
