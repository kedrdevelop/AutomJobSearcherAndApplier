"""On-demand temporary cover letter PDF helper for agent upload workflows."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from app.services.pdf_renderer import temporary_cover_letter_pdf


@asynccontextmanager
async def create_temp_cover_letter_pdf(
    templates_dir: Path,
    profile: dict[str, Any],
    job: dict[str, Any],
) -> AsyncIterator[Path]:
    """Yield a temporary cover-letter PDF rendered via Chromium Print-to-PDF."""
    async with temporary_cover_letter_pdf(templates_dir, profile, job) as pdf_path:
        yield pdf_path
