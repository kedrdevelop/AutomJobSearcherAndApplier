"""SQLite job sources CRUD endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

router = APIRouter(prefix="/api/sources", tags=["sources"])


class SourceCreatePayload(BaseModel):
    """Payload to create or update a job source URL."""

    name: str
    url: str
    source_type: str = "career_page"
    enabled: bool = True
    notes: str = ""


class SourceUpdatePayload(BaseModel):
    """Partial update payload for an existing job source."""

    name: str | None = None
    url: str | None = None
    source_type: str | None = None
    enabled: bool | None = None
    notes: str | None = None


@router.get("")
async def list_sources(request: Request) -> dict[str, Any]:
    """List all job sources stored in SQLite."""
    db = request.app.state.db
    return {"sources": db.list_sources()}


@router.post("")
async def add_source(request: Request, payload: SourceCreatePayload) -> dict[str, Any]:
    """Add or update a career page / job board source."""
    db = request.app.state.db
    try:
        source = db.add_source(
            name=payload.name,
            url=payload.url,
            source_type=payload.source_type,
            enabled=payload.enabled,
            discovered_by="user",
            notes=payload.notes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"source": source}


@router.patch("/{source_id}")
async def update_source(
    request: Request,
    source_id: int,
    payload: SourceUpdatePayload,
) -> dict[str, Any]:
    """Update a source's enabled flag, label, or notes."""
    db = request.app.state.db
    updated = db.update_source(source_id, payload.model_dump(exclude_none=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Source not found.")
    return {"source": updated}


@router.delete("/{source_id}")
async def delete_source(request: Request, source_id: int) -> dict[str, Any]:
    """Remove a source from SQLite."""
    db = request.app.state.db
    if not db.delete_source(source_id):
        raise HTTPException(status_code=404, detail="Source not found.")
    return {"deleted": source_id}


@router.post("/import-examples")
async def import_example_sources(request: Request) -> dict[str, Any]:
    """Import starter example sources from `examples/sources.example.json`."""
    db = request.app.state.db
    settings = request.app.state.settings
    example_file = settings.examples_dir / "sources.example.json"
    if not example_file.exists():
        raise HTTPException(status_code=404, detail="Example sources file not found.")
    imported = db.import_sources_from_json(example_file)
    return {"imported": imported, "sources": db.list_sources()}
