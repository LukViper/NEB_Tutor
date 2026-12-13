from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_db
from app.schemas.common import AIStatus, BackupOut
from app.services.backup import create_backup, list_backups, restore_backup
from app.services.inference import get_inference
from app.services.rag import retrieve_passages, to_source_refs

router = APIRouter(tags=["system"])


class RetrieveRequest(BaseModel):
    query: str
    subject_id: int | None = None
    chapter_id: int | None = None
    topic_id: int | None = None
    top_k: int = 5


class RestoreRequest(BaseModel):
    backup_path: str


def _landing_download_url(base: str) -> str:
    landing = (base or "").strip().rstrip("/")
    if not landing:
        landing = "https://neb-tutor.vercel.app"
    if "#download" in landing:
        return landing
    return f"{landing}/#download"


@router.get("/app-update")
async def app_update() -> dict:
    """Latest store/APK version and landing page for in-app update prompts."""
    settings = get_settings()
    return {
        "latest_version": settings.app_version,
        "landing_url": _landing_download_url(settings.landing_page_url),
        "notes": settings.app_update_notes or None,
    }


@router.get("/health")
async def health() -> dict:
    from app.services.ai_cache import cache_health

    settings = get_settings()
    cache = await cache_health()
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
        "ai_cache": {
            "enabled": cache.get("enabled"),
            "redis_configured": cache.get("redis_configured"),
            "available": cache.get("available"),
        },
    }


@router.get("/ai/status", response_model=AIStatus)
async def ai_status() -> AIStatus:
    return await get_inference().status()


@router.post("/retrieve")
def retrieve(payload: RetrieveRequest) -> dict:
    passages = retrieve_passages(
        payload.query,
        subject_id=payload.subject_id,
        chapter_id=payload.chapter_id,
        topic_id=payload.topic_id,
        top_k=payload.top_k,
    )
    return {
        "count": len(passages),
        "sources": [s.model_dump() for s in to_source_refs(passages)],
        "passages": passages,
    }


@router.post("/backup", response_model=BackupOut)
def backup(db: Session = Depends(get_db)) -> BackupOut:  # noqa: ARG001
    try:
        path, size = create_backup()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(500, str(exc)) from exc
    return BackupOut(backup_path=str(path), created_at=datetime.utcnow(), size_bytes=size)


@router.get("/backups", response_model=list[BackupOut])
def backups() -> list[BackupOut]:
    items = []
    for path in list_backups():
        items.append(
            BackupOut(
                backup_path=str(path),
                created_at=datetime.utcfromtimestamp(path.stat().st_mtime),
                size_bytes=path.stat().st_size,
            )
        )
    return items


@router.post("/restore")
def restore(payload: RestoreRequest) -> dict:
    try:
        dest = restore_backup(Path(payload.backup_path))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "database_path": str(dest), "note": "Restart the API process after restore."}
