"""Profile and CV PDF management API endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel

router = APIRouter(prefix="/api/profile", tags=["profile"])


class CvMetadataPayload(BaseModel):
    """Editable metadata helping agents choose the best CV per vacancy."""

    label: str | None = None
    language: str | None = None
    target_roles: list[str] | None = None
    notes: str | None = None


@router.get("")
async def get_profile(request: Request) -> dict[str, Any]:
    """Return the user's current `profile.yaml` data and active CV metadata."""
    store = request.app.state.profile_store
    return {
        "profile": store.load_profile(),
        "cvs": store.list_cvs(),
    }


@router.put("")
async def update_profile(request: Request, payload: dict[str, Any]) -> dict[str, Any]:
    """Persist updated profile fields from the MD3 Profile & CV editor."""
    store = request.app.state.profile_store
    profile_data = payload.get("profile", payload)
    if not isinstance(profile_data, dict):
        raise HTTPException(status_code=400, detail="Profile payload must be a JSON object.")
    saved = store.save_profile(profile_data)
    return {"profile": saved, "cvs": store.list_cvs()}


@router.get("/cv")
async def list_cvs(request: Request) -> dict[str, Any]:
    """List uploaded CV PDF files."""
    store = request.app.state.profile_store
    return {"cvs": store.list_cvs()}


@router.post("/cv")
async def upload_cv(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    """Upload a CV PDF file into `data/cv/`."""
    store = request.app.state.profile_store
    content = await file.read()
    try:
        saved = store.save_cv(file.filename or "resume.pdf", content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"uploaded": saved, "cvs": store.list_cvs()}


@router.patch("/cv/{filename}")
async def update_cv_metadata(
    request: Request,
    filename: str,
    payload: CvMetadataPayload,
) -> dict[str, Any]:
    """Update label, language, target roles, or notes for a stored CV PDF."""
    store = request.app.state.profile_store
    updated = store.update_cv_metadata(
        filename=filename,
        label=payload.label,
        language=payload.language,
        target_roles=payload.target_roles,
        notes=payload.notes,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="CV file not found.")
    return {"cv": updated, "cvs": store.list_cvs()}


@router.delete("/cv/{filename}")
async def delete_cv(request: Request, filename: str) -> dict[str, Any]:
    """Delete a stored CV PDF by filename."""
    store = request.app.state.profile_store
    if not store.delete_cv(filename):
        raise HTTPException(status_code=404, detail="CV file not found.")
    return {"deleted": filename, "cvs": store.list_cvs()}
