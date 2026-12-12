"""SQLAlchemy engine and session factory."""

from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.config import get_settings

settings = get_settings()

connect_args = (
    {"check_same_thread": False, "timeout": 60}
    if settings.database_url.startswith("sqlite")
    else {}
)
engine = create_engine(settings.database_url, connect_args=connect_args)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record) -> None:  # noqa: ARG001
    if settings.database_url.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=60000")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all tables and apply lightweight SQLite column migrations."""
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _migrate_sqlite_columns()


def _migrate_sqlite_columns() -> None:
    """Add auth columns to existing SQLite DBs (create_all does not alter)."""
    if not settings.database_url.startswith("sqlite"):
        return
    statements = [
        "ALTER TABLE students ADD COLUMN username VARCHAR(64)",
        "ALTER TABLE students ADD COLUMN password_hash VARCHAR(255)",
        "ALTER TABLE students ADD COLUMN auth_token VARCHAR(64)",
    ]
    with engine.begin() as conn:
        existing = {
            row[1]
            for row in conn.exec_driver_sql("PRAGMA table_info(students)").fetchall()
        }
        for sql in statements:
            col = sql.rsplit(" ADD COLUMN ", 1)[-1].split(" ", 1)[0]
            if col not in existing:
                conn.exec_driver_sql(sql)
        # Best-effort unique indexes (ignore if already present)
        for idx_sql in (
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_students_username ON students (username)",
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_students_auth_token ON students (auth_token)",
        ):
            conn.exec_driver_sql(idx_sql)
