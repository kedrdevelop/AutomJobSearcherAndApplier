"""Deterministic algorithmic filters, date checks, and direct-link resolution."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import json
import re
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup
import httpx

from app.services.database import canonicalize_url
from app.services.discovery.models import RawJobCandidate
from app.services.text_cleaner import clean_ai_url

AGGREGATOR_HOSTS = {
    "linkedin.com",
    "indeed.com",
    "stepstone.de",
    "xing.com",
    "arbeitsagentur.de",
    "glassdoor.com",
    "glassdoor.de",
    "ziprecruiter.com",
    "monster.de",
    "stellenanzeigen.de",
    "kimeta.de",
    "jobware.de",
    "google.com",
    "google.de",
}

DIRECT_ATS_HOSTS = (
    "personio.de",
    "personio.com",
    "join.com",
    "greenhouse.io",
    "lever.co",
    "recruitee.com",
    "ashbyhq.com",
    "softgarden.io",
    "workwise.io",
    "smartrecruiters.com",
    "myworkdayjobs.com",
    "workday.com",
)

NON_VOLLZEIT_PATTERN = re.compile(
    r"\b(praktikum|praktikant(?:in)?|werkstudent(?:in)?|working\s+student|minijob|ausbildung|azubi|aushilfe|volontariat|intern(?:ship)?)\b",
    flags=re.IGNORECASE,
)

EXTERNAL_APPLY_TEXT_RE = re.compile(
    r"(bewerben|apply|zur\s+bewerbung|company\s+site|unternehmenswebsite|externe|direkt\s+bewerben)",
    flags=re.IGNORECASE,
)


def is_aggregator_url(url: str) -> bool:
    """Return True when the URL belongs to a job board aggregator rather than an employer/ATS."""
    host = urlparse((url or "").strip()).netloc.lower()
    if not host:
        return True
    return any(host == agg or host.endswith(f".{agg}") for agg in AGGREGATOR_HOSTS)


def unwrap_redirect_query(url: str) -> str:
    """Extract target external URL from common redirect query params (`url=`, `u=`, `q=`)."""
    cleaned = clean_ai_url(url)
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    params = parse_qs(parsed.query)
    for key in ("url", "u", "q", "dest", "redirect", "target"):
        vals = params.get(key)
        if vals and vals[0].startswith(("http://", "https://")):
            return clean_ai_url(vals[0])
    return cleaned


def parse_iso_or_http_date(raw: Any) -> datetime | None:
    """Parse ISO-8601, date-only strings, epoch ms, or HTTP RFC-2822 dates into UTC datetime."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=timezone.utc) if raw.tzinfo is None else raw.astimezone(timezone.utc)
    if isinstance(raw, (int, float)):
        ts = float(raw)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (OSError, OverflowError, ValueError):
            return None

    text = str(raw).strip()
    if not text or text.lower() in {"nan", "nat", "none"}:
        return None

    iso_candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass

    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:10], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue

    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def is_within_max_age(
    published_at: datetime | None,
    max_age_days: int,
    now: datetime | None = None,
) -> bool:
    """Strict algorithmic cutoff: keep only postings strictly within `max_age_days`."""
    if published_at is None:
        return False
    days = max(1, int(max_age_days))
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    pub_utc = (
        published_at.replace(tzinfo=timezone.utc)
        if published_at.tzinfo is None
        else published_at.astimezone(timezone.utc)
    )
    # Give a small 2-hour grace window so date-only `YYYY-MM-DD` stamps at 00:00 UTC count cleanly.
    return (now_utc - pub_utc) <= timedelta(days=days, hours=2)


def matches_employment_constraints(title: str, employment_type: str = "") -> bool:
    """Reject internships/working-student/minijob titles when candidate targets Vollzeit/full-time."""
    emp = (employment_type or "").lower()
    if "vollzeit" in emp or "full-time" in emp or "full time" in emp:
        if NON_VOLLZEIT_PATTERN.search(title or ""):
            return False
    return True


def _fold_umlauts(text: str) -> str:
    """Fold German umlauts/sharp-s so `München` matches `Muenchen`/`Munchen` generically."""
    return (
        text.lower()
        .replace("ä", "ae")
        .replace("ö", "oe")
        .replace("ü", "ue")
        .replace("ß", "ss")
    )


