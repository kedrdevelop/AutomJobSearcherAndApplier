"""Jobs CRUD, CSV export, and on-demand temporary Print-to-PDF endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.services.pdf_renderer import render_cover_letter_pdf_bytes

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
    title: str | None = None
    company: str | None = None
    location: str | None = None
    language: str | None = None
    needs_cover_letter: bool | None = None
    selected_cv_filename: str | None = None
    cover_letter_text: str | None = None
    short_message: str | None = None
    notes: str | None = None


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


@router.get("/{job_id}/cover-letter.pdf")
async def download_cover_letter_pdf(request: Request, job_id: int) -> Response:
    """Render a temporary cover-letter PDF on demand via Chromium Print-to-PDF."""
    db = request.app.state.db
    profile_store = request.app.state.profile_store
    settings = request.app.state.settings

    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if not (job.get("cover_letter_text") or "").strip():
        raise HTTPException(status_code=400, detail="Job does not have cover letter text yet.")

    profile = profile_store.load_profile()
    try:
        pdf_bytes = await render_cover_letter_pdf_bytes(
            templates_dir=settings.templates_dir,
            profile=profile,
            job=job,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=500,
            detail=f"Print-to-PDF failed (ensure `playwright install chromium` was run): {exc}",
        ) from exc

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="cover_letter_{job_id}.pdf"'},
    )
