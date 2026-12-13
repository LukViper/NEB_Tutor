"""Persist student accounts/progress across ephemeral deploys via Vercel Blob.

Render free web services wipe local SQLite on every deploy/restart. When
BLOB_READ_WRITE_TOKEN is set, we snapshot user-related tables to private Blob
storage and restore them on boot if the local DB has no registered students.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import DateTime, MetaData, Table, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import get_settings

logger = logging.getLogger(__name__)

# Curriculum/FAISS tables are rebuilt from bundled CDC PDFs — do not snapshot them.
USER_TABLES = (
    "students",
    "topic_progress",
    "learning_sessions",
    "conversation_messages",
    "assessments",
    "questions",
    "student_answers",
    "evaluation_results",
    "mistake_records",
    "model_configurations",
)

_BLOB_API = "https://vercel.com/api/blob"
_API_VERSION = "13"  # must match @vercel/blob BLOB_API_VERSION
_lock = threading.Lock()
_last_saved_at = 0.0
_min_save_interval_s = 20.0


def _json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def persistence_enabled() -> bool:
    settings = get_settings()
    token = (settings.blob_read_write_token or "").strip()
    # Only needed while the app DB is ephemeral SQLite.
    return bool(token) and settings.database_url.strip().lower().startswith("sqlite")


def _pathname() -> str:
    path = (get_settings().persist_blob_path or "neb-tutor/user-state.json").strip()
    return path.lstrip("/")


def _auth_headers(*, for_put: bool = False) -> dict[str, str]:
    token = get_settings().blob_read_write_token.strip()
    store_id = _store_id_from_token(token) or get_settings().blob_store_id.replace("store_", "")
    headers = {
        "Authorization": f"Bearer {token}",
        "x-api-version": _API_VERSION,
        "x-vercel-blob-store-id": store_id,
    }
    if for_put:
        headers.update(
            {
                "x-vercel-blob-access": "private",
                "x-allow-overwrite": "1",
                "x-add-random-suffix": "0",
                "x-content-type": "application/json",
                "x-api-blob-request-id": f"{store_id}:{int(time.time() * 1000)}",
                "x-api-blob-request-attempt": "0",
            }
        )
    return headers


def export_user_state(engine: Engine) -> dict[str, Any]:
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    meta = MetaData()
    tables: dict[str, list[dict[str, Any]]] = {}
    with engine.connect() as conn:
        for name in USER_TABLES:
            if name not in existing:
                continue
            table = Table(name, meta, autoload_with=engine)
            rows = [dict(row) for row in conn.execute(table.select()).mappings().all()]
            tables[name] = rows
    return {
        "version": 1,
        "exported_at": datetime.utcnow().isoformat() + "Z",
        "tables": tables,
    }


def _registered_student_count(engine: Engine) -> int:
    inspector = inspect(engine)
    if "students" not in inspector.get_table_names():
        return 0
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT COUNT(*) FROM students "
                "WHERE username IS NOT NULL AND TRIM(username) != ''"
            )
        ).scalar()
        return int(row or 0)


def _coerce_row_types(table: Table, row: dict[str, Any]) -> dict[str, Any]:
    """Convert JSON ISO timestamps back to datetime for SQLAlchemy inserts."""
    out = dict(row)
    for col in table.columns:
        if col.name not in out or out[col.name] is None:
            continue
        if isinstance(col.type, DateTime) and isinstance(out[col.name], str):
            raw = out[col.name].rstrip("Z")
            try:
                out[col.name] = datetime.fromisoformat(raw)
            except ValueError:
                pass
    return out


def _id_set(conn, table_name: str, existing: set[str]) -> set[int]:
    if table_name not in existing:
        return set()
    rows = conn.execute(text(f"SELECT id FROM {table_name}")).scalars().all()
    return {int(v) for v in rows if v is not None}


def _sanitize_user_row(
    name: str,
    row: dict[str, Any],
    *,
    student_ids: set[int],
    topic_ids: set[int],
    chapter_ids: set[int],
    subject_ids: set[int],
    session_ids: set[int],
    assessment_ids: set[int],
    question_ids: set[int],
    answer_ids: set[int],
) -> dict[str, Any] | None:
    """Drop or null curriculum FKs that no longer exist after a textbook re-import."""
    out = dict(row)
    sid = out.get("student_id")
    if sid is not None and int(sid) not in student_ids and name != "students":
        return None

    if name == "topic_progress":
        tid = out.get("topic_id")
        if tid is None or int(tid) not in topic_ids:
            return None
    if name == "conversation_messages":
        sess = out.get("session_id")
        if sess is None or int(sess) not in session_ids:
            return None
    if name == "questions":
        aid = out.get("assessment_id")
        if aid is None or int(aid) not in assessment_ids:
            return None
    if name == "student_answers":
        qid = out.get("question_id")
        if qid is None or int(qid) not in question_ids:
            return None
    if name == "evaluation_results":
        ans = out.get("answer_id")
        if ans is None or int(ans) not in answer_ids:
            return None

    nullable_fks = {
        "subject_id": subject_ids,
        "chapter_id": chapter_ids,
        "topic_id": topic_ids,
    }
    if name != "topic_progress":
        for col, valid in nullable_fks.items():
            if col in out and out[col] is not None and int(out[col]) not in valid:
                out[col] = None
    else:
        for col, valid in (("subject_id", subject_ids), ("chapter_id", chapter_ids)):
            if col in out and out[col] is not None and int(out[col]) not in valid:
                out[col] = None
    return out


def import_user_state(engine: Engine, payload: dict[str, Any]) -> int:
    """Restore snapshot. Students are imported even if progress FKs no longer match."""
    tables_data = payload.get("tables") or {}
    if not isinstance(tables_data, dict):
        return 0
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    meta = MetaData()
    imported_students = 0

    with engine.begin() as conn:
        for name in reversed(USER_TABLES):
            if name in existing:
                conn.execute(text(f"DELETE FROM {name}"))

        student_ids: set[int] = set()
        topic_ids = _id_set(conn, "topics", existing)
        chapter_ids = _id_set(conn, "chapters", existing)
        subject_ids = _id_set(conn, "subjects", existing)
        session_ids: set[int] = set()
        assessment_ids: set[int] = set()
        question_ids: set[int] = set()
        answer_ids: set[int] = set()

        for name in USER_TABLES:
            rows = tables_data.get(name) or []
            if name not in existing or not rows:
                continue
            table = Table(name, meta, autoload_with=engine)
            cols = {c.name for c in table.columns}
            prepared: list[dict[str, Any]] = []
            for row in rows:
                coerced = _coerce_row_types(table, {k: v for k, v in row.items() if k in cols})
                if name == "students":
                    prepared.append(coerced)
                    continue
                cleaned = _sanitize_user_row(
                    name,
                    coerced,
                    student_ids=student_ids,
                    topic_ids=topic_ids,
                    chapter_ids=chapter_ids,
                    subject_ids=subject_ids,
                    session_ids=session_ids,
                    assessment_ids=assessment_ids,
                    question_ids=question_ids,
                    answer_ids=answer_ids,
                )
                if cleaned:
                    prepared.append(cleaned)
            if not prepared:
                logger.info("Skipped restoring %s (no rows matched current curriculum FKs)", name)
                continue
            nested = conn.begin_nested()
            try:
                conn.execute(table.insert(), prepared)
                nested.commit()
            except Exception:  # noqa: BLE001
                nested.rollback()
                logger.exception("Failed restoring table %s (%s rows); continuing", name, len(prepared))
                continue
            if name == "students":
                imported_students = len(prepared)
                student_ids = {
                    int(r["id"]) for r in prepared if r.get("id") is not None
                }
            elif name == "learning_sessions":
                session_ids = {int(r["id"]) for r in prepared if r.get("id") is not None}
            elif name == "assessments":
                assessment_ids = {int(r["id"]) for r in prepared if r.get("id") is not None}
            elif name == "questions":
                question_ids = {int(r["id"]) for r in prepared if r.get("id") is not None}
            elif name == "student_answers":
                answer_ids = {int(r["id"]) for r in prepared if r.get("id") is not None}

        if engine.dialect.name == "sqlite":
            for name in USER_TABLES:
                if name not in existing:
                    continue
                max_id = conn.execute(text(f"SELECT MAX(id) FROM {name}")).scalar()
                if max_id is None:
                    continue
                try:
                    conn.execute(
                        text("DELETE FROM sqlite_sequence WHERE name = :n"),
                        {"n": name},
                    )
                    conn.execute(
                        text("INSERT INTO sqlite_sequence(name, seq) VALUES (:n, :s)"),
                        {"n": name, "s": int(max_id)},
                    )
                except Exception:  # noqa: BLE001
                    pass
    return imported_students


def _store_id_from_token(token: str) -> str:
    # Tokens look like: vercel_blob_rw_NL02Gltx0CjQZH0G_…
    parts = (token or "").split("_")
    if len(parts) >= 4 and parts[0] == "vercel" and parts[1] == "blob":
        return parts[3]
    configured = (get_settings().blob_store_id or "").strip()
    return configured.replace("store_", "")


def _private_blob_url(pathname: str) -> str:
    store = _store_id_from_token(get_settings().blob_read_write_token.strip()).lower()
    return f"https://{store}.private.blob.vercel-storage.com/{pathname}"


def _download_snapshot() -> dict[str, Any] | None:
    pathname = _pathname()
    try:
        with httpx.Client(timeout=60.0) as client:
            res = client.get(
                _private_blob_url(pathname),
                headers=_auth_headers(),
                follow_redirects=True,
            )
            if res.status_code == 404:
                return None
            res.raise_for_status()
            return res.json()
    except Exception:  # noqa: BLE001
        logger.exception("Failed to download user-state blob (%s)", pathname)
        return None


def _upload_snapshot(payload: dict[str, Any]) -> bool:
    pathname = _pathname()
    body = json.dumps(payload, default=_json_default).encode("utf-8")
    try:
        with httpx.Client(timeout=90.0) as client:
            res = client.put(
                f"{_BLOB_API}/",
                params={"pathname": pathname},
                headers=_auth_headers(for_put=True),
                content=body,
            )
            res.raise_for_status()
        logger.info("Persisted user state to Blob (%s, %s bytes)", pathname, len(body))
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Failed to upload user-state blob (%s)", pathname)
        return False


def restore_user_state_if_needed(engine: Engine) -> bool:
    if not persistence_enabled():
        return False
    if _registered_student_count(engine) > 0:
        logger.info("Local DB already has registered students; skip Blob restore")
        return False
    payload = _download_snapshot()
    if not payload or not payload.get("tables"):
        logger.info("No remote user-state snapshot found")
        return False
    try:
        count = import_user_state(engine, payload)
        logger.info("Restored %s student row(s) from Blob snapshot", count)
        return count > 0
    except Exception:  # noqa: BLE001
        logger.exception("Failed to import user-state snapshot")
        return False


def save_user_state(engine: Engine, *, force: bool = False) -> bool:
    if not persistence_enabled():
        return False
    global _last_saved_at
    now = time.monotonic()
    with _lock:
        if not force and (now - _last_saved_at) < _min_save_interval_s:
            return False
        local_count = _registered_student_count(engine)
        if local_count <= 0:
            return False
        payload = export_user_state(engine)
        ok = _upload_snapshot(payload)
        if ok:
            _last_saved_at = time.monotonic()
        return ok


def schedule_save_user_state(engine: Engine) -> None:
    """Fire-and-forget save so request handlers stay fast."""
    if not persistence_enabled():
        return

    def _run() -> None:
        try:
            save_user_state(engine, force=False)
        except Exception:  # noqa: BLE001
            logger.exception("Background user-state save failed")

    threading.Thread(target=_run, daemon=True, name="persist-user-state").start()


def save_user_state_from_session(db: Session, *, force: bool = False) -> None:
    bind = db.get_bind()
    if bind is None:
        return
    if force:
        save_user_state(bind, force=True)
    else:
        schedule_save_user_state(bind)
