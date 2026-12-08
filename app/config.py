"""Application configuration and directory layout."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    google_api_key: str = ""
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    auto_open_browser: bool = True
    app_reload: bool = True
    log_level: str = "INFO"

    scout_model: str = "gemini-3.5-flash-lite"
    evaluator_model: str = "gemini-3.5-flash-lite"
    writer_model: str = "gemini-3.8-flash"
    applier_model: str = "gemini-3.5-flash-lite"

    base_dir: Path = BASE_DIR
    data_dir: Path = BASE_DIR / "data"
    cv_dir: Path = BASE_DIR / "data" / "cv"
    browser_profile_dir: Path = BASE_DIR / "data" / "browser_profile"
    db_path: Path = BASE_DIR / "data" / "jobs.db"
    csv_path: Path = BASE_DIR / "data" / "applications.csv"
    profile_path: Path = BASE_DIR / "data" / "profile.yaml"
    templates_dir: Path = BASE_DIR / "app" / "templates"
    web_dir: Path = BASE_DIR / "app" / "web"
    examples_dir: Path = BASE_DIR / "examples"

    def ensure_data_dirs(self) -> None:
        """Create local runtime data directories if they do not exist."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.cv_dir.mkdir(parents=True, exist_ok=True)
        self.browser_profile_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    settings = Settings()
    settings.ensure_data_dirs()
    return settings
