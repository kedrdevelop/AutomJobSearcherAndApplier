"""Algorithmic job discovery, filtering, direct-link resolution, and batch Gemini ranking."""

from app.services.discovery.connectors import (
    fetch_arbeitsagentur_candidates,
    fetch_ats_feed_candidates,
    fetch_jobspy_candidates,
    map_jobspy_records,
    parse_arbeitsagentur_payload,
    parse_personio_xml,
)
from app.services.discovery.filters import (
    AGGREGATOR_HOSTS,
    deduplicate_against_db,
    extract_page_date_and_direct_url,
    is_aggregator_url,
    is_within_max_age,
    matches_employment_constraints,
    matches_location_prefilter,
    matches_role_prefilter,
    parse_iso_or_http_date,
    resolve_direct_apply_url,
    unwrap_redirect_query,
)
from app.services.discovery.models import RawJobCandidate
from app.services.discovery.ranker import (
    DEFAULT_RANK_MODEL,
    rank_candidates_batch,
    run_second_pass_web_search,
)

__all__ = [
    "AGGREGATOR_HOSTS",
    "DEFAULT_RANK_MODEL",
    "RawJobCandidate",
    "deduplicate_against_db",
    "extract_page_date_and_direct_url",
    "fetch_arbeitsagentur_candidates",
    "fetch_ats_feed_candidates",
    "fetch_jobspy_candidates",
    "is_aggregator_url",
    "is_within_max_age",
    "map_jobspy_records",
    "matches_employment_constraints",
    "matches_location_prefilter",
    "matches_role_prefilter",
    "parse_arbeitsagentur_payload",
    "parse_iso_or_http_date",
    "parse_personio_xml",
    "rank_candidates_batch",
    "resolve_direct_apply_url",
    "run_second_pass_web_search",
    "unwrap_redirect_query",
]
