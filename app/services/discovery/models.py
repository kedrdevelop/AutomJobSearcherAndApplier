"""Data models for fast multi-source job discovery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re


@dataclass(slots=True)
class RawJobCandidate:
    """Normalized vacancy candidate collected before batch LLM ranking."""

    title: str
    company: str
    location: str
    language: str
    description: str
    apply_url: str
    source_url: str
    is_direct_link: bool
    source_board: str
    published_at: datetime | None = None
    posted_at_label: str = ""

    def published_at_iso(self) -> str:
        """Return UTC ISO-8601 timestamp if publication date is known."""
        if self.published_at is None:
            return ""
        dt = self.published_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()

    def signature_key(self) -> str:
        """Normalized `company|title` deduplication key."""
        comp = re.sub(r"[^a-z0-9]+", "", self.company.lower())
        ttl = re.sub(r"[^a-z0-9]+", "", self.title.lower())
        return f"{comp}|{ttl}" if comp and ttl else ""
