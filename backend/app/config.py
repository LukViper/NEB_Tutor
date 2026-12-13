"""Application configuration via environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "NEB Grade 10 AI Tutor"
    debug: bool = True
    host: str = "0.0.0.0"
    port: int = 8000

    database_url: str = "sqlite:///./data/neb_tutor.db"

    # Optional: snapshot student accounts to Vercel Blob (survives Render free redeploys).
    blob_read_write_token: str = ""
    blob_store_id: str = ""
    persist_blob_path: str = "neb-tutor/user-state.json"

    # App / APK marketing version (keep in sync with repo VERSION + website).
    app_version: str = "1.0.5"
    landing_page_url: str = "https://neb-tutor.vercel.app"
    app_update_notes: str = "Revision notes on each topic: key points, formulas, and question-bank Q&A."

    # NVIDIA Nemotron (OpenAI-compatible NIM on build.nvidia.com)
    nvidia_api_key: str = ""
    inference_base_url: str = "https://integrate.api.nvidia.com/v1"
    inference_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    inference_timeout_seconds: int = 120

    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    faiss_index_path: str = "./data/faiss/index.bin"
    faiss_meta_path: str = "./data/faiss/meta.json"

    upload_dir: str = "./data/uploads"
    backup_dir: str = "./data/backups"

    retrieval_top_k: int = 5
    retrieval_min_score: float = 0.25
    chunk_size: int = 500
    chunk_overlap: int = 80

    tesseract_cmd: str = ""
    ocr_lang: str = "eng+nep"

    default_student_name: str = "Student"
    default_language: str = "en"

    # Protect /admin and /api/admin/* (HTTP Basic). Empty = open (local/dev only).
    admin_password: str = ""
    admin_username: str = "admin"

    # Shared AI response cache (Redis). Without REDIS_URL the API still works; cache is skipped.
    redis_url: str = ""
    redis_socket_timeout_seconds: float = 5.0
    ai_cache_enabled: bool = True
    ai_cache_version: str = "1"
    ai_cache_curriculum_version: str = "neb-g10-cdc-2082"
    ai_cache_default_ttl: int = 2_592_000  # 30 days
    ai_cache_ttl_practice_questions: int = 604_800  # 7 days
    ai_cache_lock_ttl: int = 120
    ai_cache_wait_timeout: float = 120.0

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def backup_path(self) -> Path:
        path = Path(self.backup_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def faiss_index_file(self) -> Path:
        path = Path(self.faiss_index_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def faiss_meta_file(self) -> Path:
        path = Path(self.faiss_meta_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path


@lru_cache
def get_settings() -> Settings:
    return Settings()
