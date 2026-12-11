"""Jobs CRUD and CSV export endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class JobCreatePayload(BaseModel):
    """Payload to manually add a job URL from the UI."""

    url: str
    title: str
    company: str = ""
    location: str = ""
    language: str = ""
    description: str = ""


class JobUpdatePayload(BaseModel):
    """Editable job fields from the UI."""

    status: str | None = None
    url: str | None = None
    title: str | None = None
    company: str | None = None
    location: str | None = None
    language: str | None = None
    fit_reason: str | None = None
    posted_at: str | None = None
    needs_cover_letter: bool | None = None
    selected_cv_filename: str | None = None
    cover_letter_text: str | None = None
    short_message: str | None = None
    notes: str | None = None


class JobBulkIdsPayload(BaseModel):
    """Payload holding one or more selected job IDs for batch actions."""

    job_ids: list[int]


class JobBulkUpdatePayload(BaseModel):
    """Batch update fields applied to all selected job IDs."""

    job_ids: list[int]
    status: str | None = None
    needs_cover_letter: bool | None = None
    selected_cv_filename: str | None = None


@router.get("")
async def list_jobs(
    request: Request,
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return jobs list and aggregate status counts."""
    db = request.app.state.db
    return {
        "jobs": db.list_jobs(status=status),
        "counts": db.get_status_counts(),
    }


@router.post("")
async def create_job(request: Request, payload: JobCreatePayload) -> dict[str, Any]:
    """Manually insert a job URL into SQLite."""
    db = request.app.state.db
    try:
        job, created = db.upsert_job(
            url=payload.url,
            title=payload.title,
            company=payload.company,
            location=payload.location,
            language=payload.language,
            description=payload.description,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"job": job, "created": created}


@router.get("/export.csv")
async def export_csv(request: Request) -> FileResponse:
    """Download the synchronized `applications.csv` snapshot."""
    db = request.app.state.db
    csv_path = db.export_applications_csv()
    if not csv_path or not csv_path.exists():
        raise HTTPException(status_code=404, detail="CSV export is unavailable.")
    return FileResponse(
        path=csv_path,
        media_type="text/csv",
        filename="applications.csv",
    )


@router.post("/bulk-update")
async def bulk_update_jobs(request: Request, payload: JobBulkUpdatePayload) -> dict[str, Any]:
    """Batch update status or metadata across one or more selected jobs."""
    db = request.app.state.db
    fields = payload.model_dump(exclude={"job_ids"}, exclude_none=True)
    try:
        updated = db.bulk_update_jobs(payload.job_ids, fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"updated_count": len(updated), "jobs": updated}


@router.post("/bulk-delete")
async def bulk_delete_jobs(request: Request, payload: JobBulkIdsPayload) -> dict[str, Any]:
    """Delete one or more selected jobs by ID."""
    db = request.app.state.db
    deleted_count = db.bulk_delete_jobs(payload.job_ids)
    return {"deleted_count": deleted_count}


@router.get("/{job_id}")
async def get_job(request: Request, job_id: int) -> dict[str, Any]:
    """Return details for a single job posting."""
    db = request.app.state.db
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"job": job}


@router.patch("/{job_id}")
async def update_job(
    request: Request,
    job_id: int,
    payload: JobUpdatePayload,
) -> dict[str, Any]:
    """Update job status, notes, or cleaned plain-text cover letter."""
    db = request.app.state.db
    try:
        updated = db.update_job(job_id, payload.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"job": updated}


@router.delete("/{job_id}")
async def delete_job(request: Request, job_id: int) -> dict[str, Any]:
    """Delete a job record by ID."""
    db = request.app.state.db
    if not db.delete_job(job_id):
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"deleted": job_id}
