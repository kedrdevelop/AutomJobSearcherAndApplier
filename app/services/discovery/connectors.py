"""Fast algorithmic job connectors: JobSpy, Bundesagentur API, and ATS XML/JSON feeds."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import re
from typing import Any
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
import httpx

from app.services.discovery.filters import (
    is_aggregator_url,
    is_within_max_age,
    parse_iso_or_http_date,
)
from app.services.discovery.models import RawJobCandidate
from app.services.text_cleaner import clean_ai_text, clean_ai_url

BA_JOBSUCHE_URL = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
BA_API_KEY = "jobboerse-jobsuche"
LINKEDIN_GUEST_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"


def _safe_str(val: Any) -> str:
    """Safely convert pandas/JSON scalar values (including NaN/NaT/None) into clean text."""
    if val is None:
        return ""
    if isinstance(val, float) and val != val:  # NaN check
        return ""
    try:
        import pandas as pd

        if pd.isna(val):
            return ""
    except Exception:  # noqa: BLE001
        pass
    text = str(val).strip()
    return "" if text.lower() in {"nan", "nat", "none", "<na>"} else text


def map_jobspy_records(records: list[dict[str, Any]]) -> list[RawJobCandidate]:
    """Convert JobSpy DataFrame row dicts into normalized RawJobCandidate entries."""
    candidates: list[RawJobCandidate] = []
    for row in records:
        title = clean_ai_text(_safe_str(row.get("title")))
        company = clean_ai_text(_safe_str(row.get("company")))
        direct_url = clean_ai_url(_safe_str(row.get("job_url_direct")))
        board_url = clean_ai_url(_safe_str(row.get("job_url")))
        chosen_url = direct_url or board_url
        if not title or not chosen_url:
            continue

        pub_dt = parse_iso_or_http_date(row.get("date_posted"))
        site = _safe_str(row.get("site")) or "jobspy"
        is_direct = bool(direct_url) and not is_aggregator_url(direct_url)
        if not is_direct and not is_aggregator_url(chosen_url):
            is_direct = True

        candidates.append(
            RawJobCandidate(
                title=title,
                company=company,
                location=clean_ai_text(_safe_str(row.get("location"))),
                language="",
                description=clean_ai_text(_safe_str(row.get("description")))[:8000],
                apply_url=chosen_url,
                source_url=board_url or chosen_url,
                is_direct_link=is_direct,
                source_board=site.lower(),
                published_at=pub_dt,
                posted_at_label=pub_dt.strftime("%Y-%m-%d") if pub_dt else "",
            )
        )
    return candidates


def _clean_location_for_query(raw_loc: str) -> str:
    """Normalize profile locations like 'München, Deutschland' -> 'München' for API queries."""
    loc = (raw_loc or "").strip()
    if "(" in loc:
        loc = loc.split("(", 1)[0].strip()
    if "," in loc:
        loc = loc.split(",", 1)[0].strip()
    return loc


def parse_linkedin_guest_html(html: str) -> list[RawJobCandidate]:
    """Parse LinkedIn public guest job-search HTML without native DLL dependencies."""
    soup = BeautifulSoup(html or "", "html.parser")
    cards = soup.select("div.base-card, li")
    candidates: list[RawJobCandidate] = []
    seen_urls: set[str] = set()

    for card in cards:
        title_el = card.select_one("h3.base-search-card__title")
        link_el = card.select_one("a.base-card__full-link") or card.select_one("a[href]")
        if not title_el or not link_el:
            continue
        title = clean_ai_text(title_el.get_text(" ", strip=True)).strip()
        raw_url = clean_ai_url(str(link_el.get("href") or "").split("?")[0].strip())
        if not title or not raw_url.startswith("http") or raw_url in seen_urls:
            continue
        seen_urls.add(raw_url)

        sub_el = card.select_one("h4.base-search-card__subtitle")
        loc_el = card.select_one("span.job-search-card__location")
        time_el = card.select_one("time[datetime]") or card.select_one("time")

        company = clean_ai_text(sub_el.get_text(" ", strip=True)).strip() if sub_el else ""
        location = clean_ai_text(loc_el.get_text(" ", strip=True)).strip() if loc_el else ""
        dt_raw = time_el.get("datetime") if time_el else None
        pub_dt = parse_iso_or_http_date(dt_raw)

        candidates.append(
            RawJobCandidate(
                title=title,
                company=company,
                location=location,
                language="",
                description="",
                apply_url=raw_url,
                source_url=raw_url,
                is_direct_link=False,
                source_board="linkedin",
                published_at=pub_dt,
                posted_at_label=pub_dt.strftime("%Y-%m-%d") if pub_dt else "",
            )
        )
    return candidates


async def fetch_linkedin_guest_candidates(
    queries: list[str],
    locations: list[str],
    max_age_days: int,
    client: httpx.AsyncClient,
    search_country: str = "Germany",
) -> list[RawJobCandidate]:
    """Pure-Python fallback fetching LinkedIn public guest postings via `httpx` + `BeautifulSoup`."""
    clean_queries = [q.strip() for q in queries if q.strip()][:3]
    if not clean_queries:
        return []
    raw_locs = [_clean_location_for_query(loc) for loc in locations]
    clean_locs = list(dict.fromkeys([loc for loc in raw_locs if loc]))[:2] or (
        [search_country] if search_country else [""]
    )
    seconds = max(1, int(max_age_days)) * 86400

    async def _query_one(keyword: str, loc: str) -> list[RawJobCandidate]:
        params = {
            "keywords": keyword,
            "location": (search_country or "Remote") if loc.lower() == "remote" else loc,
            "f_TPR": f"r{seconds}",
            "start": 0,
        }
        try:
            resp = await client.get(LINKEDIN_GUEST_URL, params=params)
            if resp.status_code != 200:
                return []
            return parse_linkedin_guest_html(resp.text)
        except Exception:  # noqa: BLE001
            return []

    tasks = [_query_one(q, loc) for q in clean_queries for loc in clean_locs][:4]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    out: list[RawJobCandidate] = []
    for res in results:
        if isinstance(res, list):
            out.extend(res)
    return out


async def fetch_jobspy_candidates(
    queries: list[str],
    locations: list[str],
    max_age_days: int,
    results_per_query: int = 15,
    search_country: str = "Germany",
    client: httpx.AsyncClient | None = None,
) -> list[RawJobCandidate]:
    """Scrape LinkedIn/Indeed/Google via optional `python-jobspy`, falling back to pure-Python HTTP."""
    try:
        from jobspy import scrape_jobs
    except Exception:  # noqa: BLE001 — handles ImportError & Windows DLL Application Control blocks
        if client is not None:
            return await fetch_linkedin_guest_candidates(
                queries=queries,
                locations=locations,
                max_age_days=max_age_days,
                client=client,
                search_country=search_country,
            )
        return []

    hours_old = max(1, int(max_age_days)) * 24
    clean_queries = [q.strip() for q in queries if q.strip()][:3]
    if not clean_queries:
        return []
    raw_locs = [_clean_location_for_query(loc) for loc in locations]
    clean_locs = list(dict.fromkeys([loc for loc in raw_locs if loc]))[:2] or ([search_country] if search_country else [""])

    pairs: list[tuple[str, str]] = []
    for q in clean_queries:
        for loc in clean_locs:
            pairs.append((q, loc))
            if len(pairs) >= 4:
                break
        if len(pairs) >= 4:
            break

    def _run_one(search_term: str, loc: str) -> list[RawJobCandidate]:
        is_remote = loc.lower() == "remote"
        df = scrape_jobs(
            site_name=["linkedin", "indeed", "google"],
            search_term=search_term,
            location=(search_country or "Remote") if is_remote else loc,
            is_remote=is_remote,
            results_wanted=results_per_query,
            hours_old=hours_old,
            country_indeed=search_country or "Germany",
            linkedin_fetch_description=True,
            verbose=0,
        )
        if df is None or df.empty:
            return []
        return map_jobspy_records(df.to_dict(orient="records"))

    tasks = [asyncio.to_thread(_run_one, q, loc) for q, loc in pairs]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    collected: list[RawJobCandidate] = []
    for res in results:
        if isinstance(res, list):
            collected.extend(res)
    return collected


def parse_arbeitsagentur_payload(payload: dict[str, Any]) -> list[RawJobCandidate]:
    """Parse JSON from Bundesagentur für Arbeit Jobsuche REST API (v6 `ergebnisliste` & legacy)."""
    items = payload.get("ergebnisliste") or payload.get("stellenangebote") or []
    candidates: list[RawJobCandidate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("istGeringfuegigeBeschaeftigung") is True:
            continue
        title = clean_ai_text(
            str(item.get("stellenangebotsTitel") or item.get("titel") or item.get("beruf") or "")
        ).strip()
        if not title:
            continue
        company = clean_ai_text(str(item.get("firma") or item.get("arbeitgeber") or "")).strip()

        location_parts: list[str] = []
        lokationen = item.get("stellenlokationen") or []
        if isinstance(lokationen, list) and lokationen:
            adr = (lokationen[0] or {}).get("adresse") or {}
            location_parts = [str(adr.get("ort") or "").strip(), str(adr.get("region") or "").strip()]
        else:
            arbeitsort = item.get("arbeitsort") or {}
            location_parts = [
                str(arbeitsort.get("ort") or "").strip(),
                str(arbeitsort.get("region") or "").strip(),
            ]
        location = clean_ai_text(", ".join(p for p in location_parts if p))

        refnr = str(item.get("referenznummer") or item.get("refnr") or "").strip()
        ba_url = f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{refnr}" if refnr else ""
        ext_url = clean_ai_url(str(item.get("externeURL") or item.get("externeUrl") or "").strip())
        chosen_url = ext_url or ba_url
        if not chosen_url:
            continue

        veroeff_zeitraum = item.get("veroeffentlichungszeitraum") or {}
        pub_dt = parse_iso_or_http_date(
            item.get("datumErsteVeroeffentlichung")
            or veroeff_zeitraum.get("von")
            or item.get("aktuelleVeroeffentlichungsdatum")
            or item.get("aenderungsdatum")
            or item.get("modifikationsTimestamp")
        )
        is_direct = bool(ext_url) and not is_aggregator_url(ext_url)

        candidates.append(
            RawJobCandidate(
                title=title,
                company=company,
                location=location,
                language="de",
                description=clean_ai_text(str(item.get("hauptberuf") or item.get("beruf") or title)),
                apply_url=chosen_url,
                source_url=ba_url or chosen_url,
                is_direct_link=is_direct,
                source_board="arbeitsagentur",
                published_at=pub_dt,
                posted_at_label=pub_dt.strftime("%Y-%m-%d") if pub_dt else "",
            )
        )
    return candidates


async def fetch_arbeitsagentur_candidates(
    queries: list[str],
    locations: list[str],
    max_age_days: int,
    client: httpx.AsyncClient,
) -> list[RawJobCandidate]:
    """Query Bundesagentur für Arbeit REST API with strict `veroeffentlichtseit` filter."""
    clean_queries = [q.strip() for q in queries if q.strip()][:3]
    if not clean_queries:
        return []
    raw_locs = [_clean_location_for_query(loc) for loc in locations]
    clean_locs = list(
        dict.fromkeys([loc for loc in raw_locs if loc and loc.lower() != "remote"])
    )[:2] or [""]
    days_param = max(1, min(100, int(max_age_days)))
    headers = {"X-API-Key": BA_API_KEY, "Accept": "application/json"}

    async def _query_one(was: str, wo: str) -> list[RawJobCandidate]:
        params: dict[str, Any] = {
            "was": was,
            "veroeffentlichtseit": days_param,
            "size": 25,
            "page": 1,
        }
        if wo:
            params["wo"] = wo
        try:
            resp = await client.get(BA_JOBSUCHE_URL, params=params, headers=headers)
            if resp.status_code != 200:
                return []
            return parse_arbeitsagentur_payload(resp.json())
        except Exception:  # noqa: BLE001
            return []

    tasks = [
        _query_one(q, loc)
        for q in clean_queries
        for loc in clean_locs
    ][:4]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    out: list[RawJobCandidate] = []
    for res in results:
        if isinstance(res, list):
            out.extend(res)
    return out


def parse_personio_xml(xml_text: str, base_url: str, source_name: str = "") -> list[RawJobCandidate]:
    """Parse a public Personio XML job feed (`https://{company}.jobs.personio.de/xml`)."""
    parsed_base = urlparse(base_url)
    origin = f"{parsed_base.scheme or 'https'}://{parsed_base.netloc}"
    company_fallback = source_name or parsed_base.netloc.split(".")[0]
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    candidates: list[RawJobCandidate] = []
    for pos in root.findall(".//position"):
        job_id = (pos.findtext("id") or "").strip()
        title = clean_ai_text((pos.findtext("name") or "").strip())
        if not title or not job_id:
            continue
        office = clean_ai_text((pos.findtext("office") or "").strip())
        created_dt = parse_iso_or_http_date(pos.findtext("createdAt"))
        desc_parts = [
            clean_ai_text(re.sub(r"<[^>]+>", " ", (jd.findtext("value") or "")))
            for jd in pos.findall(".//jobDescription")
        ]
        description = " ".join(p for p in desc_parts if p)[:8000]
        url = clean_ai_url(f"{origin}/job/{job_id}")
        candidates.append(
            RawJobCandidate(
                title=title,
                company=clean_ai_text(company_fallback),
                location=office,
                language="",
                description=description,
                apply_url=url,
                source_url=url,
                is_direct_link=True,
                source_board="personio",
                published_at=created_dt,
                posted_at_label=created_dt.strftime("%Y-%m-%d") if created_dt else "",
            )
        )
    return candidates


async def _fetch_single_ats_source(
    source: dict[str, Any],
    max_age_days: int,
    client: httpx.AsyncClient,
) -> list[RawJobCandidate]:
    """Fetch public XML/JSON feed from a single saved ATS company URL."""
    raw_url = str(source.get("url") or "").strip()
    source_name = str(source.get("name") or "").strip()
    parsed = urlparse(raw_url)
    host = parsed.netloc.lower()
    now_utc = datetime.now(timezone.utc)
    found: list[RawJobCandidate] = []

    try:
        if "personio.de" in host or "personio.com" in host:
            if host in {"personio.de", "www.personio.de", "jobs.personio.de"}:
                return []
            xml_url = f"{parsed.scheme or 'https'}://{host}/xml"
            resp = await client.get(xml_url)
            if resp.status_code == 200 and "<position" in resp.text:
                found = parse_personio_xml(resp.text, xml_url, source_name)

        elif "greenhouse.io" in host:
            parts = [p for p in parsed.path.split("/") if p]
            if parts:
                token = parts[0]
                api_url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
                resp = await client.get(api_url)
                if resp.status_code == 200:
                    for item in resp.json().get("jobs") or []:
                        dt = parse_iso_or_http_date(item.get("updated_at") or item.get("first_published"))
                        job_url = clean_ai_url(str(item.get("absolute_url") or ""))
                        if not job_url or not item.get("title"):
                            continue
                        loc = clean_ai_text(str((item.get("location") or {}).get("name") or ""))
                        desc = clean_ai_text(re.sub(r"<[^>]+>", " ", str(item.get("content") or "")))[:8000]
                        found.append(
                            RawJobCandidate(
                                title=clean_ai_text(str(item["title"])),
                                company=clean_ai_text(source_name or token),
                                location=loc,
                                language="",
                                description=desc,
                                apply_url=job_url,
                                source_url=job_url,
                                is_direct_link=True,
                                source_board="greenhouse",
                                published_at=dt,
                                posted_at_label=dt.strftime("%Y-%m-%d") if dt else "",
                            )
                        )

        elif "lever.co" in host:
            parts = [p for p in parsed.path.split("/") if p]
            if parts:
                slug = parts[0]
                api_url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
                resp = await client.get(api_url)
                if resp.status_code == 200 and isinstance(resp.json(), list):
                    for item in resp.json():
                        dt = parse_iso_or_http_date(item.get("createdAt"))
                        job_url = clean_ai_url(str(item.get("hostedUrl") or ""))
                        if not job_url or not item.get("text"):
                            continue
                        cats = item.get("categories") or {}
                        found.append(
                            RawJobCandidate(
                                title=clean_ai_text(str(item["text"])),
                                company=clean_ai_text(source_name or slug),
                                location=clean_ai_text(str(cats.get("location") or "")),
                                language="",
                                description=clean_ai_text(str(item.get("descriptionPlain") or ""))[:8000],
                                apply_url=job_url,
                                source_url=job_url,
                                is_direct_link=True,
                                source_board="lever",
                                published_at=dt,
                                posted_at_label=dt.strftime("%Y-%m-%d") if dt else "",
                            )
                        )

        elif "ashbyhq.com" in host:
            parts = [p for p in parsed.path.split("/") if p]
            if parts:
                slug = parts[0]
                api_url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
                resp = await client.get(api_url)
                if resp.status_code == 200:
                    for item in resp.json().get("jobs") or []:
                        dt = parse_iso_or_http_date(item.get("publishedAt"))
                        job_url = clean_ai_url(str(item.get("jobUrl") or ""))
                        if not job_url or not item.get("title"):
                            continue
                        found.append(
                            RawJobCandidate(
                                title=clean_ai_text(str(item["title"])),
                                company=clean_ai_text(source_name or slug),
                                location=clean_ai_text(str(item.get("location") or "")),
                                language="",
                                description=clean_ai_text(str(item.get("descriptionPlain") or ""))[:8000],
                                apply_url=job_url,
                                source_url=job_url,
                                is_direct_link=True,
                                source_board="ashby",
                                published_at=dt,
                                posted_at_label=dt.strftime("%Y-%m-%d") if dt else "",
                            )
                        )
    except Exception:  # noqa: BLE001
        return []

    return [c for c in found if is_within_max_age(c.published_at, max_age_days, now=now_utc)]


async def fetch_ats_feed_candidates(
    enabled_sources: list[dict[str, Any]],
    max_age_days: int,
    client: httpx.AsyncClient,
) -> list[RawJobCandidate]:
    """Concurrently fetch structured ATS XML/JSON feeds for configured company sources."""
    if not enabled_sources:
        return []
    tasks = [_fetch_single_ats_source(src, max_age_days, client) for src in enabled_sources]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    out: list[RawJobCandidate] = []
    for res in results:
        if isinstance(res, list):
            out.extend(res)
    return out
