"""Unit tests for strict algorithmic date filters, URL canonicalization, and direct-link extraction."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx

from app.services.database import canonicalize_url
from app.services.discovery.filters import (
    deduplicate_against_db,
    extract_page_date_and_direct_url,
    is_aggregator_url,
    is_within_max_age,
    matches_employment_constraints,
    matches_location_prefilter,
    matches_role_prefilter,
    resolve_direct_apply_url,
)
from app.services.discovery.models import RawJobCandidate


def test_canonicalize_url_strips_tracking_but_preserves_double_hyphens() -> None:
    raw = "https://www.stepstone.de/stellenangebote--Junior-Content-Manager--14002391-inline.html?utm_source=google&fbclid=xyz"
    assert (
        canonicalize_url(raw)
        == "https://www.stepstone.de/stellenangebote--Junior-Content-Manager--14002391-inline.html"
    )


def test_strict_max_age_cutoff_rejects_old_or_missing_dates() -> None:
    now = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    fresh_1d = now - timedelta(days=1)
    fresh_2d = now - timedelta(days=2)
    stale_5d = now - timedelta(days=5)

    assert is_within_max_age(fresh_1d, max_age_days=2, now=now) is True
    assert is_within_max_age(fresh_2d, max_age_days=2, now=now) is True
    assert is_within_max_age(stale_5d, max_age_days=2, now=now) is False
    assert is_within_max_age(None, max_age_days=2, now=now) is False


def test_matches_employment_constraints_rejects_non_vollzeit_roles() -> None:
    assert matches_employment_constraints("Werkstudent Content Creator (m/w/d)", "Vollzeit") is False
    assert matches_employment_constraints("Praktikum Social Media (w/m/d)", "Vollzeit") is False
    assert matches_employment_constraints("Minijob Video Editor", "Vollzeit") is False
    assert matches_employment_constraints("Junior Content Creator (m/w/d)", "Vollzeit") is True


def test_matches_location_and_role_prefilters() -> None:
    targets = ["München, Deutschland", "Augsburg, Deutschland", "Remote (Deutschland)"]
    aliases = {"münchen": ["munich", "muenchen"], "deutschland": ["germany"]}
    assert matches_location_prefilter("Munich, Germany", targets, aliases) is True
    assert matches_location_prefilter("München, BY, Germany", targets, aliases) is True
    assert matches_location_prefilter("Augsburg", targets, aliases) is True
    assert matches_location_prefilter("Remote (Deutschland)", targets, aliases) is True
    assert matches_location_prefilter("Bangalore, India", targets, aliases) is False
    assert matches_location_prefilter("New York, US, New York", targets, aliases) is False
    assert matches_location_prefilter("Region Österreich", targets, aliases) is False

    # Dynamic role matching adapts to any profile (content creator OR Python developer)
    assert matches_role_prefilter("Social Media Content Creator (m/w/d)", ["Content Creator"], ["Reels"]) is True
    assert matches_role_prefilter("Junior Media Specialist (w/m/d)", ["Junior Media Specialist"], []) is True
    assert matches_role_prefilter("Senior Value Engineer - Banking", ["Content Creator"], []) is False
    assert matches_role_prefilter("Staff Data Engineer", ["Content Creator"], []) is False
    assert matches_role_prefilter("Senior Content Creator", ["Content Creator"], [], exclude_keywords=["Senior"]) is False
    assert matches_role_prefilter("Backend Python Developer", ["Backend Python Developer"], ["FastAPI"]) is True
    assert matches_role_prefilter("Content Creator", ["Backend Python Developer"], ["FastAPI"]) is False


def test_extract_page_date_and_direct_url_from_json_ld_and_apply_button() -> None:
    html = """
    <html>
      <head>
        <script type="application/ld+json">
          {"@type": "JobPosting", "datePosted": "2026-12-10T09:00:00Z"}
        </script>
      </head>
      <body>
        <a href="https://studio-munich.jobs.personio.de/job/98765">Jetzt bewerben</a>
      </body>
    </html>
    """
    pub_dt, direct = extract_page_date_and_direct_url(
        html,
        final_url="https://www.linkedin.com/jobs/view/123456",
        headers={},
    )
    assert pub_dt == datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
    assert direct == "https://studio-munich.jobs.personio.de/job/98765"
    assert is_aggregator_url("https://www.linkedin.com/jobs/view/123") is True
    assert is_aggregator_url("https://studio-munich.jobs.personio.de/job/98765") is False


def test_deduplicate_against_db_prefers_direct_links_and_drops_seen() -> None:
    seen_urls = {canonicalize_url("https://seen.de/job/1?utm_campaign=abc")}
    seen_sigs = {"seencompany|seenrole"}

    agg = RawJobCandidate(
        title="Content Creator",
        company="Matter GmbH",
        location="München",
        language="de",
        description="",
        apply_url="https://www.linkedin.com/jobs/view/555",
        source_url="https://www.linkedin.com/jobs/view/555",
        is_direct_link=False,
        source_board="linkedin",
    )
    direct = RawJobCandidate(
        title="Content Creator",
        company="Matter GmbH",
        location="München",
        language="de",
        description="",
        apply_url="https://matter.jobs.personio.de/job/555",
        source_url="https://matter.jobs.personio.de/job/555",
        is_direct_link=True,
        source_board="personio",
    )
    already_seen = RawJobCandidate(
        title="New Title",
        company="Other",
        location="München",
        language="de",
        description="",
        apply_url="https://seen.de/job/1",
        source_url="https://seen.de/job/1",
        is_direct_link=True,
        source_board="direct",
    )

    out = deduplicate_against_db([agg, direct, already_seen], seen_urls, seen_sigs)
    assert len(out) == 1
    assert out[0].apply_url == "https://matter.jobs.personio.de/job/555"


def test_resolve_direct_apply_url_upgrades_aggregator_via_mock_transport() -> None:
    import asyncio

    def _handler(request: httpx.Request) -> httpx.Response:
        html = '<html><body><a href="https://acme.jobs.personio.de/job/42">Apply on company site</a></body></html>'
        return httpx.Response(200, text=html, headers={"Last-Modified": "Thu, 10 Dec 2026 08:00:00 GMT"})

    cand = RawJobCandidate(
        title="Creator",
        company="Acme",
        location="München",
        language="de",
        description="",
        apply_url="https://de.indeed.com/viewjob?jk=abc",
        source_url="https://de.indeed.com/viewjob?jk=abc",
        is_direct_link=False,
        source_board="indeed",
    )

    async def _run() -> RawJobCandidate:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            return await resolve_direct_apply_url(cand, client)

    resolved = asyncio.run(_run())
    assert resolved.is_direct_link is True
    assert resolved.apply_url == "https://acme.jobs.personio.de/job/42"
    assert resolved.published_at is not None
