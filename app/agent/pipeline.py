"""Fast two-pass hybrid job discovery pipeline (algorithmic collection + single-batch Gemini ranking)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import ssl
from typing import Any

import httpx

from app.config import Settings
from app.services.database import Database, canonicalize_url
from app.services.discovery import (
    DEFAULT_RANK_MODEL,
    RawJobCandidate,
    deduplicate_against_db,
    fetch_arbeitsagentur_candidates,
    fetch_ats_feed_candidates,
    fetch_jobspy_candidates,
    is_within_max_age,
    matches_employment_constraints,
    matches_location_prefilter,
    matches_role_prefilter,
    rank_candidates_batch,
    resolve_direct_apply_url,
    run_second_pass_web_search,
)
from app.services.profile_store import ProfileStore
from app.services.task_runner import TaskRunner
from app.services.text_cleaner import clean_ai_text, clean_ai_url

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass


def _build_ssl_context() -> ssl.SSLContext | bool:
    """Use the OS native trust store when available so Windows certs validate cleanly."""
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:  # noqa: BLE001
        return True


def _clean_nested_value(value: Any, key: str | None = None) -> Any:
    """Recursively sanitize strings inside dict/list tool arguments while preserving URLs."""
    if isinstance(value, str):
        if key and (key == "url" or key.endswith("_url")):
            return clean_ai_url(value)
        return clean_ai_text(value)
    if isinstance(value, list):
        return [_clean_nested_value(item) for item in value]
    if isinstance(value, dict):
        return {k: _clean_nested_value(v, key=k) for k, v in value.items()}
    return value


def clean_agent_response_callback(callback_context: Any, llm_response: Any) -> Any:
    """Callback that cleans AI traces in every text part and function call."""
    _ = callback_context
    content = getattr(llm_response, "content", None)
    parts = getattr(content, "parts", None) if content is not None else None
    if not parts:
        return llm_response

    for part in parts:
        text = getattr(part, "text", None)
        if isinstance(text, str) and text:
            part.text = clean_ai_text(text)
        function_call = getattr(part, "function_call", None)
        if function_call is not None:
            args = getattr(function_call, "args", None)
            if isinstance(args, dict):
                function_call.args = _clean_nested_value(args)
    return llm_response


def _build_broadened_queries(
    roles: list[str],
    skills: list[str],
    existing_queries: list[str],
) -> list[str]:
    """Derive broader fallback keywords strictly from the user's profile roles and skills."""
    seen = {q.lower() for q in existing_queries}
    broad: list[str] = []
    for role in roles:
        tokens = [t for t in role.replace("/", " ").replace("&", " ").split() if len(t) >= 3]
        if len(tokens) >= 2:
            short = " ".join(tokens[:2])
            if short.lower() not in seen:
                broad.append(short)
                seen.add(short.lower())
    for skill in skills:
        clean_skill = skill.split("(")[0].strip()
        if clean_skill and len(clean_skill) >= 4 and clean_skill.lower() not in seen and len(broad) < 3:
            broad.append(clean_skill)
            seen.add(clean_skill.lower())
    return broad[:3]


