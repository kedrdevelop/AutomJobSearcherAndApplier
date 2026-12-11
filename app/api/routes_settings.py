"""Application settings and API key management endpoints."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _mask_api_key(key: str) -> str:
    """Return a safe masked preview of an API key without exposing the secret."""
    clean = (key or "").strip()
    if not clean:
        return ""
    if len(clean) <= 10:
        return "*" * len(clean)
    return f"{clean[:6]}...{clean[-4:]}"


def _write_env_key(env_path: Path, key: str, value: str) -> None:
    """Persist or update a single KEY=VALUE line inside `.env`."""
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.is_file() else []
    updated_lines: list[str] = []
    replaced = False
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k, _ = stripped.split("=", 1)
            if k.strip() == key:
                updated_lines.append(f"{key}={value}")
                replaced = True
                continue
        updated_lines.append(line)
    if not replaced:
        updated_lines.append(f"{key}={value}")
    env_path.write_text("\n".join(updated_lines).rstrip() + "\n", encoding="utf-8")


def _active_api_key(request: Request) -> str:
    """Return the active Gemini API key from environment or settings."""
    settings = request.app.state.settings
    return (os.getenv("GOOGLE_API_KEY") or getattr(settings, "google_api_key", "") or "").strip()


@router.get("")
async def get_ui_settings(request: Request) -> dict[str, Any]:
    """Return persisted UI settings and masked API key status."""
    db = request.app.state.db
    active_key = _active_api_key(request)
    return {
        "settings": db.get_settings(),
        "api_key_configured": bool(active_key),
        "api_key_masked": _mask_api_key(active_key),
    }


@router.put("")
async def update_ui_settings(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    """Update persisted UI settings and optionally update `GOOGLE_API_KEY` in `.env`."""
    db = request.app.state.db
    app_settings = request.app.state.settings
    settings_data = payload.get("settings", payload)
    clean_settings = dict(settings_data) if isinstance(settings_data, dict) else {}

    raw_api_key = clean_settings.pop("google_api_key", None)
    if raw_api_key is None and isinstance(payload, dict):
        raw_api_key = payload.get("google_api_key")

    if isinstance(raw_api_key, str) and raw_api_key.strip():
        new_key = raw_api_key.strip()
        env_path = app_settings.env_path
        env_path.parent.mkdir(parents=True, exist_ok=True)
        _write_env_key(env_path, "GOOGLE_API_KEY", new_key)
        os.environ["GOOGLE_API_KEY"] = new_key
        app_settings.google_api_key = new_key

    updated = db.update_settings(clean_settings)
    active_key = _active_api_key(request)
    return {
        "settings": updated,
        "api_key_configured": bool(active_key),
        "api_key_masked": _mask_api_key(active_key),
    }
