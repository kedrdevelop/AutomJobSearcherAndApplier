"""On-demand temporary PDF rendering via HTML template and Chromium Print-to-PDF."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
import sys
import tempfile
from typing import Any, AsyncIterator

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.async_api import async_playwright

from app.services.text_cleaner import clean_ai_text


def render_cover_letter_html(
    templates_dir: Path,
    profile: dict[str, Any],
    job: dict[str, Any],
) -> str:
    """Render cover letter HTML from template with AI-cleaned text."""
    env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("documents/cover_letter.html")
    personal = profile.get("personal", {})
    documents = profile.get("documents", {})

    raw_letter = clean_ai_text(job.get("cover_letter_text") or "")
    paragraphs = [p.strip() for p in raw_letter.splitlines() if p.strip()]

    return template.render(
        full_name=personal.get("full_name", ""),
        email=personal.get("email", ""),
        phone=personal.get("phone", ""),
        location=personal.get("location", ""),
        linkedin=personal.get("linkedin", ""),
        portfolio=personal.get("portfolio", ""),
        company=job.get("company", ""),
        role_title=job.get("title", ""),
        language=job.get("language") or documents.get("default_language", "en"),
        date_str=date.today().strftime("%d.%m.%Y"),
        accent_color=documents.get("accent_color", "#B55239"),
        paragraphs=paragraphs,
    )


async def _html_to_pdf_bytes_impl(html: str) -> bytes:
    """Print HTML to an A4 PDF byte buffer using headless Chromium."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.set_content(html, wait_until="load")
            pdf_bytes = await page.pdf(
                format="A4",
                print_background=True,
                margin={"top": "18mm", "bottom": "18mm", "left": "20mm", "right": "20mm"},
            )
            return pdf_bytes
        finally:
            await browser.close()


async def html_to_pdf_bytes(html: str) -> bytes:
    """Run Playwright Print-to-PDF inside a ProactorEventLoop when on Windows SelectorEventLoop."""
    if sys.platform == "win32" and not isinstance(asyncio.get_running_loop(), asyncio.ProactorEventLoop):
        return await asyncio.to_thread(
            lambda: asyncio.run(_html_to_pdf_bytes_impl(html), loop_factory=asyncio.ProactorEventLoop)
        )
    return await _html_to_pdf_bytes_impl(html)


async def render_cover_letter_pdf_bytes(
    templates_dir: Path,
    profile: dict[str, Any],
    job: dict[str, Any],
) -> bytes:
    """Render a job's cover letter text directly into temporary PDF bytes."""
    html = render_cover_letter_html(templates_dir, profile, job)
    return await html_to_pdf_bytes(html)


@asynccontextmanager
async def temporary_cover_letter_pdf(
    templates_dir: Path,
    profile: dict[str, Any],
    job: dict[str, Any],
    filename: str = "Cover_Letter.pdf",
) -> AsyncIterator[Path]:
    """Create a temporary PDF file for form uploads and delete it automatically on exit."""
    pdf_bytes = await render_cover_letter_pdf_bytes(templates_dir, profile, job)
    with tempfile.TemporaryDirectory(prefix="automjob_pdf_") as tmp_dir:
        pdf_path = Path(tmp_dir) / filename
        pdf_path.write_bytes(pdf_bytes)
        yield pdf_path