def _expand_location_term(term: str, location_aliases: dict[str, list[str]] | None = None) -> set[str]:
    """Expand a single city/country token using umlaut folding and configurable aliases."""
    clean = term.strip().lower()
    if not clean:
        return set()
    variants = {clean, _fold_umlauts(clean)}
    if location_aliases:
        for key, aliases in location_aliases.items():
            key_l = str(key).strip().lower()
            alias_list = [str(a).strip().lower() for a in (aliases or []) if str(a).strip()]
            group = {key_l, _fold_umlauts(key_l), *alias_list, *(_fold_umlauts(a) for a in alias_list)}
            if clean in group or _fold_umlauts(clean) in group:
                variants.update(group)
    return {v for v in variants if v}


def matches_location_prefilter(
    candidate_location: str,
    target_locations: list[str],
    location_aliases: dict[str, list[str]] | None = None,
) -> bool:
    """Filter vacancies dynamically against user-configured `target_locations` and `location_aliases`."""
    if not target_locations:
        return True
    loc_lower = (candidate_location or "").strip().lower()
    if not loc_lower:
        return True
    loc_folded = _fold_umlauts(loc_lower)

    allows_remote = any("remote" in raw.lower() for raw in target_locations)
    city_variants: set[str] = set()
    country_variants: set[str] = set()

    for raw_loc in target_locations:
        parts = [p.strip() for p in re.split(r"[,()]+", raw_loc) if p.strip()]
        if not parts:
            continue
        first = parts[0].lower()
        if first != "remote":
            city_variants.update(_expand_location_term(first, location_aliases))
        for extra in parts[1:]:
            if extra.lower() != "remote":
                country_variants.update(_expand_location_term(extra, location_aliases))

    if any(tok in loc_lower or tok in loc_folded for tok in city_variants):
        return True

    if allows_remote and any(tok in loc_lower for tok in ("remote", "homeoffice", "home office", "hybrid")):
        if not country_variants:
            return True
        if any(tok in loc_lower or tok in loc_folded for tok in country_variants):
            return True
        # Plain "Remote" with no conflicting foreign country token is allowed.
        if "," not in loc_lower and "(" not in loc_lower:
            return True

    return False


def matches_role_prefilter(
    title: str,
    target_roles: list[str] | None = None,
    skills: list[str] | None = None,
    search_queries: list[str] | None = None,
    exclude_keywords: list[str] | None = None,
) -> bool:
    """Filter vacancies dynamically using only profile roles/skills, search queries, and user exclusions."""
    ttl = (title or "").strip()
    if not ttl:
        return False
    ttl_lower = ttl.lower()

    for banned in exclude_keywords or []:
        b = str(banned).strip().lower()
        if b and re.search(rf"\b{re.escape(b)}\b", ttl_lower):
            return False

    generic_modifiers = {
        "junior",
        "senior",
        "mid",
        "lead",
        "head",
        "manager",
        "specialist",
        "associate",
        "intern",
        "trainee",
        "werkstudent",
        "vollzeit",
        "teilzeit",
    }
    dynamic_tokens: set[str] = set()
    for item in [*(target_roles or []), *(search_queries or []), *(skills or [])]:
        for tok in re.findall(r"[a-zäöüß0-9]{3,}", str(item).lower()):
            if tok in generic_modifiers:
                continue
            dynamic_tokens.add(tok)
            if len(tok) >= 6:
                dynamic_tokens.add(tok[:5])

    if not dynamic_tokens:
        return True
    return any(tok in ttl_lower for tok in dynamic_tokens)


def _scan_json_ld_for_job(node: Any) -> tuple[datetime | None, str | None]:
    """Recursively look for Schema.org JobPosting `datePosted` and external apply URL."""
    if isinstance(node, list):
        for item in node:
            dt, ext = _scan_json_ld_for_job(item)
            if dt or ext:
                return dt, ext
        return None, None
    if not isinstance(node, dict):
        return None, None

    node_type = str(node.get("@type") or "").lower()
    if "jobposting" in node_type or "datePosted" in node:
        dt = parse_iso_or_http_date(node.get("datePosted"))
        ext_url = None
        for key in ("directApplyUrl", "applicationContact", "url"):
            val = node.get(key)
            if isinstance(val, str) and val.startswith("http") and not is_aggregator_url(val):
                ext_url = clean_ai_url(val)
                break
        if not ext_url and isinstance(node.get("hiringOrganization"), dict):
            same_as = node["hiringOrganization"].get("sameAs")
            if isinstance(same_as, str) and same_as.startswith("http") and not is_aggregator_url(same_as):
                # Only keep sameAs if it looks like a careers URL, not a bare homepage.
                if any(seg in same_as.lower() for seg in ("career", "karriere", "job", "stellen")):
                    ext_url = clean_ai_url(same_as)
        return dt, ext_url

    if "@graph" in node:
        return _scan_json_ld_for_job(node["@graph"])
    return None, None