async def run_discovery_pipeline(
    settings: Settings,
    db: Database,
    profile_store: ProfileStore,
    runner: TaskRunner,
    search_mode: str = "auto",
    max_jobs: int = 10,
    max_age_days: int = 2,
    only_direct_links: bool = False,
) -> dict[str, Any]:
    """Run two-pass hybrid discovery: algorithmic date-filtered collection -> DB dedup -> batch LLM ranking."""
    run_id = db.create_run("discover")
    try:
        api_key = os.getenv("GOOGLE_API_KEY", "").strip() or settings.google_api_key
        if not api_key:
            raise RuntimeError("GOOGLE_API_KEY is missing. Configure it in Settings or .env before running search.")

        profile = profile_store.load_profile()
        available_cvs = profile_store.list_cvs()
        ui_settings = db.get_settings()

        model_name = str(ui_settings.get("search_model") or DEFAULT_RANK_MODEL)
        search_country = str(ui_settings.get("search_country") or "Germany").strip()
        exclude_keywords = [
            str(k).strip() for k in (ui_settings.get("exclude_keywords") or []) if str(k).strip()
        ]
        location_aliases = ui_settings.get("location_aliases") or {}
        priorities = ui_settings.get("search_priorities") or {}
        targeting = profile.get("targeting", {})
        min_fit_score = int(targeting.get("min_fit_score") or 70)
        employment_type = str(targeting.get("employment_type") or "")
        roles = [str(r).strip() for r in (targeting.get("roles") or []) if str(r).strip()]
        extra_queries = [
            str(q).strip() for q in (ui_settings.get("search_queries") or []) if str(q).strip()
        ]
        queries = list(dict.fromkeys([*extra_queries, *roles]))
        if not queries:
            raise RuntimeError("Укажите целевые роли в Профиле или поисковые запросы в Настройках.")
        locations = [
            str(loc).strip() for loc in (targeting.get("locations") or []) if str(loc).strip()
        ]

        enabled_sources = db.list_sources(enabled_only=True)
        if search_mode == "sources_only" and not enabled_sources:
            msg = "Нет активных источников в Настройки -> Источники."
            await runner.publish("progress", msg)
            db.finish_run(run_id, "completed", msg)
            return {"saved_count": 0, "passes_used": 0, "summary": msg}

        seen_urls, seen_sigs = db.get_seen_signatures()
        excluded_urls: list[str] = list(seen_urls)
        excluded_titles: list[str] = []
        saved_matches: list[dict[str, Any]] = []

        skills = [str(s).strip() for s in (profile.get("skills") or []) if str(s).strip()]

        async def _filter_resolve_rank(
            raw_candidates: list[RawJobCandidate],
            client: httpx.AsyncClient,
            pass_num: int,
        ) -> list[dict[str, Any]]:
            # 1. Pre-filter old dates, wrong employment types, foreign locations, and unrelated roles (0 tokens)
            preliminary: list[RawJobCandidate] = []
            for cand in raw_candidates:
                if cand.published_at is not None and not is_within_max_age(cand.published_at, max_age_days):
                    continue
                if not matches_employment_constraints(cand.title, employment_type):
                    continue
                if not matches_location_prefilter(cand.location, locations, location_aliases):
                    continue
                if not matches_role_prefilter(cand.title, roles, skills, queries, exclude_keywords):
                    continue
                preliminary.append(cand)

            # 2. Deduplicate against SQLite before HTTP resolution
            unseen = deduplicate_against_db(preliminary, seen_urls, seen_sigs)
            if not unseen:
                return []

            # 3. Resolve direct apply URLs & missing page dates concurrently
            to_resolve = unseen[:35]
            await runner.publish(
                "progress",
                f"Проход {pass_num}: проверка дат и прямых ссылок для {len(to_resolve)} кандидатов...",
            )
            resolved = await asyncio.gather(
                *[resolve_direct_apply_url(c, client) for c in to_resolve],
                return_exceptions=True,
            )

            verified: list[RawJobCandidate] = []
            for item in resolved:
                if not isinstance(item, RawJobCandidate):
                    continue
                if not is_within_max_age(item.published_at, max_age_days):
                    continue
                if only_direct_links and not item.is_direct_link:
                    continue
                verified.append(item)

            verified = deduplicate_against_db(verified, seen_urls, seen_sigs)
            for c in verified:
                for u in (c.apply_url, c.source_url):
                    cu = canonicalize_url(u)
                    if cu:
                        seen_urls.add(cu)
                        excluded_urls.append(cu)
                sig = c.signature_key()
                if sig:
                    seen_sigs.add(sig)
                if c.title:
                    excluded_titles.append(c.title)

            if not verified:
                return []

            # 4. Single batch LLM ranking call
            await runner.publish(
                "progress",
                f"Проход {pass_num}: оценка {len(verified)} свежих вакансий моделью {model_name}...",
            )
            evaluations = await rank_candidates_batch(
                candidates=verified,
                profile=profile,
                available_cvs=available_cvs,
                priorities=priorities,
                model_name=model_name,
                api_key=api_key,
            )

            eval_by_idx = {ev["candidate_index"]: ev for ev in evaluations}
            # Persist highest-scoring candidates first up to max_jobs
            ranked_pairs = sorted(
                ((idx, cand, eval_by_idx.get(idx)) for idx, cand in enumerate(verified)),
                key=lambda x: (x[2]["fit_score"] if x[2] else -1),
                reverse=True,
            )

            pass_saved: list[dict[str, Any]] = []
            for _idx, cand, ev in ranked_pairs:
                if ev is None:
                    continue
                fit_score = int(ev["fit_score"])
                is_match = fit_score >= min_fit_score
                if is_match and len(saved_matches) + len(pass_saved) >= max_jobs:
                    continue

                job, created = db.upsert_job(
                    url=cand.apply_url,
                    title=cand.title,
                    company=cand.company,
                    location=cand.location,
                    language=ev.get("language") or cand.language or "de",
                    description=cand.description,
                    posted_at=cand.posted_at_label or cand.published_at_iso(),
                    is_direct_link=cand.is_direct_link,
                    source_url=cand.source_url,
                    source_board=cand.source_board,
                    published_at_iso=cand.published_at_iso(),
                )
                if not created:
                    continue

                updated = db.update_job(
                    job["id"],
                    {
                        "fit_score": fit_score,
                        "fit_reason": ev.get("fit_reason") or "",
                        "language": ev.get("language") or cand.language or "de",
                        "selected_cv_filename": ev.get("selected_cv_filename") or "",
                        "dealbreakers": ev.get("dealbreakers") or [],
                        "angles": ev.get("angles") or [],
                        "status": "evaluated" if is_match else "skipped",
                    },
                )
                if is_match and updated:
                    pass_saved.append(updated)
            return pass_saved

        async with httpx.AsyncClient(
            timeout=6.0,
            follow_redirects=True,
            verify=_build_ssl_context(),
            headers={"User-Agent": "Mozilla/5.0 (compatible; AutomJobSearcher/1.0)"},
        ) as client:
            # --- PASS 1 ---
            passes_used = 1
            await runner.publish(
                "progress",
                f"Проход 1: сбор вакансий строго за {max_age_days} дн. (модель: {model_name})...",
            )
            tasks_p1: list[Any] = [fetch_ats_feed_candidates(enabled_sources, max_age_days, client)]
            if search_mode != "sources_only":
                tasks_p1.append(
                    fetch_jobspy_candidates(
                        queries,
                        locations,
                        max_age_days,
                        search_country=search_country,
                        client=client,
                    )
                )
                tasks_p1.append(fetch_arbeitsagentur_candidates(queries, locations, max_age_days, client))

            raw_batches = await asyncio.gather(*tasks_p1, return_exceptions=True)
            pass1_raw: list[RawJobCandidate] = []
            for batch in raw_batches:
                if isinstance(batch, list):
                    pass1_raw.extend(batch)

            saved_matches.extend(await _filter_resolve_rank(pass1_raw, client, pass_num=1))

            # --- PASS 2 (automatic retry with excluded URLs if < 2 matches found) ---
            if search_mode != "sources_only" and len(saved_matches) < 2 and len(saved_matches) < max_jobs:
                passes_used = 2
                await runner.publish(
                    "progress",
                    f"Проход 2: найдено {len(saved_matches)} (< 2), ищу дополнительно через Google Search и синонимы (исключено {len(excluded_urls)} URL)...",
                )
                broad_queries = _build_broadened_queries(roles, skills, queries)
                p2_tasks: list[Any] = [
                    run_second_pass_web_search(
                        profile=profile,
                        excluded_urls=excluded_urls,
                        excluded_titles=excluded_titles,
                        max_age_days=max_age_days,
                        model_name=model_name,
                        api_key=api_key,
                        client=client,
                    )
                ]
                if broad_queries:
                    p2_tasks.append(
                        fetch_jobspy_candidates(
                            broad_queries,
                            locations,
                            max_age_days,
                            results_per_query=10,
                            search_country=search_country,
                            client=client,
                        )
                    )
                    p2_tasks.append(fetch_arbeitsagentur_candidates(broad_queries, locations, max_age_days, client))

                p2_batches = await asyncio.gather(*p2_tasks, return_exceptions=True)
                pass2_raw: list[RawJobCandidate] = []
                for batch in p2_batches:
                    if isinstance(batch, list):
                        pass2_raw.extend(batch)

                saved_matches.extend(await _filter_resolve_rank(pass2_raw, client, pass_num=2))

        for src in enabled_sources:
            db.mark_source_checked(src["id"])

        if not saved_matches:
            summary = f"На этот период ({max_age_days} дн.) больше нет новых подходящих вакансий."
        else:
            summary = (
                f"Найдено {len(saved_matches)} новых подходящих вакансий за {max_age_days} дн. "
                f"(проходов: {passes_used}, модель: {model_name})."
            )
        await runner.publish("progress", summary)
        db.finish_run(run_id, "completed", summary)
        return {
            "saved_count": len(saved_matches),
            "passes_used": passes_used,
            "summary": summary,
        }
    except Exception as exc:  # noqa: BLE001
        db.finish_run(run_id, "failed", str(exc))
        raise
