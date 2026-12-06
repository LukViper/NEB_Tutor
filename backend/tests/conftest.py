"""Pytest fixtures with isolated temp database and FAISS paths."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

TEST_ROOT = Path(__file__).resolve().parent / "_tmp"
TEST_ROOT.mkdir(exist_ok=True)
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_ROOT / 'test.db'}"
os.environ["FAISS_INDEX_PATH"] = str(TEST_ROOT / "faiss" / "index.bin")
os.environ["FAISS_META_PATH"] = str(TEST_ROOT / "faiss" / "meta.json")
os.environ["UPLOAD_DIR"] = str(TEST_ROOT / "uploads")
os.environ["BACKUP_DIR"] = str(TEST_ROOT / "backups")
os.environ["EMBEDDING_MODEL"] = "hash-fallback"

from app.config import get_settings

get_settings.cache_clear()

from app.db.session import Base, get_db
from app.main import create_app
from app.services.curriculum import seed_sample_curriculum
from app.services.embeddings import get_vector_store
from app.services.progress import ensure_default_student
import app.services.embeddings as emb_mod


@pytest.fixture()
def db_session():
    get_settings.cache_clear()
    emb_mod._model = None
    emb_mod._store = None

    settings = get_settings()
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.backup_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.faiss_index_path).parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(
        settings.database_url,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()

    store = get_vector_store()
    store.clear()
    emb_mod._store = None
    emb_mod._model = None

    ensure_default_student(session)
    seed_sample_curriculum(session, force_reindex=True)
    assert get_vector_store().meta, "sample curriculum failed to populate vector store"
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()
        emb_mod._store = None
        emb_mod._model = None


@pytest.fixture()
def client(db_session):
    app = create_app()

    # Bypass lifespan DB init — fixture already seeded
    app.router.lifespan_context = _noop_lifespan

    def _override():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


from contextlib import asynccontextmanager


@asynccontextmanager
async def _noop_lifespan(_app):
    yield
