"""Unit tests for local browser-use tool handlers and apply_with_browser_use guardrails."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
from unittest.mock import AsyncMock, patch

from app.agent.tools.browser_apply import _create_local_browser, apply_with_browser_use, run_in_proactor_loop
from app.agent.tools.browser_search import (
    BrowserSearchContext,
    build_career_analyst_prompt,
    search_jobs_with_browser,
)
from app.agent.tools.browser_tools import JobApplicationToolContext
from app.agent.tools.google_ai_mode import (
    _resolve_chrome_cdp_endpoints,
    extract_json_candidate_from_text,
    unwrap_google_redirect_url,
)
from app.services.database import Database


def _make_context(tmp_path: Path, cover_letter_text: str = "Hello\u00a0Team \u2014 test", auto_submit: bool = False) -> JobApplicationToolContext:
    cv_path = tmp_path / "Candidate_CV.pdf"
    cv_path.write_bytes(b"%PDF-1.4\n%fake\n")
    return JobApplicationToolContext(
        job={
            "id": 1,
            "url": "https://example.com/apply",
            "title": "Content Creator",
            "company": "Example Studio",
            "cover_letter_text": cover_letter_text,
            "short_message": "Hi \u201cTeam\u201d -- happy to apply\u2026",
        },
        profile={
            "personal": {
                "full_name": "Alex\u00a0Candidate",
                "email": "alex@example.com",
            },
            "skills": ["Writing", "Video"],
            "do_not_invent": ["Never invent\u2014metrics"],
        },
        cv_workspace_path=cv_path,
        workspace_dir=tmp_path,
        templates_dir=Path("app/templates"),
        auto_submit=auto_submit,
    )


def test_get_candidate_profile_cleans_ai_traces(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    data = json.loads(ctx.get_candidate_profile())
    assert data["personal"]["full_name"] == "Alex Candidate"
    assert data["do_not_invent"] == ["Never invent-metrics"]
    assert data["cv_filename"] == "Candidate_CV.pdf"


def test_get_cover_letter_text_cleans_ai_traces(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    data = json.loads(ctx.get_cover_letter_text())
    assert data["cover_letter_text"] == "Hello Team - test"
    assert data["short_message"] == 'Hi "Team" - happy to apply...'


def test_prepare_cover_letter_pdf_on_demand(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    with patch(
        "app.agent.tools.browser_tools.render_cover_letter_pdf_bytes",
        new=AsyncMock(return_value=b"%PDF-1.4\n%rendered\n"),
    ) as mock_render:
        result = json.loads(asyncio.run(ctx.prepare_cover_letter_pdf()))
        assert result["created"] is True
        assert result["filename"] == "Cover_Letter.pdf"
        assert (tmp_path / "Cover_Letter.pdf").read_bytes().startswith(b"%PDF")
        # Calling again reuses the already generated temp PDF in the workspace.
        second = json.loads(asyncio.run(ctx.prepare_cover_letter_pdf()))
        assert second["file_path"] == result["file_path"]
        assert mock_render.await_count == 1


def test_prepare_cover_letter_pdf_skips_when_empty(tmp_path: Path) -> None:
    ctx = _make_context(tmp_path, cover_letter_text="")
    result = json.loads(asyncio.run(ctx.prepare_cover_letter_pdf()))
    assert result["created"] is False


def test_report_application_result_normalizes_status(tmp_path: Path) -> None:
    ctx_manual = _make_context(tmp_path, auto_submit=False)
    res1 = json.loads(
        ctx_manual.report_application_result(
            status="ready_for_review",
            reason="awaiting_user_submit",
            details="Form filled \u2014 ready for review.",
        )
    )
    assert res1["status"] == "needs_manual"
    assert res1["reason"] == "awaiting_user_submit"
    assert res1["details"] == "Form filled - ready for review."

    ctx_auto = _make_context(tmp_path, auto_submit=True)
    res2 = json.loads(
        ctx_auto.report_application_result(
            status="applied",
            reason="submitted",
            details="Submitted cleanly.",
        )
    )
    assert res2["status"] == "applied"
    assert res2["reason"] == "submitted"


def test_apply_with_browser_use_guardrails(tmp_path: Path) -> None:
    missing_cv = tmp_path / "missing.pdf"
    res_cv = asyncio.run(
        apply_with_browser_use(
            job={"url": "https://example.com"},
            cv_path=missing_cv,
            profile={},
            browser_profile_dir=tmp_path / "profile",
            templates_dir=tmp_path,
        )
    )
    assert res_cv["reason"] == "missing_cv"

    valid_cv = tmp_path / "cv.pdf"
    valid_cv.write_bytes(b"%PDF-1.4\n")
    res_url = asyncio.run(
        apply_with_browser_use(
            job={"url": ""},
            cv_path=valid_cv,
            profile={},
            browser_profile_dir=tmp_path / "profile",
            templates_dir=tmp_path,
        )
    )
    assert res_url["reason"] == "missing_url"

    res_key = asyncio.run(
        apply_with_browser_use(
            job={"url": "https://example.com"},
            cv_path=valid_cv,
            profile={},
            browser_profile_dir=tmp_path / "profile",
            templates_dir=tmp_path,
            api_key="",
        )
    )
    assert res_key["reason"] in {"missing_api_key", "browser_use_not_installed"}


def test_create_local_browser_passes_kind_for_browser_use_1x(tmp_path: Path) -> None:
    calls: list[tuple[tuple, dict]] = []

    class FakeBrowser:
        def __init__(self, *args, **kwargs) -> None:
            calls.append((args, kwargs))

    _create_local_browser(FakeBrowser, tmp_path / "profile", browser_mode="chromium", headless=False, keep_alive=True)
    assert calls[-1][0] == ("chromium",)
    assert calls[-1][1]["headless"] is False
    assert calls[-1][1]["keep_alive"] is True
    assert "user_data_dir" in calls[-1][1]

    _create_local_browser(FakeBrowser, tmp_path / "profile", browser_mode="chrome", keep_alive=True)
    assert calls[-1][0] == ("chrome",)
    assert calls[-1][1]["keep_alive"] is True


def test_browser_search_context_validates_and_limits_jobs(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db", tmp_path / "apps.csv")
    ctx = BrowserSearchContext(db=db, max_jobs=1)

    rejected_search = json.loads(
        ctx.record_verified_job(
            url="https://www.google.com/search?q=content+creator",
            title="Google Results",
        )
    )
    assert rejected_search["saved"] is False
    assert rejected_search["reason"] == "search_engine_url_rejected"

    ok = json.loads(
        ctx.record_verified_job(
            url="https://join.com/companies/example/12345-content-creator",
            title="Content\u00a0Creator (m/w/d)",
            company="Example Studio",
            location="Munich",
            language="de",
            description="Create Reels and TikTok videos.",
        )
    )
    assert ok["saved"] is True
    assert ok["created"] is True
    assert ok["remaining"] == 0

    over_limit = json.loads(
        ctx.record_verified_job(
            url="https://join.com/companies/example/99999-other",
            title="Another Role",
        )
    )
    assert over_limit["saved"] is False
    assert over_limit["reason"] == "max_jobs_reached"

    src = json.loads(
        ctx.record_career_source(
            name="Example\u00a0Careers",
            url="https://example.com/karriere",
        )
    )
    assert src["saved"] is True


def test_run_in_proactor_loop_switches_from_selector_loop_on_windows() -> None:
    if sys.platform != "win32":
        return

    async def _check_loop() -> bool:
        return isinstance(asyncio.get_running_loop(), asyncio.ProactorEventLoop)

    selector_loop = asyncio.SelectorEventLoop()
    try:
        is_proactor = selector_loop.run_until_complete(run_in_proactor_loop(_check_loop))
        assert is_proactor is True
    finally:
        selector_loop.close()


def test_build_career_analyst_prompt_and_ingest_ai_mode_json(tmp_path: Path) -> None:
    prompt = build_career_analyst_prompt(
        profile={
            "targeting": {
                "roles": ["Content Creator"],
                "locations": ["München", "Augsburg"],
                "employment_type": "Vollzeit",
                "languages": ["de", "en"],
            },
            "skills": ["CapCut", "Canva"],
        },
        available_cvs=[
            {
                "filename": "CV_DE.pdf",
                "label": "Creative DE",
                "language": "de",
                "target_roles": ["Content Creator"],
            }
        ],
        search_priorities={"freshness_weight": 10, "avoid_major_aggregators": True},
        enabled_sources=[],
        search_queries=[],
        max_jobs=5,
    )
    assert "Ты профессиональный аналитик карьерного рынка" in prompt
    assert "Augsburg" in prompt
    assert "CV_DE.pdf" in prompt

    db = Database(tmp_path / "jobs.db", tmp_path / "apps.csv")
    ctx = BrowserSearchContext(db=db, max_jobs=2, min_fit_score=70)
    fenced_response = """
    Вот результаты поиска:
    ```json
    {
      "jobs": [
        {
          "url": "https://www.stepstone.de/stellenangebote--Junior-Content-Manager--14002391-inline.html",
          "title": "Junior\u00a0Content Manager",
          "company": "Yack Rocks GmbH",
          "location": "München",
          "language": "de",
          "posted_at": "today",
          "fit_score": 92,
          "fit_reason": "Опубликовано сегодня; прямой матч по Reels и CapCut.",
          "needs_cover_letter": true,
          "selected_cv_filename": "CV_DE.pdf",
          "angles": ["Instagram Reels"],
          "dealbreakers": []
        },
        {
          "url": "https://creative-studio-munich.de/karriere/old-job",
          "title": "Old Role",
          "company": "Old GmbH",
          "location": "München",
          "language": "de",
          "posted_at": "2 months ago",
          "fit_score": 45,
          "fit_reason": "Устаревшая вакансия.",
          "needs_cover_letter": false,
          "selected_cv_filename": "CV_DE.pdf",
          "angles": [],
          "dealbreakers": ["stale"]
        }
      ],
      "discovered_sources": [
        {"name": "Creative Studio Munich Careers", "url": "https://creative-studio-munich.de/karriere", "notes": "Direct"},
        {"name": "Bare Portal Ignore", "url": "https://personio.de", "notes": "Should not save bare portal"},
        {"name": "Placeholder Ignore", "url": "https://company.de/karriere", "notes": "Should not save placeholder"}
      ]
    }
    ```
    """
    summary = json.loads(ctx.ingest_ai_mode_json(fenced_response))
    assert summary["ingested"] == 2
    assert ctx.ingested_from_ai_mode is True

    jobs = db.list_jobs()
    assert len(jobs) == 2
    assert jobs[0]["url"] == "https://www.stepstone.de/stellenangebote--Junior-Content-Manager--14002391-inline.html"
    assert jobs[0]["status"] == "evaluated"
    assert jobs[0]["posted_at"] == "today"
    assert jobs[0]["selected_cv_filename"] == "CV_DE.pdf"
    assert jobs[1]["status"] == "skipped"
    assert len(db.list_sources()) == 1

    # Re-ingesting the same URL skips already known jobs without overwriting them.
    second = json.loads(ctx.ingest_ai_mode_json(fenced_response))
    assert second["new_jobs_created"] == 2  # still 2 total created across context


def test_extract_json_candidate_handles_streaming_vs_complete_json() -> None:
    incomplete = 'Thinking...\n```json\n{"jobs": [{"url": "https://a.de", "title": "Creator"'
    assert extract_json_candidate_from_text(incomplete) is None

    complete = (
        'Result:\n```json\n{"jobs": [{"url": "https://a.de/jobs--1", "title": "Creator"}], '
        '"discovered_sources": []}\n```'
    )
    extracted = extract_json_candidate_from_text(complete)
    assert extracted is not None
    assert "https://a.de/jobs--1" in extracted

    prompt_with_history = build_career_analyst_prompt(
        profile={"targeting": {"roles": ["Creator"], "locations": ["Augsburg"]}},
        available_cvs=[],
        search_priorities={},
        enabled_sources=[{"name": "Known", "url": "https://known.de/karriere", "enabled": True, "last_checked_at": "2026-12-08"}],
        search_queries=[],
        already_seen_urls=["https://seen.de/job-1"],
        all_known_sources=[{"name": "Known", "url": "https://known.de/karriere", "enabled": True, "last_checked_at": "2026-12-08"}],
    )
    assert "https://seen.de/job-1" in prompt_with_history
    assert "https://known.de/karriere" in prompt_with_history


def test_resolve_chrome_cdp_endpoints_reads_devtools_active_port(tmp_path: Path) -> None:
    port_file = tmp_path / "DevToolsActivePort"
    port_file.write_text("9222\n/devtools/browser/abc-123\n", encoding="utf-8")
    endpoints = _resolve_chrome_cdp_endpoints([port_file])
    assert endpoints[0] == "ws://127.0.0.1:9222/devtools/browser/abc-123"
    assert endpoints[-1] == "http://127.0.0.1:9222"


def test_extract_json_candidate_skips_prompt_template_and_parses_google_ui_block() -> None:
    page_text = (
        'Верни ТОЛЬКО валидный JSON:\n'
        '{"jobs": [{"url": "https://exact-direct-job-url", "title": "..."}], "discovered_sources": []}\n'
        'json\n'
        '{\n'
        '  "jobs": [\n'
        '    {\n'
        '      "url": "https://personio.de",\n'
        '      "title": "Content Creator:in & Social Media (m,w,d)",\n'
        '      "company": "MATTER & LØUT",\n'
        '      "location": "München",\n'
        '      "language": "de",\n'
        '      "posted_at": "актуальна (декабрь 2026)",\n'
        '      "fit_score": 94,\n'
        '      "fit_reason": "Прямая вакансия агентства на Personio.",\n'
        '      "needs_cover_letter": false,\n'
        '      "selected_cv_filename": "Lebenslauf_Anna_Savonova.pdf",\n'
        '      "angles": ["Reels"]\n'
        '    }\n'
        '  ],\n'
        '  "discovered_sources": []\n'
        '}\n'
        'Используйте код с осторожностью.'
    )
    extracted = extract_json_candidate_from_text(page_text)
    assert extracted is not None
    parsed = json.loads(extracted)
    assert parsed["jobs"][0]["company"] == "MATTER & LØUT"
    assert parsed["jobs"][0]["fit_score"] == 94


def test_ingest_ai_mode_json_upgrades_and_dedupes_bare_portal_urls(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db", tmp_path / "apps.csv")
    ctx = BrowserSearchContext(db=db, max_jobs=5, min_fit_score=70)
    raw_json = json.dumps(
        {
            "jobs": [
                {
                    "url": "https://personio.de",
                    "title": "Content Creator:in & Social Media (m,w,d)",
                    "company": "MATTER & LØUT",
                    "location": "München",
                    "language": "de",
                    "fit_score": 94,
                    "fit_reason": "Match 1",
                },
                {
                    "url": "https://personio.de",
                    "title": "Junior Social Media Manager (m/w/d)",
                    "company": "Unknown Studio",
                    "location": "München",
                    "language": "de",
                    "fit_score": 88,
                    "fit_reason": "Match 2",
                },
                {
                    "url": "https://join.com",
                    "title": "Video & TikTok Creator (m/w/d)",
                    "company": "Another Agency",
                    "location": "München",
                    "language": "de",
                    "fit_score": 85,
                    "fit_reason": "Match 3",
                },
            ],
            "discovered_sources": [],
        }
    )
    citations = [
        {"url": "https://matter-lout.jobs.personio.de/job/111", "text": "MATTER & LØUT Content Creator"},
        {"url": "https://socialbee.jobs.personio.de/job/222", "text": "socialbee"},
    ]
    summary = json.loads(ctx.ingest_ai_mode_json(raw_json, citation_urls=citations))
    assert summary["ingested"] == 3
    jobs = db.list_jobs()
    assert len(jobs) == 3
    urls = [j["url"] for j in jobs]
    assert "https://matter-lout.jobs.personio.de/job/111" in urls
    # Two remaining bare portal URLs must not collide on UNIQUE(url) and must be flagged needs_manual
    assert len(set(urls)) == 3
    by_company = {j["company"]: j for j in jobs}
    assert by_company["MATTER & LØUT"]["status"] == "evaluated"
    assert by_company["Unknown Studio"]["status"] == "needs_manual"
    assert by_company["Another Agency"]["status"] == "needs_manual"


def test_unwrap_google_redirect_and_mark_source_checked_in_search(tmp_path: Path) -> None:
    wrapped = "https://www.google.com/url?sa=t&url=https%3A%2F%2Fbedrop.jobs.personio.de%2Fjob%2F2757431%3Flanguage%3Dde&ved=123"
    assert unwrap_google_redirect_url(wrapped) == "https://bedrop.jobs.personio.de/job/2757431?language=de"

    db = Database(tmp_path / "jobs.db", tmp_path / "apps.csv")
    src = db.add_source(name="Lobeco Careers", url="https://lobeco-gmbh.jobs.personio.de")
    assert src["last_checked_at"] is None

    ai_payload = {
        "ok": True,
        "raw_text": "",
        "json_text": json.dumps(
            {
                "jobs": [
                    {
                        "url": "https://personio.de",
                        "title": "Tik Tok Content Creator (m/w/d)",
                        "company": "bedrop",
                        "location": "Remote",
                        "language": "de",
                        "fit_score": 88,
                        "fit_reason": "Direct match",
                        "needs_cover_letter": False,
                    }
                ],
                "discovered_sources": [],
            }
        ),
        "citation_urls": [
            {
                "url": "https://bedrop.jobs.personio.de/job/2757431?language=de",
                "text": "bedrop - Tik Tok Content Creator (m/w/d)",
            }
        ],
    }

    with patch(
        "app.agent.tools.browser_search.run_google_ai_mode_search",
        new=AsyncMock(return_value=ai_payload),
    ):
        res = asyncio.run(
            search_jobs_with_browser(
                db=db,
                profile={"targeting": {"roles": ["Creator"], "locations": ["München"]}},
                available_cvs=[],
                browser_profile_dir=tmp_path / "browser",
                search_method="browser_ai",
                browser_mode="chrome",
            )
        )

    assert len(res["saved_jobs"]) == 1
    assert db.list_jobs()[0]["url"] == "https://bedrop.jobs.personio.de/job/2757431?language=de"
    updated_source = db.get_source(src["id"])
    assert updated_source is not None and updated_source["last_checked_at"] is not None
