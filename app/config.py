"""Application configuration and directory layout (dev & PyInstaller standalone compatible)."""

from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import sys

from pydantic_settings import BaseSettings, SettingsConfigDict


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller standalone bundle."""
    return bool(getattr(sys, "frozen", False))


def resolve_bundle_dir() -> Path:
    """Directory holding bundled read-only assets (`app/web`, `examples`)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent.parent


def resolve_data_root() -> Path:
    """Directory holding writable user data (`data/`, `.env`, `logs/`)."""
    if is_frozen():
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "portable").exists() or (exe_dir / "data").is_dir():
            return exe_dir
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / "AutomJobSearcher"
        return Path.home() / ".automjobsearcher"
    return Path(__file__).resolve().parent.parent


BUNDLE_DIR = resolve_bundle_dir()
DATA_ROOT = resolve_data_root()
BASE_DIR = DATA_ROOT


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=DATA_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    google_api_key: str = ""
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    auto_open_browser: bool = True
    app_reload: bool = True
    log_level: str = "INFO"

    search_model: str = "gemini-3.5-flash-lite"

    bundle_dir: Path = BUNDLE_DIR
    base_dir: Path = DATA_ROOT
    data_dir: Path = DATA_ROOT / "data"
    cv_dir: Path = DATA_ROOT / "data" / "cv"
    log_dir: Path = DATA_ROOT / "logs"
    db_path: Path = DATA_ROOT / "data" / "jobs.db"
    csv_path: Path = DATA_ROOT / "data" / "applications.csv"
    profile_path: Path = DATA_ROOT / "data" / "profile.yaml"
    web_dir: Path = BUNDLE_DIR / "app" / "web"
    examples_dir: Path = BUNDLE_DIR / "examples"

    @property
    def env_path(self) -> Path:
        """Writable `.env` file path for persisting `GOOGLE_API_KEY`."""
        return self.base_dir / ".env"

    def ensure_data_dirs(self) -> None:
        """Create local runtime data directories if they do not exist."""
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.cv_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    settings = Settings()
    settings.ensure_data_dirs()
    return settings
