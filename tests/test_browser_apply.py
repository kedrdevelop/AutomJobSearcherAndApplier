"""Unit tests for local browser-use tool handlers and apply_with_browser_use guardrails."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.agent.tools.browser_apply import apply_with_browser_use
from app.agent.tools.browser_tools import JobApplicationToolContext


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
