"""SQLite backup and restore."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from app.config import get_settings


def _db_file() -> Path:
    settings = get_settings()
    url = settings.database_url
    if url.startswith("sqlite:///"):
        return Path(url.replace("sqlite:///", "", 1))
    raise ValueError("Backup currently supports SQLite only")


def create_backup() -> tuple[Path, int]:
    settings = get_settings()
    src = _db_file()
    if not src.exists():
        raise FileNotFoundError("Database file not found")
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    dest = settings.backup_path / f"neb_tutor_{stamp}.db"
    shutil.copy2(src, dest)
    # Also copy FAISS artifacts if present
    for path in (settings.faiss_index_file, settings.faiss_meta_file):
        if path.exists():
            shutil.copy2(path, settings.backup_path / f"{path.stem}_{stamp}{path.suffix}")
    return dest, dest.stat().st_size


def restore_backup(backup_path: Path) -> Path:
    settings = get_settings()
    if not backup_path.exists():
        raise FileNotFoundError("Backup not found")
    dest = _db_file()
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(backup_path, dest)
    return dest


def list_backups() -> list[Path]:
    settings = get_settings()
    return sorted(settings.backup_path.glob("neb_tutor_*.db"), reverse=True)
