"""Unit tests for the non-LLM vacancy scraper."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.agent.tools.scraper import fetch_vacancy_text


def test_fetch_vacancy_text_returns_error_dict_instead_of_raising() -> None:
    mock_client = MagicMock()
    mock_client.get = AsyncMock(side_effect=httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]"))
    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=False)

    with patch("app.agent.tools.scraper.httpx.AsyncClient", return_value=mock_cm):
        result = asyncio.run(fetch_vacancy_text("https://example.com/karriere"))

    assert result["url"] == "https://example.com/karriere"
    assert result["text"] == ""
    assert result["links"] == []
    assert "CERTIFICATE_VERIFY_FAILED" in result["error"]


def test_fetch_vacancy_text_extracts_cleaned_text_and_job_links() -> None:
    html = (
        "<html><head><title>Careers\u00a0Page</title></head>"
        "<body>"
        "<a href='/privacy'>Privacy</a>"
        "<a href='/jobs/content-creator'>Content\u00a0Creator \u2014 Munich</a>"
        "<p>Join\u00a0our team -- apply now\u2026</p>"
        "</body></html>"
    )
    mock_response = MagicMock()
    mock_response.url = "https://example.com/karriere"
    mock_response.text = html
    mock_response.raise_for_status = MagicMock()

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_response)
    mock_cm = MagicMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=False)

    with patch("app.agent.tools.scraper.httpx.AsyncClient", return_value=mock_cm):
        result = asyncio.run(fetch_vacancy_text("https://example.com/karriere"))

    assert result["title"] == "Careers Page"
    assert "Join our team - apply now..." in result["text"]
    assert result["links"][0]["url"] == "https://example.com/jobs/content-creator"
    assert result["links"][0]["text"] == "Content Creator - Munich"
