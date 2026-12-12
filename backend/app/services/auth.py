"""Student authentication helpers (password hashing + session tokens)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import Student

_ITERATIONS = 120_000
_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _ITERATIONS,
    ).hex()
    return f"pbkdf2_sha256${_ITERATIONS}${salt}${digest}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not password:
        return False
    try:
        algo, iterations_s, salt, digest = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iterations_s)
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        iterations,
    ).hex()
    return hmac.compare_digest(check, digest)


def issue_token() -> str:
    return secrets.token_hex(32)


def normalize_username(username: str) -> str:
    return username.strip().lower()


def student_public(student: Student) -> dict[str, Any]:
    return {
        "id": student.id,
        "name": student.name,
        "username": student.username,
        "preferred_language": student.preferred_language,
        "grade": student.grade,
        "learning_preferences": student.learning_preferences,
        "created_at": student.created_at.isoformat() if student.created_at else None,
    }


def get_student_by_token(db: Session, token: str | None) -> Student | None:
    if not token:
        return None
    return db.query(Student).filter(Student.auth_token == token).one_or_none()


def require_student(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Student:
    token = credentials.credentials if credentials else None
    student = get_student_by_token(db, token)
    if not student:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Login required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return student


def optional_student(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Student | None:
    token = credentials.credentials if credentials else None
    return get_student_by_token(db, token)
