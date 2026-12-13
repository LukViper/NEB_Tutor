"""User-state snapshot restore must keep logins even if topic FKs are stale."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base
from app.models import Student, Subject
from app.services.persistence import import_user_state


def test_restore_keeps_students_when_topic_progress_fks_are_stale():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection, _record) -> None:  # noqa: ARG001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    db.add(Subject(code="ENG", name_en="English", name_ne="अङ्ग्रेजी", sort_order=1))
    db.commit()
    db.close()

    payload = {
        "version": 1,
        "tables": {
            "students": [
                {
                    "id": 3,
                    "name": "Asha",
                    "username": "asha",
                    "password_hash": "x",
                    "preferred_language": "en",
                    "grade": "10",
                    "created_at": datetime.utcnow().isoformat(),
                    "updated_at": datetime.utcnow().isoformat(),
                }
            ],
            "topic_progress": [
                {
                    "id": 1,
                    "student_id": 3,
                    "topic_id": 9999,
                    "subject_id": 1,
                    "chapter_id": 88,
                    "status": "learning",
                    "understanding_score": 0,
                    "attempts": 1,
                    "created_at": datetime.utcnow().isoformat(),
                    "updated_at": datetime.utcnow().isoformat(),
                }
            ],
            "learning_sessions": [
                {
                    "id": 10,
                    "student_id": 3,
                    "subject_id": 1,
                    "chapter_id": 88,
                    "topic_id": 9999,
                    "teaching_phase": "understand",
                    "is_active": True,
                    "started_at": datetime.utcnow().isoformat(),
                    "last_interaction_at": datetime.utcnow().isoformat(),
                }
            ],
        },
    }
    count = import_user_state(engine, payload)
    assert count == 1
    db = Session()
    student = db.query(Student).filter(Student.username == "asha").one()
    assert student.id == 3
    db.close()
    engine.dispose()