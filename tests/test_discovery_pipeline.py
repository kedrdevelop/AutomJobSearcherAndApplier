"""Unit tests for the fast two-pass discovery pipeline."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.agent.pipeline import run_discovery_pipeline
from app.config import Settings
from app.services.database import Database
from app.services.discovery.models import RawJobCandidate
from app.services.profile_store import ProfileStore
from app.services.task_runner import TaskRunner


def _make_runtime(tmp_path: Path) -> tuple[Settings, Database, ProfileStore, TaskRunner]:
    settings = Settings(
        google_api_key="test-key",
        data_dir=tmp_path,
        cv_dir=tmp_path / "cv",
        db_path=tmp_path / "jobs.db",
        csv_path=tmp_path / "apps.csv",
        profile_path=tmp_path / "profile.yaml",
    )
    settings.ensure_data_dirs()
    db = Database(settings.db_path, settings.csv_path)
    store = ProfileStore(settings.profile_path, settings.cv_dir, tmp_path / "profile.example.yaml")
    store.save_profile(
        {
            "targeting": {
                "roles": ["Content Creator"],
                "locations": ["München"],
                "employment_type": "Vollzeit",
                "languages": ["de", "en"],
                "min_fit_score": 70,
            },
            "skills": ["Social Media", "Reels"],
        }
    )
    runner = TaskRunner()
    return settings, db, store, runner


def test_pipeline_triggers_second_pass_and_passes_excluded_urls(tmp_path: Path) -> None:
    settings, db, store, runner = _make_runtime(tmp_path)
    now = datetime.now(timezone.utc)

    p1_candidates = [
        RawJobCandidate(
            title="Fresh Content Creator (m/w/d)",
            company="Fresh Studio",
            location="München",
            language="de",
            description="Reels & TikTok",
            apply_url="https://fresh-studio.jobs.personio.de/job/101",
            source_url="https://fresh-studio.jobs.personio.de/job/101",
            is_direct_link=True,
            source_board="personio",
            published_at=now - timedelta(hours=12),
            posted_at_label=now.strftime("%Y-%m-%d"),
        ),
        RawJobCandidate(
            title="Old Stale Role",
            company="Old GmbH",
            location="München",
            language="de",
            description="Outdated",
            apply_url="https://old.de/job/999",
            source_url="https://old.de/job/999",
            is_direct_link=True,
            source_board="indeed",
            published_at=now - timedelta(days=10),
        ),
    ]
    p2_candidates = [
        RawJobCandidate(
            title="Junior Social Media Manager (m/w/d)",
            company="Niche Agency",
            location="München",
            language="de",
            description="Direct website vacancy",
            apply_url="https://niche-agency.de/karriere/social-media",
            source_url="https://niche-agency.de/karriere/social-media",
            is_direct_link=True,
            source_board="web_search",
            published_at=now - timedelta(days=1),
            posted_at_label=now.strftime("%Y-%m-%d"),
        )
    ]

    captured_excluded: list[list[str]] = []

    async def _mock_second_pass(**kwargs):
        captured_excluded.append(list(kwargs["excluded_urls"]))
        return p2_candidates

    async def _mock_rank(**kwargs):
        cands = kwargs["candidates"]
        return [
            {
                "candidate_index": i,
                "fit_score": 88,
                "fit_reason": f"Хорошее совпадение для {c.company}",
                "language": "de",
                "dealbreakers": [],
                "angles": ["Reels"],
                "selected_cv_filename": "",
            }
            for i, c in enumerate(cands)
        ]

    with (
        patch("app.agent.pipeline.fetch_ats_feed_candidates", new=AsyncMock(return_value=[])),
        patch("app.agent.pipeline.fetch_jobspy_candidates", new=AsyncMock(side_effect=[p1_candidates, []])),
        patch("app.agent.pipeline.fetch_arbeitsagentur_candidates", new=AsyncMock(return_value=[])),
        patch("app.agent.pipeline.run_second_pass_web_search", new=AsyncMock(side_effect=_mock_second_pass)),
        patch("app.agent.pipeline.rank_candidates_batch", new=AsyncMock(side_effect=_mock_rank)),
    ):
        result = asyncio.run(
            run_discovery_pipeline(
                settings=settings,
                db=db,
                profile_store=store,
                runner=runner,
                max_jobs=5,
                max_age_days=2,
            )
        )

    assert result["passes_used"] == 2
    assert result["saved_count"] == 2
    assert len(captured_excluded) == 1
    assert "https://fresh-studio.jobs.personio.de/job/101" in captured_excluded[0]
    jobs = db.list_jobs()
    assert len(jobs) == 2
    assert all(j["status"] == "evaluated" for j in jobs)


def test_pipeline_reports_empty_when_no_fresh_unseen_jobs_exist(tmp_path: Path) -> None:
    settings, db, store, runner = _make_runtime(tmp_path)

    with (
        patch("app.agent.pipeline.fetch_ats_feed_candidates", new=AsyncMock(return_value=[])),
        patch("app.agent.pipeline.fetch_jobspy_candidates", new=AsyncMock(return_value=[])),
        patch("app.agent.pipeline.fetch_arbeitsagentur_candidates", new=AsyncMock(return_value=[])),
        patch("app.agent.pipeline.run_second_pass_web_search", new=AsyncMock(return_value=[])),
    ):
        result = asyncio.run(
            run_discovery_pipeline(
                settings=settings,
                db=db,
                profile_store=store,
                runner=runner,
                max_jobs=5,
                max_age_days=2,
            )
        )

    assert result["saved_count"] == 0
    assert "больше нет новых подходящих вакансий" in result["summary"]
    runs = db.list_runs(limit=1)
    assert runs[0]["status"] == "completed"
    assert "больше нет новых подходящих вакансий" in runs[0]["summary"]
