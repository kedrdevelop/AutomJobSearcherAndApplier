"""Lightweight HTTP vacancy page fetcher (no LLM usage)."""

from __future__ import annotations

from bs4 import BeautifulSoup
import httpx

from app.services.text_cleaner import clean_ai_text


async def fetch_vacancy_text(url: str, timeout_seconds: float = 20.0) -> dict[str, str]:
    """Fetch a job posting URL and extract clean readable text and page title."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }
    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout_seconds) as client:
        response = await client.get(url, headers=headers)
        response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    title = clean_ai_text(soup.title.string.strip()) if soup.title and soup.title.string else ""
    text = clean_ai_text(soup.get_text(separator="\n", strip=True))
    return {"url": str(response.url), "title": title, "text": text}
