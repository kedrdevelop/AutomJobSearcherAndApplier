"""Application settings API endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
async def get_ui_settings(request: Request) -> dict[str, Any]:
    """Return persisted UI settings."""
    db = request.app.state.db
    return {"settings": db.get_settings()}


@router.put("")
async def update_ui_settings(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    """Update persisted UI settings (models, queries, auto_submit, scheduler)."""
    db = request.app.state.db
    settings_data = payload.get("settings", payload)
    updated = db.update_settings(settings_data if isinstance(settings_data, dict) else {})
    return {"settings": updated}
