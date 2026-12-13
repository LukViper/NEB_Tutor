"""Register / login / logout for Grade 10 students."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Student
from app.schemas.common import StudentOut
from app.services.auth import (
    hash_password,
    issue_token,
    normalize_username,
    require_student,
    student_public,
    verify_password,
)
from app.services.persistence import save_user_state_from_session

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=128)
    preferred_language: str = "en"
    grade: str = "10"


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class AuthResponse(BaseModel):
    token: str
    student: dict


@router.post("/register", response_model=AuthResponse)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    username = normalize_username(payload.username)
    if " " in username or not username.replace("_", "").replace(".", "").isalnum():
        raise HTTPException(400, "Username may only use letters, numbers, . and _")
    existing = db.query(Student).filter(Student.username == username).one_or_none()
    if existing:
        raise HTTPException(409, "Username already taken")

    student = Student(
        name=payload.name.strip(),
        username=username,
        password_hash=hash_password(payload.password),
        auth_token=issue_token(),
        preferred_language=payload.preferred_language or "en",
        grade=payload.grade or "10",
    )
    db.add(student)
    db.commit()
    db.refresh(student)
    save_user_state_from_session(db, force=True)
    assert student.auth_token is not None
    return AuthResponse(token=student.auth_token, student=student_public(student))


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    username = normalize_username(payload.username)
    student = db.query(Student).filter(Student.username == username).one_or_none()
    if not student or not verify_password(payload.password, student.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")

    student.auth_token = issue_token()
    db.commit()
    db.refresh(student)
    save_user_state_from_session(db, force=True)
    assert student.auth_token is not None
    return AuthResponse(token=student.auth_token, student=student_public(student))


@router.post("/logout")
def logout(
    student: Student = Depends(require_student),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    student.auth_token = None
    db.commit()
    save_user_state_from_session(db, force=True)
    return {"status": "ok"}


@router.get("/me")
def me(student: Student = Depends(require_student)) -> dict:
    return student_public(student)


@router.get("/me/full", response_model=StudentOut)
def me_full(student: Student = Depends(require_student)) -> Student:
    return student
