from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Student, TopicProgress
from app.schemas.common import DashboardOut, ProgressOut, ProgressUpdate
from app.services.progress import build_dashboard, ensure_default_student, get_progress_for_student

router = APIRouter(tags=["progress"])


@router.get("/dashboard/{student_id}", response_model=DashboardOut)
async def dashboard(student_id: int, db: Session = Depends(get_db)) -> DashboardOut:
    if not db.get(Student, student_id):
        raise HTTPException(404, "Student not found")
    return await build_dashboard(db, student_id)


@router.get("/dashboard", response_model=DashboardOut)
async def dashboard_default(db: Session = Depends(get_db)) -> DashboardOut:
    student = ensure_default_student(db)
    return await build_dashboard(db, student.id)


@router.get("/progress/{student_id}", response_model=list[ProgressOut])
def progress(student_id: int, db: Session = Depends(get_db)) -> list[TopicProgress]:
    if not db.get(Student, student_id):
        raise HTTPException(404, "Student not found")
    return get_progress_for_student(db, student_id)


@router.patch("/progress/{progress_id}", response_model=ProgressOut)
def update_progress(progress_id: int, payload: ProgressUpdate, db: Session = Depends(get_db)) -> TopicProgress:
    row = db.get(TopicProgress, progress_id)
    if not row:
        raise HTTPException(404, "Progress not found")
    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(row, k, v)
    db.commit()
    db.refresh(row)
    return row