def extract_page_date_and_direct_url(
    html: str,
    final_url: str,
    headers: dict[str, str] | None = None,
) -> tuple[datetime | None, str | None]:
    """Extract publication timestamp (JSON-LD/meta/Last-Modified) and direct employer URL."""
    direct_url: str | None = None
    clean_final = clean_ai_url(final_url)
    if clean_final and not is_aggregator_url(clean_final):
        direct_url = clean_final

    soup = BeautifulSoup(html or "", "html.parser")
    published_at: datetime | None = None

    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw_json = (script.string or script.get_text() or "").strip()
        if not raw_json:
            continue
        try:
            payload = json.loads(raw_json)
        except json.JSONDecodeError:
            continue
        dt, ld_url = _scan_json_ld_for_job(payload)
        if dt and not published_at:
            published_at = dt
        if ld_url and not direct_url:
            direct_url = ld_url

    if not published_at:
        for meta_name in ("article:published_time", "datePosted", "pubdate", "date", "og:updated_time"):
            tag = soup.find("meta", attrs={"property": meta_name}) or soup.find("meta", attrs={"name": meta_name})
            if tag and tag.get("content"):
                published_at = parse_iso_or_http_date(tag["content"])
                if published_at:
                    break

    if not published_at and headers:
        for hdr_key in ("last-modified", "Last-Modified"):
            if hdr_key in headers:
                published_at = parse_iso_or_http_date(headers[hdr_key])
                if published_at:
                    break

    if not direct_url:
        for anchor in soup.find_all("a", href=True):
            href = unwrap_redirect_query(urljoin(clean_final or "", str(anchor["href"])))
            if not href.startswith(("http://", "https://")) or is_aggregator_url(href):
                continue
            host = urlparse(href).netloc.lower()
            text = anchor.get_text(" ", strip=True)
            if any(ats in host for ats in DIRECT_ATS_HOSTS) or EXTERNAL_APPLY_TEXT_RE.search(text):
                direct_url = href
                break

    return published_at, direct_url


async def resolve_direct_apply_url(
    candidate: RawJobCandidate,
    client: httpx.AsyncClient,
) -> RawJobCandidate:
    """Resolve aggregator links to direct employer application URLs when possible."""
    current = clean_ai_url(candidate.apply_url or candidate.source_url)
    if candidate.is_direct_link and current and not is_aggregator_url(current):
        candidate.apply_url = current
        return candidate

    target = current or clean_ai_url(candidate.source_url)
    if not target:
        return candidate

    try:
        resp = await client.get(target)
        final_url = unwrap_redirect_query(str(resp.url))
        page_dt, direct = extract_page_date_and_direct_url(
            resp.text if resp.status_code < 400 else "",
            final_url,
            dict(resp.headers),
        )
        if candidate.published_at is None and page_dt is not None:
            candidate.published_at = page_dt
            if not candidate.posted_at_label:
                candidate.posted_at_label = page_dt.strftime("%Y-%m-%d")
        if direct and not is_aggregator_url(direct):
            candidate.apply_url = direct
            candidate.is_direct_link = True
        elif final_url and not is_aggregator_url(final_url):
            candidate.apply_url = final_url
            candidate.is_direct_link = True
    except Exception:  # noqa: BLE001
        pass
    return candidate


def deduplicate_against_db(
    candidates: list[RawJobCandidate],
    seen_urls: set[str],
    seen_signatures: set[str],
) -> list[RawJobCandidate]:
    """Filter out candidates already stored in SQLite or duplicated across connectors."""
    local_urls = set(seen_urls)
    local_sigs = set(seen_signatures)
    # Prefer direct-link candidates when duplicates exist within the same batch.
    ordered = sorted(candidates, key=lambda c: (0 if c.is_direct_link else 1))
    unique: list[RawJobCandidate] = []
    for cand in ordered:
        canon_apply = canonicalize_url(cand.apply_url)
        canon_src = canonicalize_url(cand.source_url)
        sig = cand.signature_key()
        if canon_apply and canon_apply in local_urls:
            continue
        if canon_src and canon_src in local_urls:
            continue
        if sig and sig in local_sigs:
            continue
        if canon_apply:
            local_urls.add(canon_apply)
        if canon_src:
            local_urls.add(canon_src)
        if sig:
            local_sigs.add(sig)
        unique.append(cand)
    return unique
