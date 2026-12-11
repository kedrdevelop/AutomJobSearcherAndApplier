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


def test_sources_clean_ai_traces_and_preserves_double_hyphens(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db", tmp_path / "applications.csv")
    src = db.add_source(name="Studio\u00a0Careers \u2014 DE", url="https://example.com/de", notes="Test\u2026")
    assert src["name"] == "Studio Careers - DE"
    assert src["notes"] == "Test..."

    stepstone_url = (
        "https://www.stepstone.de/stellenangebote--Junior-Content-Manager--14002391-inline.html"
    )
    job, created = db.upsert_job(
        url=stepstone_url,
        title="Video Editor",
        company="Example Media",
        location="Augsburg",
        posted_at="today",
    )
    assert created is True
    assert job["url"] == stepstone_url
    evaluated = db.update_job(
        job["id"],
        {
            "fit_score": 85,
            "fit_reason": "Posted today; direct match for Reels & CapCut in Augsburg.",
            "language": "de",
            "selected_cv_filename": "CV_DE.pdf",
            "posted_at": "today",
            "angles": ["Short-form video"],
            "status": "evaluated",
        },
    )
    assert evaluated is not None
    assert evaluated["status"] == "evaluated"
    assert evaluated["selected_cv_filename"] == "CV_DE.pdf"
    assert evaluated["posted_at"] == "today"
    assert "Posted today" in evaluated["fit_reason"]
    assert evaluated["url"] == stepstone_url


def test_mark_source_checked_and_bulk_job_operations(tmp_path: Path) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes_jobs import router as jobs_router

    csv_path = tmp_path / "applications.csv"
    db = Database(tmp_path / "jobs.db", csv_path)
    src = db.add_source(name="Studio DE", url="https://studio.de/karriere")
    assert src["last_checked_at"] is None

    checked = db.mark_source_checked(src["id"])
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


def test_new_discovery_columns_seen_signatures_and_settings_defaults(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db", tmp_path / "applications.csv")
    settings = db.get_settings()
    assert settings["search_model"] == "gemini-3.5-flash-lite"
    assert settings["max_age_days"] == 2
    assert settings["only_direct_links"] is False
    assert "freshness_weight" not in settings["search_priorities"]

    job, created = db.upsert_job(
        url="https://matter.jobs.personio.de/job/123?utm_source=linkedin",
        title="Content Creator (m/w/d)",
        company="Matter GmbH",
        location="München",
        posted_at="2026-12-10",
        is_direct_link=True,
        source_url="https://www.linkedin.com/jobs/view/999",
        source_board="linkedin",
        published_at_iso="2026-12-10T10:00:00+00:00",
    )
    assert created is True
    assert job["is_direct_link"] is True
    assert job["source_board"] == "linkedin"
    assert job["published_at_iso"] == "2026-12-10T10:00:00+00:00"

    seen_urls, seen_sigs = db.get_seen_signatures()
    assert "https://matter.jobs.personio.de/job/123" in seen_urls
    assert "https://www.linkedin.com/jobs/view/999" in seen_urls
    assert "mattergmbh|contentcreatormwd" in seen_sigs


def test_settings_api_key_masked_and_persisted_to_env(tmp_path: Path, monkeypatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.routes_settings import router as settings_router
    from app.config import Settings

    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("APP_PORT=8000\n", encoding="utf-8")

    app = FastAPI()
    app.state.db = Database(tmp_path / "jobs.db", tmp_path / "apps.csv")
    app.state.settings = Settings(base_dir=tmp_path, data_dir=tmp_path, google_api_key="")
    app.include_router(settings_router)
    client = TestClient(app)

    res_init = client.get("/api/settings")
    assert res_init.status_code == 200
    assert res_init.json()["api_key_configured"] is False

    res_put = client.put(
        "/api/settings",
        json={"settings": {"google_api_key": "AIzaSyTestKey1234567890", "max_age_days": 3}},
    )
    assert res_put.status_code == 200
    body = res_put.json()
    assert body["api_key_configured"] is True
    assert body["api_key_masked"] == "AIzaSy...7890"
    assert "GOOGLE_API_KEY=AIzaSyTestKey1234567890" in env_file.read_text(encoding="utf-8")
    assert app.state.settings.google_api_key == "AIzaSyTestKey1234567890"

    # Saving other settings with no key must preserve the existing key
    res_put2 = client.put("/api/settings", json={"settings": {"max_age_days": 4}})
    assert res_put2.status_code == 200
    assert res_put2.json()["api_key_configured"] is True
    assert res_put2.json()["settings"]["max_age_days"] == 4


def test_frozen_bundle_and_data_root_resolution(tmp_path: Path, monkeypatch) -> None:
    import sys
    from app import config as cfg

    fake_meipass = tmp_path / "_MEIPASS"
    fake_exe_dir = tmp_path / "dist_app"
    fake_exe_dir.mkdir(parents=True)
    fake_exe = fake_exe_dir / "AutomJobSearcher.exe"
    fake_local_app_data = tmp_path / "LocalAppData"

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(fake_meipass), raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.setenv("LOCALAPPDATA", str(fake_local_app_data))

    assert cfg.is_frozen() is True
    assert cfg.resolve_bundle_dir() == fake_meipass
    assert cfg.resolve_data_root() == fake_local_app_data / "AutomJobSearcher"

    # Portable mode: creating a `portable` marker next to the exe uses exe_dir directly
    (fake_exe_dir / "portable").write_text("", encoding="utf-8")
    assert cfg.resolve_data_root() == fake_exe_dir
