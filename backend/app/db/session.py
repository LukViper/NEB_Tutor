"""SQLAlchemy engine and session factory."""

from collections.abc import Generator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.config import get_settings


def normalize_database_url(url: str) -> str:
    """Render/Neon often provide postgres://; SQLAlchemy needs a dialect driver."""
    raw = (url or "").strip()
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://") and "+psycopg" not in raw and "+psycopg2" not in raw:
        raw = "postgresql+psycopg://" + raw[len("postgresql://") :]
    return raw


settings = get_settings()
DATABASE_URL = normalize_database_url(settings.database_url)
IS_SQLITE = DATABASE_URL.startswith("sqlite")

connect_args = (
    {"check_same_thread": False, "timeout": 60}
    if IS_SQLITE
    else {"connect_timeout": 30}
)
engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=not IS_SQLITE,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record) -> None:  # noqa: ARG001
    if IS_SQLITE:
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
    """Create all tables and apply lightweight column migrations."""
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _migrate_auth_columns()


def _migrate_auth_columns() -> None:
    """Add auth columns when upgrading older DBs (create_all does not alter)."""
    inspector = inspect(engine)
    if "students" not in inspector.get_table_names():
        return
    existing = {col["name"] for col in inspector.get_columns("students")}
    additions = [
        ("username", "VARCHAR(64)"),
        ("password_hash", "VARCHAR(255)"),
        ("auth_token", "VARCHAR(64)"),
    ]
    with engine.begin() as conn:
        for col, col_type in additions:
            if col in existing:
                continue
            conn.execute(text(f"ALTER TABLE students ADD COLUMN {col} {col_type}"))
        # Best-effort unique indexes (ignore if already present)
        if IS_SQLITE:
            for idx_sql in (
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_students_username ON students (username)",
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_students_auth_token ON students (auth_token)",
            ):
                conn.execute(text(idx_sql))
        else:
            for idx_name, col in (
                ("ix_students_username", "username"),
                ("ix_students_auth_token", "auth_token"),
            ):
                conn.execute(
                    text(
                        f"CREATE UNIQUE INDEX IF NOT EXISTS {idx_name} ON students ({col})"
                    )
                )
