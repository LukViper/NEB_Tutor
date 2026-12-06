from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Student
from app.schemas.common import StudentCreate, StudentOut
from app.services.progress import ensure_default_student

router = APIRouter(prefix="/students", tags=["students"])


@router.get("", response_model=list[StudentOut])
def list_students(db: Session = Depends(get_db)) -> list[Student]:
    return db.query(Student).order_by(Student.id).all()


@router.post("", response_model=StudentOut)
def create_student(payload: StudentCreate, db: Session = Depends(get_db)) -> Student:
    student = Student(
        name=payload.name,
        preferred_language=payload.preferred_language,
        grade=payload.grade,
        learning_preferences=payload.learning_preferences,
    )
    db.add(student)
    db.commit()
    db.refresh(student)
    return student


@router.get("/default", response_model=StudentOut)
def get_default_student(db: Session = Depends(get_db)) -> Student:
    return ensure_default_student(db)


@router.get("/{student_id}", response_model=StudentOut)
def get_student(student_id: int, db: Session = Depends(get_db)) -> Student:
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(404, "Student not found")
    return student


@router.patch("/{student_id}", response_model=StudentOut)
def update_student(student_id: int, payload: StudentCreate, db: Session = Depends(get_db)) -> Student:
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(404, "Student not found")
    student.name = payload.name
    student.preferred_language = payload.preferred_language
    student.grade = payload.grade
    student.learning_preferences = payload.learning_preferences
    db.commit()
    db.refresh(student)
    return student
