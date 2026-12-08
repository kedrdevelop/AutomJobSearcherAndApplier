"""Database tool wrappers exposed to Google ADK agents."""

from __future__ import annotations

from typing import Any

from app.services.database import Database
from app.services.text_cleaner import clean_ai_text


class DbTools:
    """Bind SQLite operations as clean Python functions for agent tools."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def list_enabled_sources(self) -> list[dict[str, Any]]:
        """Return all enabled career pages and job boards stored in SQLite."""
        return self.db.list_sources(enabled_only=True)

    def add_discovered_source(
        self,
        name: str,
        url: str,
        source_type: str = "career_page",
        notes: str = "",
    ) -> dict[str, Any]:
        """Persist a newly discovered career page into the SQLite `sources` table."""
        return self.db.add_source(
            name=name,
            url=url,
            source_type=source_type,
            enabled=True,
            discovered_by="scout_agent",
            notes=notes,
        )

    def save_new_jobs(self, jobs: list[dict[str, Any]]) -> dict[str, int]:
        """Deduplicate by URL and insert newly discovered jobs into SQLite."""
        inserted = 0
        skipped_duplicates = 0
        for item in jobs:
            url = str(item.get("url", "")).strip()
            title = str(item.get("title", "")).strip()
            if not url or not title:
                continue
            _, created = self.db.upsert_job(
                url=url,
                title=title,
                company=str(item.get("company", "")),
                location=str(item.get("location", "")),
                language=str(item.get("language", "")),
                description=str(item.get("description", "")),
                source_id=item.get("source_id"),
            )
            if created:
                inserted += 1
            else:
                skipped_duplicates += 1
        return {"inserted": inserted, "skipped_duplicates": skipped_duplicates}

    def list_jobs_by_status(self, status: str) -> list[dict[str, Any]]:
        """List jobs in a specific workflow status (`new`, `evaluated`, `draft_ready`, etc.)."""
        return self.db.list_jobs(status=status)

    def update_job_evaluation(
        self,
        job_id: int,
        fit_score: int,
        language: str,
        needs_cover_letter: bool,
        selected_cv_filename: str = "",
        dealbreakers: list[str] | None = None,
        angles: list[str] | None = None,
        min_fit_score: int = 70,
    ) -> dict[str, Any] | None:
        """Persist vacancy language, chosen CV filename, CL requirement, and fit score."""
        if fit_score < min_fit_score:
            next_status = "skipped"
        elif not needs_cover_letter:
            next_status = "draft_ready"
        else:
            next_status = "evaluated"
        return self.db.update_job(
            job_id,
            {
                "fit_score": fit_score,
                "language": language,
                "needs_cover_letter": needs_cover_letter,
                "selected_cv_filename": selected_cv_filename,
                "dealbreakers": dealbreakers or [],
                "angles": angles or [],
                "status": next_status,
            },
        )

    def save_job_draft(
        self,
        job_id: int,
        cover_letter_text: str = "",
        short_message: str = "",
    ) -> dict[str, Any] | None:
        """Clean and persist plain-text cover letter (CL) and short message in SQLite."""
        return self.db.update_job(
            job_id,
            {
                "cover_letter_text": clean_ai_text(cover_letter_text),
                "short_message": clean_ai_text(short_message),
                "status": "draft_ready",
            },
        )

    def update_job_status(self, job_id: int, status: str, notes: str = "") -> dict[str, Any] | None:
        """Update a job's status and optional notes."""
        fields: dict[str, Any] = {"status": status}
        if notes:
            fields["notes"] = notes
        return self.db.update_job(job_id, fields)
