"""Database tool wrappers exposed to Google ADK agents."""

from __future__ import annotations

from typing import Any

from app.services.database import Database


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

    def update_job_status(self, job_id: int, status: str, notes: str = "") -> dict[str, Any] | None:
        """Update a job's status and optional notes."""
        fields: dict[str, Any] = {"status": status}
        if notes:
            fields["notes"] = notes
        return self.db.update_job(job_id, fields)
