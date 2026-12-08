"""Lightweight HTTP vacancy page fetcher (no LLM usage)."""

from __future__ import annotations

import ssl
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import httpx

from app.services.text_cleaner import clean_ai_text

JOB_LINK_KEYWORDS = (
    "job",
    "karriere",
    "career",
    "stelle",
    "position",
    "vacancy",
    "vacancies",
    "opening",
    "apply",
    "bewerb",
    "personio",
    "join.com",
    "greenhouse",
    "lever.co",
    "ashbyhq",
)


def _build_ssl_context() -> ssl.SSLContext | bool:
    """Use the OS native trust store when available so Windows certs validate cleanly."""
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:  # noqa: BLE001
        return True


def _extract_links(soup: BeautifulSoup, base_url: str, limit: int = 40) -> list[dict[str, str]]:
    """Extract unique resolved links prioritizing career/job URLs."""
    seen: set[str] = set()
    prioritized: list[dict[str, str]] = []
    other: list[dict[str, str]] = []

    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        resolved = urljoin(base_url, href)
        if resolved in seen:
            continue
        label = clean_ai_text(anchor.get_text(" ", strip=True))
        if not label:
            continue
        seen.add(resolved)
        entry = {"text": label[:120], "url": resolved}
        haystack = f"{label} {resolved}".lower()
        if any(kw in haystack for kw in JOB_LINK_KEYWORDS):
            prioritized.append(entry)
        else:
            other.append(entry)

    return (prioritized + other)[:limit]


async def fetch_vacancy_text(url: str, timeout_seconds: float = 20.0) -> dict[str, Any]:
    """Fetch a job posting or career page URL safely without crashing the pipeline."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }
    try:
        async with httpx.AsyncClient(
            follow_redirects=True,
            timeout=timeout_seconds,
            verify=_build_ssl_context(),
        ) as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
    except Exception as exc:  # noqa: BLE001
        return {
            "url": url,
            "title": "",
            "text": "",
            "links": [],
            "error": clean_ai_text(str(exc)),
        }

    final_url = str(response.url)
    soup = BeautifulSoup(response.text, "html.parser")
    links = _extract_links(soup, final_url)

    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    title = clean_ai_text(soup.title.string.strip()) if soup.title and soup.title.string else ""
    text = clean_ai_text(soup.get_text(separator="\n", strip=True))
    return {
        "url": final_url,
        "title": title,
        "text": text[:15000],
        "links": links,
    }
