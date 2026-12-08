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
            "needs_cover_letter": True,
            "selected_cv_filename": "CV_EN.pdf",
            "cover_letter_text": "Dear\u00a0Team \u2014 excited to apply\u2026",
            "short_message": "Hello \u201cHiring\u201d team -- happy to chat.",
            "status": "draft_ready",
        },
    )
    assert updated is not None
    assert updated["cover_letter_text"] == "Dear Team - excited to apply..."
    assert updated["short_message"] == 'Hello "Hiring" team - happy to chat.'
    assert updated["needs_cover_letter"] is True
    assert updated["selected_cv_filename"] == "CV_EN.pdf"
    assert csv_path.exists()
    csv_content = csv_path.read_text(encoding="utf-8-sig")
    assert "Product Designer" in csv_content
    assert "CV_EN.pdf" in csv_content
    assert "draft_ready" in csv_content


def test_sources_clean_ai_traces_and_cv_only_job_skips_cl(tmp_path: Path) -> None:
    from app.agent.tools.db_tools import DbTools

    db = Database(tmp_path / "jobs.db", tmp_path / "applications.csv")
    src = db.add_source(name="Studio\u00a0Careers \u2014 DE", url="https://example.com/de", notes="Test\u2026")
    assert src["name"] == "Studio Careers - DE"
    assert src["notes"] == "Test..."

    tools = DbTools(db)
    stepstone_url = (
        "https://www.stepstone.de/stellenangebote--Junior-Content-Manager--14002391-inline.html"
    )
    saved = tools.save_new_job(
        url=stepstone_url,
        title="Video Editor",
        company="Example Media",
        location="Augsburg",
        posted_at="today",
    )
    assert saved["created"] is True
    assert saved["url"] == stepstone_url
    job_id = saved["job_id"]
    evaluated = tools.update_job_evaluation(
        job_id=job_id,
        fit_score=85,
        fit_reason="Posted today; direct match for Reels & CapCut in Augsburg.",
        language="de",
        needs_cover_letter=False,
        selected_cv_filename="CV_DE.pdf",
        posted_at="today",
        angles=["Short-form video"],
    )
    assert evaluated is not None
    assert evaluated["status"] == "draft_ready"
    assert evaluated["needs_cover_letter"] is False
    assert evaluated["selected_cv_filename"] == "CV_DE.pdf"
    assert evaluated["posted_at"] == "today"
    assert "Posted today" in evaluated["fit_reason"]
    assert evaluated["url"] == stepstone_url


def test_mark_source_checked_and_bulk_job_operations(tmp_path: Path) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.agent.tools.db_tools import DbTools
    from app.api.routes_jobs import router as jobs_router

    csv_path = tmp_path / "applications.csv"
    db = Database(tmp_path / "jobs.db", csv_path)
    src = db.add_source(name="Studio DE", url="https://studio.de/karriere")
    assert src["last_checked_at"] is None

    checked = DbTools(db).mark_source_checked(src["id"])
    assert checked is not None
    assert checked["last_checked_at"] is not None

    j1, _ = db.upsert_job(url="https://a.de/job/1", title="Creator 1", company="A GmbH")
    j2, _ = db.upsert_job(url="https://b.de/job/2", title="Creator 2", company="B GmbH")
    j3, _ = db.upsert_job(url="https://c.de/job/3", title="Creator 3", company="C GmbH")

    app = FastAPI()
    app.state.db = db
    app.include_router(jobs_router)
    client = TestClient(app)

    patch_url = client.patch(f"/api/jobs/{j3['id']}", json={"url": "https://c.de/job/3-updated"})
    assert patch_url.status_code == 200
    assert patch_url.json()["job"]["url"] == "https://c.de/job/3-updated"

    bulk_upd = client.post(
        "/api/jobs/bulk-update",
        json={"job_ids": [j1["id"], j2["id"]], "status": "approved"},
    )
    assert bulk_upd.status_code == 200
    assert bulk_upd.json()["updated_count"] == 2
    assert db.get_job(j1["id"])["status"] == "approved"
    assert db.get_job(j2["id"])["status"] == "approved"
    assert db.get_job(j3["id"])["status"] == "new"

    bulk_del = client.post(
        "/api/jobs/bulk-delete",
        json={"job_ids": [j1["id"], j2["id"]]},
    )
    assert bulk_del.status_code == 200
    assert bulk_del.json()["deleted_count"] == 2
    remaining = db.list_jobs()
    assert len(remaining) == 1
    assert remaining[0]["id"] == j3["id"]
    csv_text = csv_path.read_text(encoding="utf-8-sig")
    assert "Creator 3" in csv_text
    assert "Creator 1" not in csv_text
