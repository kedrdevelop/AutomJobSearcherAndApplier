"""Unit tests for SQLite sources, jobs, text cover letters, and CSV export."""

from __future__ import annotations

from pathlib import Path

from app.services.database import Database


def test_sources_crud_and_deduplication(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db", tmp_path / "applications.csv")
    first = db.add_source(name="Example Careers", url="https://example.com/careers")
    second = db.add_source(name="Updated Careers", url="https://example.com/careers")
    assert first["id"] == second["id"]
    assert second["name"] == "Updated Careers"

    sources = db.list_sources()
    assert len(sources) == 1
    assert db.update_source(first["id"], {"enabled": False})["enabled"] is False
    assert db.list_sources(enabled_only=True) == []
    assert db.delete_source(first["id"]) is True


def test_jobs_text_cover_letter_and_csv_export(tmp_path: Path) -> None:
    csv_path = tmp_path / "applications.csv"
    db = Database(tmp_path / "jobs.db", csv_path)

    job, created = db.upsert_job(
        url="https://example.com/jobs/1",
        title="Product Designer",
        company="Example Studio",
        location="Remote",
    )
    assert created is True

    _, duplicate = db.upsert_job(
        url="https://example.com/jobs/1",
        title="Product Designer",
    )
    assert duplicate is False

    updated = db.update_job(
        job["id"],
        {
            "fit_score": 88,
            "language": "en",
            "cover_letter_text": "Dear\u00a0Team \u2014 excited to apply\u2026",
            "short_message": "Hello \u201cHiring\u201d team -- happy to chat.",
            "status": "draft_ready",
        },
    )
    assert updated is not None
    assert updated["cover_letter_text"] == "Dear Team - excited to apply..."
    assert updated["short_message"] == 'Hello "Hiring" team - happy to chat.'
    assert csv_path.exists()
    csv_content = csv_path.read_text(encoding="utf-8-sig")
    assert "Product Designer" in csv_content
    assert "draft_ready" in csv_content
