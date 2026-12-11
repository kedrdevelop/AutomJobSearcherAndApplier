"""Single-batch Gemini API ranker and second-pass google_search fallback."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import re
from typing import Any

import httpx

from app.services.database import DEFAULT_SEARCH_PRIORITIES
from app.services.discovery.filters import (
    extract_page_date_and_direct_url,
    is_aggregator_url,
    is_within_max_age,
    unwrap_redirect_query,
)
from app.services.discovery.models import RawJobCandidate
from app.services.text_cleaner import clean_ai_text, clean_ai_url

DEFAULT_RANK_MODEL = "gemini-3.5-flash-lite"


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object from model output, handling fenced blocks cleanly."""
    text = (raw_text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            raise ValueError("Model returned non-JSON response.")
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object.")
    return parsed


def _rank_candidates_sync(
    candidates: list[RawJobCandidate],
    profile: dict[str, Any],
    available_cvs: list[dict[str, Any]],
    priorities: dict[str, Any],
    model_name: str,
    api_key: str,
) -> list[dict[str, Any]]:
    from google import genai
    from google.genai import types

    weights = {**DEFAULT_SEARCH_PRIORITIES, **priorities}
    targeting = profile.get("targeting", {})
    app_details = profile.get("application_details", {})
    compact_candidates = [
        {
            "candidate_index": idx,
            "title": cand.title,
            "company": cand.company,
            "location": cand.location,
            "source_board": cand.source_board,
            "is_direct_link": cand.is_direct_link,
            "posted_at": cand.posted_at_label or cand.published_at_iso(),
            "description": cand.description[:1200],
        }
        for idx, cand in enumerate(candidates[:40])
    ]
    cv_summary = [
        {
            "filename": c.get("filename"),
            "label": c.get("label"),
            "language": c.get("language"),
            "target_roles": c.get("target_roles"),
        }
        for c in available_cvs
    ]

    prompt_payload = {
        "candidate_profile": {
            "roles": targeting.get("roles", []),
            "locations": targeting.get("locations", []),
            "employment_type": targeting.get("employment_type", ""),
            "target_languages": targeting.get("languages", []),
            "languages_spoken": profile.get("languages_spoken", []),
            "skills": profile.get("skills", []),
            "application_details": app_details,
            "summary": profile.get("summary", ""),
        },
        "priority_weights_1_to_10": weights,
        "available_cvs": cv_summary,
        "candidates": compact_candidates,
    }

    instruction = (
        "Ты строгий карьерный аналитик. Оцени СРАЗУ ВСЕ вакансии из `candidates` относительно профиля кандидата.\n"
        "Применяй веса из `priority_weights_1_to_10`:\n"
        "- `direct_company_weight`: добавляй/вычитай балл за `is_direct_link=true` против агрегаторов.\n"
        "- `role_fit_weight`, `location_weight`, `language_fit_weight`: строго учитывай требования языка (например, если у кандидата Deutsch B2, а вакансия жёстко требует Muttersprache/C2, либо требуются водительские права которых нет — снижай score и пиши в `dealbreakers`).\n"
        "- Не переоценивай релевантность: слабые/неподходящие позиции оценивай ниже 70.\n"
        "- Поле `fit_reason` пиши кратко, по делу и НА РУССКОМ ЯЗЫКЕ (1-2 предложения: почему подходит или какой стоп-фактор).\n"
        "Верни ТОЛЬКО JSON формата:\n"
        '{"evaluations": [{"candidate_index": 0, "fit_score": 88, "fit_reason": "...", "language": "de", "dealbreakers": [], "angles": [], "selected_cv_filename": "..."}]}'
    )

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model_name or DEFAULT_RANK_MODEL,
        contents=instruction + "\n\nDATA:\n" + json.dumps(prompt_payload, ensure_ascii=False),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2,
        ),
    )
    parsed = _parse_json_object(str(getattr(response, "text", "") or ""))
    evaluations = parsed.get("evaluations") or []
    cleaned: list[dict[str, Any]] = []
    for item in evaluations:
        if not isinstance(item, dict) or item.get("candidate_index") is None:
            continue
        cleaned.append(
            {
                "candidate_index": int(item["candidate_index"]),
                "fit_score": max(0, min(100, int(item.get("fit_score") or 0))),
                "fit_reason": clean_ai_text(str(item.get("fit_reason") or "")).strip(),
                "language": clean_ai_text(str(item.get("language") or "")).strip().lower(),
                "dealbreakers": [clean_ai_text(str(d)) for d in (item.get("dealbreakers") or [])],
                "angles": [clean_ai_text(str(a)) for a in (item.get("angles") or [])],
                "selected_cv_filename": clean_ai_text(str(item.get("selected_cv_filename") or "")).strip(),
            }
        )
    return cleaned


async def rank_candidates_batch(
    candidates: list[RawJobCandidate],
    profile: dict[str, Any],
    available_cvs: list[dict[str, Any]],
    priorities: dict[str, Any],
    model_name: str,
    api_key: str,
) -> list[dict[str, Any]]:
    """Evaluate all pre-filtered candidates in a single fast Gemini API call."""
    if not candidates or not api_key:
        return []
    return await asyncio.to_thread(
        _rank_candidates_sync,
        candidates,
        profile,
        available_cvs,
        priorities,
        model_name or DEFAULT_RANK_MODEL,
        api_key,
    )


