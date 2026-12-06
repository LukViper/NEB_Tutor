"""NEB Grade 10 AI Tutor — FastAPI entrypoint."""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routers import (
    assessment_routes,
    curriculum_routes,
    ocr_routes,
    progress_routes,
    students,
    system_routes,
    tutor_routes,
)
from app.config import get_settings
from app.db.session import SessionLocal, init_db
from app.models import CurriculumDocument
from app.services.curriculum import import_official_grade10_from_disk, seed_sample_curriculum
from app.services.progress import ensure_default_student

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("neb_tutor")


def _import_official_books_background() -> None:
    db = SessionLocal()
    try:
        has_official = (
            db.query(CurriculumDocument)
            .filter(CurriculumDocument.is_sample.is_(False))
            .first()
            is not None
        )
        if has_official:
            logger.info("Official CDC textbooks already present; skip background import")
            return
        logger.info("Importing bundled CDC Grade 10 PDFs in background…")
        result = import_official_grade10_from_disk(db)
        logger.info("Official textbook import finished: %s", result)
    except Exception:  # noqa: BLE001
        logger.exception("Background official textbook import failed")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    settings.upload_path
    settings.backup_path
    settings.faiss_index_file
    init_db()
    db = SessionLocal()
    try:
        ensure_default_student(db, settings.default_student_name, settings.default_language)
        seed_sample_curriculum(db)
        logger.info("Database ready; sample curriculum seeded if needed")
    finally:
        db.close()
    threading.Thread(target=_import_official_books_background, daemon=True, name="cdc-import").start()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(system_routes.router, prefix="/api")
    app.include_router(students.router, prefix="/api")
    app.include_router(curriculum_routes.router, prefix="/api")
    app.include_router(tutor_routes.router, prefix="/api")
    app.include_router(assessment_routes.router, prefix="/api")
    app.include_router(progress_routes.router, prefix="/api")
    app.include_router(ocr_routes.router, prefix="/api")

    @app.get("/")
    def root():
        return {"status": "ok", "service": settings.app_name}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    s = get_settings()
    uvicorn.run("app.main:app", host=s.host, port=s.port, reload=s.debug)