def _second_pass_search_sync(
    profile: dict[str, Any],
    excluded_urls: list[str],
    excluded_titles: list[str],
    max_age_days: int,
    model_name: str,
    api_key: str,
) -> tuple[list[dict[str, str]], list[str]]:
    from google import genai
    from google.genai import types

    targeting = profile.get("targeting", {})
    prompt = (
        f"Найди актуальные открытые вакансии СТРОГО за последние {max_age_days} дн. "
        "Ищи в первую очередь на прямых сайтах компаний (/karriere, /careers), прямых ATS-порталах "
        "(Personio, Join, Recruitee, Ashby, Greenhouse, Lever) и нишевых бордах для указанных локаций.\n"
        f"Целевые роли: {json.dumps(targeting.get('roles', []), ensure_ascii=False)}\n"
        f"Локации: {json.dumps(targeting.get('locations', []), ensure_ascii=False)}\n"
        f"Занятость: {targeting.get('employment_type', 'Vollzeit')}\n"
        f"УЖЕ ИСКЛЮЧЁННЫЕ URL (НЕ возвращай их): {json.dumps(excluded_urls[-80:], ensure_ascii=False)}\n"
        f"УЖЕ ИСКЛЮЧЁННЫЕ НАЗВАНИЯ: {json.dumps(excluded_titles[-40:], ensure_ascii=False)}\n"
        'Верни JSON вида {"items": [{"title": "...", "company": "...", "location": "...", "url": "https://..."}]}.'
    )

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model_name or DEFAULT_RANK_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.2,
        ),
    )

    items: list[dict[str, str]] = []
    raw_text = str(getattr(response, "text", "") or "")
    try:
        parsed = _parse_json_object(raw_text)
        for row in parsed.get("items") or []:
            if isinstance(row, dict) and row.get("url"):
                items.append({k: str(v or "") for k, v in row.items()})
    except ValueError:
        pass

    grounding_urls: list[str] = []
    for cand in getattr(response, "candidates", None) or []:
        gm = getattr(cand, "grounding_metadata", None)
        for chunk in getattr(gm, "grounding_chunks", None) or []:
            web = getattr(chunk, "web", None)
            uri = getattr(web, "uri", None)
            if isinstance(uri, str) and uri.startswith("http"):
                grounding_urls.append(uri)

    return items, grounding_urls


async def run_second_pass_web_search(
    profile: dict[str, Any],
    excluded_urls: list[str],
    excluded_titles: list[str],
    max_age_days: int,
    model_name: str,
    api_key: str,
    client: httpx.AsyncClient,
) -> list[RawJobCandidate]:
    """Run fallback Google-search grounding pass and verify page freshness/direct links."""
    if not api_key:
        return []

    try:
        model_items, grounding_urls = await asyncio.to_thread(
            _second_pass_search_sync,
            profile,
            excluded_urls,
            excluded_titles,
            max_age_days,
            model_name or DEFAULT_RANK_MODEL,
            api_key,
        )
    except Exception:  # noqa: BLE001
        return []

    candidate_specs: list[dict[str, str]] = []
    seen_raw: set[str] = set()
    for item in model_items:
        url = unwrap_redirect_query(item.get("url", ""))
        if url and url not in seen_raw:
            seen_raw.add(url)
            candidate_specs.append({**item, "url": url})
    for gurl in grounding_urls:
        url = unwrap_redirect_query(gurl)
        if url and url not in seen_raw:
            seen_raw.add(url)
            candidate_specs.append({"title": "", "company": "", "location": "", "url": url})

    now_utc = datetime.now(timezone.utc)

    async def _verify_spec(spec: dict[str, str]) -> RawJobCandidate | None:
        raw_url = spec["url"]
        try:
            resp = await client.get(raw_url)
            final_url = clean_ai_url(str(resp.url))
            if not final_url or resp.status_code >= 400:
                return None
            pub_dt, direct_url = extract_page_date_and_direct_url(
                resp.text,
                final_url,
                dict(resp.headers),
            )
            if not is_within_max_age(pub_dt, max_age_days, now=now_utc):
                return None
            chosen_url = direct_url or final_url
            title = clean_ai_text(spec.get("title") or "").strip()
            if not title:
                m_title = re.search(r"<title[^>]*>(.*?)</title>", resp.text, flags=re.IGNORECASE | re.DOTALL)
                title = clean_ai_text(re.sub(r"\s+", " ", m_title.group(1)).strip()) if m_title else ""
            if not title:
                return None
            return RawJobCandidate(
                title=title[:180],
                company=clean_ai_text(spec.get("company") or ""),
                location=clean_ai_text(spec.get("location") or ""),
                language="",
                description="",
                apply_url=chosen_url,
                source_url=final_url,
                is_direct_link=not is_aggregator_url(chosen_url),
                source_board="web_search",
                published_at=pub_dt,
                posted_at_label=pub_dt.strftime("%Y-%m-%d") if pub_dt else "",
            )
        except Exception:  # noqa: BLE001
            return None

    verified = await asyncio.gather(*[_verify_spec(s) for s in candidate_specs[:12]], return_exceptions=True)
    return [c for c in verified if isinstance(c, RawJobCandidate)]
