"""Real live browser-based job discovery using local browser-use.

Supports two browser search methods:
- ``browser_ai``: opens Google AI Mode (https://www.google.com/search?udm=50)
  in the user's logged-in browser, selects ``4 Neon`` (or configured model) in
  the ``+`` menu so account subscription limits are used instead of API tokens,
  submits a Deep-Research-style Career Market Analyst prompt, and ingests the
  resulting structured JSON directly into SQLite.
- ``browser_direct``: navigates directly to saved career sources and niche ATS
  boards without Google Search.
"""

from __future__ import annotations

import inspect
import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse

from app.agent.tools.browser_apply import (
    _create_local_browser,
    _resolve_browser_use_imports,
    run_in_proactor_loop,
)
from app.agent.tools.db_tools import DbTools
from app.agent.tools.google_ai_mode import run_google_ai_mode_search
from app.services.database import DEFAULT_SEARCH_PRIORITIES, Database
from app.services.text_cleaner import clean_ai_text, clean_ai_url

BLOCKED_SEARCH_HOSTS = (
    "google.com",
    "google.de",
    "bing.com",
    "duckduckgo.com",
    "yahoo.com",
)


BARE_AGGREGATOR_HOSTS = {
    "personio.de",
    "www.personio.de",
    "jobs.personio.de",
    "join.com",
    "www.join.com",
    "recruitee.com",
    "www.recruitee.com",
    "greenhouse.io",
    "boards.greenhouse.io",
    "lever.co",
    "jobs.lever.co",
    "ashbyhq.com",
    "jobs.ashbyhq.com",
    "softgarden.io",
    "www.softgarden.io",
    "workwise.io",
    "www.workwise.io",
    "dasauge.de",
    "www.dasauge.de",
    "horizontjobs.net",
    "www.horizontjobs.net",
    "stepstone.de",
    "www.stepstone.de",
    "indeed.com",
    "de.indeed.com",
    "xing.com",
    "www.xing.com",
    "linkedin.com",
    "www.linkedin.com",
}

PLACEHOLDER_HOSTS = {
    "company.de",
    "www.company.de",
    "example-studio.de",
    "exact-direct-job-url",
}


def _is_bare_portal_url(url: str) -> bool:
    """Return True when a URL points only to a portal/aggregator root without a specific job path."""
    parsed = urlparse((url or "").strip())
    host = parsed.netloc.lower()
    if not host:
        return False
    return host in BARE_AGGREGATOR_HOSTS and parsed.path in {"", "/", "/jobs", "/jobs/"}


def _is_valid_career_source_url(url: str) -> bool:
    """Filter out placeholder domains, bare aggregator roots, and search engines from `sources`."""
    parsed = urlparse((url or "").strip())
    host = parsed.netloc.lower()
    if parsed.scheme not in {"http", "https"} or not host:
        return False
    if "exact-direct-job-url" in url:
        return False
    if any(host == p or host.endswith(f".{p}") for p in PLACEHOLDER_HOSTS):
        return False
    if any(host == b or host.endswith(f".{b}") for b in BLOCKED_SEARCH_HOSTS):
        return False
    if _is_bare_portal_url(url):
        return False
    return True


def _normalize_match_tokens(text: str, stop_words: set[str] | None = None) -> list[str]:
    """Fold diacritics/punctuation and return meaningful lowercase search tokens."""
    folded = (text or "").lower()
    for src_ch, dst_ch in (("ø", "o"), ("ö", "o"), ("ä", "a"), ("ü", "u"), ("ß", "ss")):
        folded = folded.replace(src_ch, dst_ch)
    ignored = stop_words or set()
    return [tok for tok in re.findall(r"[a-z0-9]{3,}", folded) if tok not in ignored]


def _extract_json_payload(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object or list from raw or markdown-fenced model output."""
    text = (raw_text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        obj_match = re.search(r"\{[\s\S]*\}", text)
        arr_match = re.search(r"\[[\s\S]*\]", text)
        candidate = obj_match.group(0) if obj_match else (arr_match.group(0) if arr_match else "")
        if not candidate:
            raise ValueError("No valid JSON found in AI Mode output.")
        parsed = json.loads(candidate)

    if isinstance(parsed, list):
        return {"jobs": parsed, "discovered_sources": []}
    if isinstance(parsed, dict):
        return parsed
    raise ValueError("Parsed JSON must be an object or array.")


def build_career_analyst_prompt(
    profile: dict[str, Any],
    available_cvs: list[dict[str, Any]],
    search_priorities: dict[str, Any],
    enabled_sources: list[dict[str, Any]],
    search_queries: list[str],
    max_jobs: int = 5,
    search_mode: str = "auto",
    already_seen_urls: list[str] | None = None,
    all_known_sources: list[dict[str, Any]] | None = None,
) -> str:
    """Build the Deep-Research Career Analyst prompt for Google AI Mode (4 Neon)."""
    targeting = profile.get("targeting", {})
    app_details = profile.get("application_details", {})
    priorities = {**DEFAULT_SEARCH_PRIORITIES, **search_priorities}

    cv_summary = [
        {
            "filename": c.get("filename"),
            "label": c.get("label"),
            "language": c.get("language"),
            "target_roles": c.get("target_roles"),
        }
        for c in available_cvs
    ]
    valid_enabled_sources = [
        s for s in enabled_sources if _is_valid_career_source_url(str(s.get("url") or ""))
    ]
    sources_summary = [{"name": s.get("name"), "url": s.get("url")} for s in valid_enabled_sources]
    known_source_candidates = all_known_sources if all_known_sources is not None else enabled_sources
    checked_sources_summary = [
        {
            "name": s.get("name"),
            "url": s.get("url"),
            "enabled": s.get("enabled"),
            "last_checked_at": s.get("last_checked_at"),
        }
        for s in known_source_candidates
        if _is_valid_career_source_url(str(s.get("url") or ""))
    ]
    seen_urls_list = list(already_seen_urls or [])[-120:]

    scope_rule = (
        f"Ищи ТОЛЬКО по следующим источникам: {json.dumps(sources_summary, ensure_ascii=False)}."
        if search_mode == "sources_only"
        else (
            "Проведи глубокий МНОГОИСТОЧНИКОВЫЙ поиск (как в режиме Deep Research — обязательно сделай серию РАЗНЫХ запросов и НЕ зацикливайся на одном сайте):\n"
            "1) ОБЯЗАТЕЛЬНОЕ РАЗНООБРАЗИЕ ИСТОЧНИКОВ: с одной ATS-платформы или одного сайта (например personio.de, join.com и др.) бери МАКСИМУМ 1–2 вакансии! Комбинируй минимум 3 разных типа площадок:\n"
            "   - Прямые сайты компаний, продакшн-студий, брендов и маркетинговых агентств в целевых городах (страницы /karriere, /careers, /jobs).\n"
            "   - Нишевые и медиа/диджитал-борды Германии (dasauge.de, horizontjobs.net, wuv.de/jobs, t3n.de/jobs, munichstartup.de/jobs, goodjobs.eu, creative-city-berlin).\n"
            "   - Разные прямые ATS-платформы по очереди (join.com, recruitee.com, softgarden.io, workwise.io, jobs.ashbyhq.com, boards.greenhouse.io, jobs.personio.de).\n"
            + (
                "2) Избегай перегруженных агрегаторов (StepStone, Indeed, Xing, LinkedIn), где нужен логин или высокая конкуренция, если есть прямые или нишевые источники.\n"
                if priorities.get("avoid_major_aggregators", True)
                else ""
            )
            + f"3) Также учитывай сохранённые проверенные источники (если есть): {json.dumps(sources_summary, ensure_ascii=False)}."
        )
    )

    return (
        "Ты профессиональный аналитик карьерного рынка, технический рекрутер и Deep-Research исследователь. "
        "Твоя задача — провести глубокий, долгий и тщательный поиск АКТУАЛЬНЫХ, ОТКРЫТЫХ прямо сейчас вакансий под профиль кандидата на РАЗНЫХ площадках.\n\n"
        f"ПРОФИЛЬ КАНДИДАТА:\n"
        f"- Целевые роли: {json.dumps(targeting.get('roles', []), ensure_ascii=False)}\n"
        f"- Целевые города / локации: {json.dumps(targeting.get('locations', []), ensure_ascii=False)}\n"
        f"- Занятость: {targeting.get('employment_type', '')} (исключай Praktikum, Werkstudent, Minijob, Ausbildung, если нужна Vollzeit)\n"
        f"- Языки вакансий: {json.dumps(targeting.get('languages', []), ensure_ascii=False)}\n"
        f"- Владение языками: {json.dumps(profile.get('languages_spoken', []), ensure_ascii=False)}\n"
        f"- Навыки и инструменты: {json.dumps(profile.get('skills', []), ensure_ascii=False)}\n"
        f"- Условия кандидата: {json.dumps(app_details, ensure_ascii=False)}\n"
        f"- Доступные готовые CV (выбери лучшее, переписывать CV не нужно): {json.dumps(cv_summary, ensure_ascii=False)}\n"
        f"- Дополнительные запросы: {json.dumps(search_queries, ensure_ascii=False)}\n\n"
        f"УЖЕ УЧТЁННЫЕ ИСТОЧНИКИ И КАРЬЕРНЫЕ СТРАНИЦЫ (учитывай их историю и ищи свежие позиции и новые компании):\n"
        f"{json.dumps(checked_sources_summary, ensure_ascii=False)}\n\n"
        f"УЖЕ ПРОСМОТРЕННЫЕ URL ВАКАНСИЙ (НЕ возвращай их повторно):\n"
        f"{json.dumps(seen_urls_list, ensure_ascii=False)}\n\n"
        f"СТРАТЕГИЯ ПОИСКА:\n{scope_rule}\n\n"
        f"КОНСТРУКТОР ПРИОРИТЕТОВ РАНЖИРОВАНИЯ (шкала 1-10):\n"
        f"{json.dumps(priorities, ensure_ascii=False)}\n"
        "- САМЫЙ ВЫСОКИЙ ВЕС У АКТУАЛЬНОСТИ: проверяй дату публикации. Вакансии за последние 1-7 дней ранжируй выше всего, "
        "а старые/закрытые или недоступные страницы исключай полностью.\n"
        "- СТРОГОЕ ПРАВИЛО ПО ССЫЛКАМ: КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО писать обрезанные корневые домены вроде `https://personio.de`, `https://join.com`, `https://recruitee.com`, `https://stepstone.de`! "
        "Поле `url` ОБЯЗАНО содержать ПОЛНЫЙ прямой путь до самой вакансии с компанией и ID/slug (например `https://firma.jobs.personio.de/job/2757431`, `https://join.com/companies/acme/12345-role`, `https://acme-agency.de/karriere/content-creator`). "
        "Если у тебя в выдаче виден только корневой домен и нет точного глубокого URL — открой страницу вакансии и возьми её точный адрес, либо пропусти эту вакансию и найди ту, для которой есть точная прямая ссылка! "
        "В `discovered_sources` тоже указывай ТОЛЬКО прямые карьерные страницы компаний (не корень ATS).\n"
        "Сохраняй точный URL символ в символ (не удаляй `--` и query-параметры вроде `?language=de`).\n"
        "- Определи, требуется ли Cover Letter (CL / Anschreiben): true или false.\n"
        "- Определи основной язык вакансии (`de` или `en`).\n\n"
        f"Верни до {max_jobs} лучших актуальных вакансий с РАЗНЫХ источников в одном JSON-блоке:\n"
        "```json\n"
        "{\n"
        '  "jobs": [\n'
        "    {\n"
        '      "url": "https://exact-direct-job-url",\n'
        '      "title": "Exact job title",\n'
        '      "company": "Company name",\n'
        '      "location": "München / Augsburg / Remote",\n'
        '      "language": "de",\n'
        '      "posted_at": "today / 2 days ago / 2026-12-06",\n'
        '      "fit_score": 88,\n'
        '      "fit_reason": "Краткая причина словами (почему высокий/низкий приоритет: свежесть, прямой сайт компании, совпадение навыков, стоп-факторы).",\n'
        '      "needs_cover_letter": true,\n'
        '      "selected_cv_filename": "exact_filename.pdf",\n'
        '      "angles": ["matching project or skill 1", "matching project or skill 2"],\n'
        '      "dealbreakers": []\n'
        "    }\n"
        "  ],\n"
        '  "discovered_sources": [\n'
        '    {"name": "Example Studio Careers", "url": "https://example-studio.de/karriere", "notes": "Direct career page"}\n'
        "  ]\n"
        "}\n"
        "```\n"
        "Сразу ПОСЛЕ закрытия ```json``` выведи короткий кликабельный список использованных ссылок в Markdown (по одной строке на каждую вакансию):\n"
        "- [Компания — Название вакансии](ТОЧНЫЙ_URL_ВАКАНСИИ)"
    )


class BrowserSearchContext:
    """Per-run state and verified save handlers for browser-based job discovery."""

    def __init__(self, db: Database, max_jobs: int = 5, min_fit_score: int = 70) -> None:
        self.db = db
        self.db_tools = DbTools(db)
        self.max_jobs = max(1, min(50, int(max_jobs)))
        self.min_fit_score = min_fit_score
        self.saved_jobs: list[dict[str, Any]] = []
        self.saved_sources: list[dict[str, Any]] = []
        self.ingested_from_ai_mode = False

    def record_verified_job(
        self,
        url: str,
        title: str,
        company: str = "",
        location: str = "",
        language: str = "",
        posted_at: str = "",
        description: str = "",
    ) -> str:
        """Validate and save a live job posting observed in the browser (exact URL preserved)."""
        clean_url = clean_ai_url(url)
        clean_title = clean_ai_text(title).strip()
        parsed = urlparse(clean_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return json.dumps({"saved": False, "reason": "invalid_url"})
        host = parsed.netloc.lower()
        if any(host == b or host.endswith(f".{b}") for b in BLOCKED_SEARCH_HOSTS):
            return json.dumps({"saved": False, "reason": "search_engine_url_rejected"})
        if not clean_title:
            return json.dumps({"saved": False, "reason": "empty_title"})
        if len(self.saved_jobs) >= self.max_jobs:
            return json.dumps(
                {
                    "saved": False,
                    "reason": "max_jobs_reached",
                    "saved_count": len(self.saved_jobs),
                }
            )

        res = self.db_tools.save_new_job(
            url=clean_url,
            title=clean_title,
            company=clean_ai_text(company).strip(),
            location=clean_ai_text(location).strip(),
            language=clean_ai_text(language).strip().lower(),
            posted_at=clean_ai_text(posted_at).strip(),
            description=clean_ai_text(description).strip()[:12000],
        )
        if res.get("created"):
            self.saved_jobs.append(res)
        return json.dumps(
            {
                "saved": True,
                "created": bool(res.get("created")),
                "job_id": res.get("job_id"),
                "saved_count": len(self.saved_jobs),
                "remaining": max(0, self.max_jobs - len(self.saved_jobs)),
            },
            ensure_ascii=False,
        )

    def _resolve_citation_url(
        self,
        url: str,
        company: str,
        title: str,
        citation_urls: list[dict[str, str]] | None,
    ) -> str:
        """Upgrade bare portal roots (e.g. `https://personio.de`) using Google AI Mode citation links."""
        if not _is_bare_portal_url(url) or not citation_urls:
            return url

        parsed = urlparse(url)
        raw_root = parsed.netloc.lower().removeprefix("www.").removeprefix("jobs.")
        company_stop = {"gmbh", "ggmbh", "ag", "ug", "und", "the", "for", "and", "inc", "ltd"}
        title_stop = {
            "gmbh",
            "ggmbh",
            "und",
            "mit",
            "the",
            "for",
            "and",
            "junior",
            "senior",
            "social",
            "media",
            "content",
            "creator",
            "manager",
            "all",
            "genders",
        }
        company_tokens = _normalize_match_tokens(company, company_stop)
        title_tokens = _normalize_match_tokens(title, title_stop)

        best_url = ""
        best_score = 0
        for cit in citation_urls:
            cit_url = clean_ai_url(str(cit.get("url") or ""))
            cit_parsed = urlparse(cit_url)
            cit_host = cit_parsed.netloc.lower()
            if not _is_valid_career_source_url(cit_url):
                continue
            cit_url_lower = cit_url.lower()
            cit_text_lower = str(cit.get("text") or "").lower()
            score = 0
            company_hit = False
            for tok in company_tokens:
                if tok in cit_host:
                    score += 6
                    company_hit = True
                elif tok in cit_url_lower:
                    score += 4
                    company_hit = True
                elif tok in cit_text_lower:
                    score += 2
                    company_hit = True
            for tok in title_tokens:
                if tok in cit_url_lower:
                    score += 2
                elif tok in cit_text_lower:
                    score += 1
            if raw_root and raw_root in cit_host and score > 0:
                score += 2
            if any(seg in cit_parsed.path.lower() for seg in ("/job/", "/jobs/", "/stellen", "/career", "/karriere")) and score > 0:
                score += 1
            if (company_hit or not company_tokens) and score > best_score:
                best_score = score
                best_url = cit_url
        return best_url if best_score >= 4 else url

    def ingest_ai_mode_json(
        self,
        raw_json: str,
        citation_urls: list[dict[str, str]] | None = None,
    ) -> str:
        """Parse Google AI Mode (4 Neon) JSON output and store ranked jobs directly in SQLite."""
        try:
            data = _extract_json_payload(raw_json)
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ingested": 0, "error": f"JSON parse error: {exc}"})

        for src in data.get("discovered_sources") or []:
            if isinstance(src, dict) and src.get("url"):
                resolved_src = self._resolve_citation_url(
                    clean_ai_url(str(src.get("url") or "")),
                    str(src.get("name") or ""),
                    "",
                    citation_urls,
                )
                if _is_valid_career_source_url(resolved_src):
                    self.record_career_source(
                        name=str(src.get("name") or ""),
                        url=resolved_src,
                        notes=str(src.get("notes") or ""),
                    )

        jobs_list = data.get("jobs") or []
        saved_count = 0
        for item in jobs_list:
            if not isinstance(item, dict):
                continue
            if len(self.saved_jobs) >= self.max_jobs:
                break

            company_str = clean_ai_text(str(item.get("company") or "")).strip()
            title_str = clean_ai_text(str(item.get("title") or "")).strip()
            raw_item_url = clean_ai_url(str(item.get("url") or ""))
            url = self._resolve_citation_url(raw_item_url, company_str, title_str, citation_urls)
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc or not title_str:
                continue
            host = parsed.netloc.lower()
            if any(host == b or host.endswith(f".{b}") for b in BLOCKED_SEARCH_HOSTS):
                continue
            if any(host == p or host.endswith(f".{p}") for p in PLACEHOLDER_HOSTS):
                continue

            # If multiple distinct roles come from the same non-deep portal URL, keep a slug fragment
            # so SQLite UNIQUE(url) does not silently discard jobs 2..N, and flag status as needs_manual.
            still_bare_portal = _is_bare_portal_url(url)
            if still_bare_portal:
                slug = re.sub(r"[^a-z0-9]+", "-", f"{company_str}-{title_str}".lower()).strip("-")[:60]
                if slug:
                    url = f"{url.rstrip('/')}/#{slug}"

            res = self.db_tools.save_new_job(
                url=url,
                title=title_str,
                company=company_str,
                location=clean_ai_text(str(item.get("location") or "")).strip(),
                language=clean_ai_text(str(item.get("language") or "en")).strip().lower(),
                posted_at=clean_ai_text(str(item.get("posted_at") or "")).strip(),
                description=clean_ai_text(str(item.get("description") or "")).strip()[:12000],
            )
            if not res.get("created"):
                # Already known in SQLite; keep existing evaluation/status untouched.
                continue
            job_id = res["job_id"]
            raw_score = item.get("fit_score")
            dealbreakers = [clean_ai_text(str(d)) for d in (item.get("dealbreakers") or [])]
            fit_reason = clean_ai_text(str(item.get("fit_reason") or "")).strip()
            if still_bare_portal:
                fit_reason = (
                    "[Нужен прямой URL: AI-поиск вернул только корень портала — укажите прямую ссылку вручную] "
                    + fit_reason
                ).strip()
                dealbreakers.append("Unresolved bare portal URL")

            if raw_score is not None:
                fit_score = max(0, min(100, int(raw_score)))
                self.db_tools.update_job_evaluation(
                    job_id=job_id,
                    fit_score=fit_score,
                    fit_reason=fit_reason,
                    language=clean_ai_text(str(item.get("language") or "en")).strip().lower(),
                    needs_cover_letter=bool(item.get("needs_cover_letter", True)),
                    selected_cv_filename=clean_ai_text(
                        str(item.get("selected_cv_filename") or "")
                    ).strip(),
                    posted_at=clean_ai_text(str(item.get("posted_at") or "")).strip(),
                    dealbreakers=dealbreakers,
                    angles=[clean_ai_text(str(a)) for a in (item.get("angles") or [])],
                    min_fit_score=self.min_fit_score,
                )
            if still_bare_portal:
                self.db_tools.update_job_status(job_id, "needs_manual")
            if res.get("created"):
                self.saved_jobs.append(res)
            saved_count += 1

        self.ingested_from_ai_mode = saved_count > 0
        return json.dumps(
            {
                "ingested": saved_count,
                "new_jobs_created": len(self.saved_jobs),
                "sources_saved": len(self.saved_sources),
            },
            ensure_ascii=False,
        )

    def record_career_source(self, name: str, url: str, notes: str = "") -> str:
        """Persist a newly discovered company career page URL in SQLite (exact URL preserved)."""
        clean_url = clean_ai_url(url)
        parsed = urlparse(clean_url)
        if not _is_valid_career_source_url(clean_url):
            return json.dumps({"saved": False, "reason": "invalid_or_bare_source_url"})
        src = self.db_tools.add_discovered_source(
            name=clean_ai_text(name).strip() or parsed.netloc,
            url=clean_url,
            source_type="career_page",
            notes=clean_ai_text(notes).strip(),
        )
        self.saved_sources.append(src)
        return json.dumps({"saved": True, "source_id": src["id"], "url": src["url"]})


def build_browser_search_tools(
    context: BrowserSearchContext,
    analyst_prompt: str = "",
) -> Any:
    """Register verified job/source/JSON-ingestion actions on browser-use Tools."""
    try:
        from browser_use import Tools  # type: ignore[import-not-found]

        registry = Tools()
    except ImportError:
        from browser_use import Controller  # type: ignore[import-not-found]

        registry = Controller()

    @registry.action(
        "Return the exact Career Market Analyst prompt to paste into Google AI Mode."
    )
    def get_career_analyst_prompt() -> str:
        return analyst_prompt

    @registry.action(
        "Parse and save the complete JSON block returned by Google AI Mode (4 Neon) into SQLite."
    )
    def ingest_ai_mode_json(raw_json: str) -> str:
        return context.ingest_ai_mode_json(raw_json)

    @registry.action(
        "Save an open, currently active job posting you have actually opened and verified in the browser. "
        "Copy the EXACT browser URL verbatim (do NOT alter '--' hyphens), plus title, company, location, "
        "language ('de'/'en'), posted_at, and description."
    )
    def record_verified_job(
        url: str,
        title: str,
        company: str = "",
        location: str = "",
        language: str = "",
        posted_at: str = "",
        description: str = "",
    ) -> str:
        return context.record_verified_job(
            url=url,
            title=title,
            company=company,
            location=location,
            language=language,
            posted_at=posted_at,
            description=description,
        )

    @registry.action(
        "Save a real company career page (/karriere or /careers) you visited so it can be checked again later."
    )
    def record_career_source(name: str, url: str, notes: str = "") -> str:
        return context.record_career_source(name=name, url=url, notes=notes)

    return registry


async def search_jobs_with_browser(
    db: Database,
    profile: dict[str, Any],
    available_cvs: list[dict[str, Any]],
    browser_profile_dir: Path,
    search_mode: str = "auto",
    search_method: str = "browser_ai",
    ai_mode_model: str = "4 Neon",
    max_jobs: int = 5,
    search_queries: list[str] | None = None,
    search_priorities: dict[str, Any] | None = None,
    model_name: str = "gemini-3.5-flash-lite",
    api_key: str = "",
    browser_mode: str = "chromium",
    on_status: Any = None,
) -> dict[str, Any]:
    """Run deterministic Google AI Mode search first, falling back to browser-use only if needed."""
    targeting = profile.get("targeting", {})
    min_fit_score = int(targeting.get("min_fit_score") or 70)
    enabled_sources = db.list_sources(enabled_only=True)
    all_known_sources = db.list_sources(enabled_only=False)
    already_seen_urls = [j["url"] for j in db.list_jobs()]
    priorities = {**DEFAULT_SEARCH_PRIORITIES, **(search_priorities or {})}

    if search_mode == "sources_only" and not enabled_sources:
        return {
            "saved_jobs": [],
            "saved_sources": [],
            "ingested_from_ai_mode": False,
            "details": "No enabled sources configured in Settings -> Job Sources.",
        }

    analyst_prompt = build_career_analyst_prompt(
        profile=profile,
        available_cvs=available_cvs,
        search_priorities=priorities,
        enabled_sources=enabled_sources,
        search_queries=search_queries or [],
        max_jobs=max_jobs,
        search_mode=search_mode,
        already_seen_urls=already_seen_urls,
        all_known_sources=all_known_sources,
    )
    context = BrowserSearchContext(db=db, max_jobs=max_jobs, min_fit_score=min_fit_score)

    if search_method == "browser_ai":
        ai_res = await run_google_ai_mode_search(
            analyst_prompt=analyst_prompt,
            browser_profile_dir=browser_profile_dir,
            browser_mode=browser_mode,
            ai_mode_model=ai_mode_model,
            on_status=on_status,
        )
        if ai_res.get("ok"):
            json_text = ai_res.get("json_text") or ai_res.get("raw_text") or ""
            citations = ai_res.get("citation_urls") or []
            ingest_summary = json.loads(
                context.ingest_ai_mode_json(json_text, citation_urls=citations)
            )

            # If raw text wasn't valid JSON on first pass, normalize it with one cheap API filter call.
            if ingest_summary.get("error") and ai_res.get("raw_text"):
                normalized = await _normalize_raw_response_to_json(
                    raw_text=ai_res["raw_text"],
                    model_name=model_name,
                    api_key=api_key,
                )
                if normalized:
                    ingest_summary = json.loads(
                        context.ingest_ai_mode_json(normalized, citation_urls=citations)
                    )

            for src in enabled_sources:
                context.db_tools.mark_source_checked(src["id"])

            return {
                "saved_jobs": context.saved_jobs,
                "saved_sources": context.saved_sources,
                "ingested_from_ai_mode": context.ingested_from_ai_mode,
                "details": json.dumps(ingest_summary, ensure_ascii=False),
            }

        reason = ai_res.get("reason", "")
        if reason in {"captcha", "login_required", "chrome_cdp_unavailable"}:
            raise RuntimeError(ai_res.get("error") or f"Google AI Mode paused: {reason}")
        if on_status:
            res = on_status(
                f"Deterministic Google AI Mode selector fallback ({ai_res.get('error')}); delegating to browser-use..."
            )
            if inspect.isawaitable(res):
                await res

    return await run_in_proactor_loop(
        lambda: _search_jobs_with_browser_impl(
            db=db,
            profile=profile,
            available_cvs=available_cvs,
            browser_profile_dir=browser_profile_dir,
            search_mode=search_mode,
            search_method=search_method,
            ai_mode_model=ai_mode_model,
            max_jobs=max_jobs,
            search_queries=search_queries,
            search_priorities=search_priorities,
            model_name=model_name,
            api_key=api_key,
            browser_mode=browser_mode,
            analyst_prompt=analyst_prompt,
            context=context,
        )
    )


async def _normalize_raw_response_to_json(
    raw_text: str,
    model_name: str,
    api_key: str,
) -> str:
    """Fallback filter agent: convert raw AI Mode prose into strict JSON using a single cheap LLM call."""
    effective_key = api_key or os.getenv("GOOGLE_API_KEY", "")
    if not effective_key or not raw_text.strip():
        return ""
    try:
        from google import genai

        client = genai.Client(api_key=effective_key)
        resp = client.models.generate_content(
            model=model_name,
            contents=(
                "Extract all job listings and company career sources from the text below into a single JSON object "
                'matching {"jobs": [{"url", "title", "company", "location", "language", "posted_at", "fit_score", '
                '"fit_reason", "needs_cover_letter", "selected_cv_filename", "angles", "dealbreakers"}], '
                '"discovered_sources": [{"name", "url", "notes"}]}. Keep every URL verbatim including "--".\n\n'
                + raw_text[:25000]
            ),
        )
        return str(getattr(resp, "text", "") or "")
    except Exception:  # noqa: BLE001
        return ""


async def _search_jobs_with_browser_impl(
    db: Database,
    profile: dict[str, Any],
    available_cvs: list[dict[str, Any]],
    browser_profile_dir: Path,
    search_mode: str = "auto",
    search_method: str = "browser_ai",
    ai_mode_model: str = "4 Neon",
    max_jobs: int = 5,
    search_queries: list[str] | None = None,
    search_priorities: dict[str, Any] | None = None,
    model_name: str = "gemini-3.5-flash-lite",
    api_key: str = "",
    browser_mode: str = "chromium",
    analyst_prompt: str | None = None,
    context: BrowserSearchContext | None = None,
) -> dict[str, Any]:
    """Browser-use fallback / direct navigation implementation inside ProactorEventLoop."""
    effective_key = api_key or os.getenv("GOOGLE_API_KEY", "")
    if not effective_key:
        raise RuntimeError("GOOGLE_API_KEY is missing. Configure it in .env first.")

    AgentCls, BrowserCls, ChatGoogleCls = _resolve_browser_use_imports()
    browser_profile_dir.mkdir(parents=True, exist_ok=True)

    targeting = profile.get("targeting", {})
    min_fit_score = int(targeting.get("min_fit_score") or 70)
    enabled_sources = db.list_sources(enabled_only=True)
    priorities = {**DEFAULT_SEARCH_PRIORITIES, **(search_priorities or {})}

    if analyst_prompt is None:
        analyst_prompt = build_career_analyst_prompt(
            profile=profile,
            available_cvs=available_cvs,
            search_priorities=priorities,
            enabled_sources=enabled_sources,
            search_queries=search_queries or [],
            max_jobs=max_jobs,
            search_mode=search_mode,
            already_seen_urls=[j["url"] for j in db.list_jobs()],
            all_known_sources=db.list_sources(enabled_only=False),
        )
    if context is None:
        context = BrowserSearchContext(db=db, max_jobs=max_jobs, min_fit_score=min_fit_score)
    registry = build_browser_search_tools(context, analyst_prompt=analyst_prompt)

    if search_mode == "sources_only" and not enabled_sources:
        return {
            "saved_jobs": [],
            "saved_sources": [],
            "ingested_from_ai_mode": False,
            "details": "No enabled sources configured in Settings -> Job Sources.",
        }

    if search_method == "browser_ai":
        task = (
            "Drive Google AI Mode in the user's browser to execute a Deep Career Market Analyst query:\n"
            "1. Navigate to https://www.google.com/search?udm=50 (Google AI Mode / Режим ИИ).\n"
            "   - If Google asks for cookie consent, accept/close it.\n"
            "   - If a Google login wall or CAPTCHA appears, STOP immediately and report it clearly (never bypass CAPTCHAs).\n"
            "   - If not in AI Mode yet, click the 'Режим ИИ' / 'AI Mode' tab at the top.\n"
            f"2. Open the '+' menu inside the prompt input box and select the model '{ai_mode_model}' (if not already active).\n"
            "3. Call `get_career_analyst_prompt()` to get the exact research prompt.\n"
            "4. Paste/type that EXACT prompt into the Google AI Mode input box and submit it.\n"
            "5. Wait patiently for Google AI Mode to finish its deep search and output the complete ```json ... ``` response "
            "(do NOT interrupt while it is still thinking/generating).\n"
            "6. Once the complete JSON block is visible, copy the full JSON text verbatim (preserving all '--' in URLs) "
            "and call `ingest_ai_mode_json(raw_json=...)`.\n"
            "7. Return a brief summary of how many jobs were ingested."
        )
    else:  # browser_direct
        sources_block = json.dumps(
            [{"name": s["name"], "url": s["url"]} for s in enabled_sources],
            ensure_ascii=False,
        )
        extra_boards = (
            ""
            if search_mode == "sources_only"
            else (
                "2. Also browse niche/ATS boards directly (`https://join.com/jobs`, `https://www.dasauge.de/jobs/`, "
                "`https://jobs.personio.de`) filtering by target roles and locations.\n"
            )
        )
        task = (
            f"Find up to {max_jobs} REAL, FRESH, currently open job postings directly in the browser:\n"
            f"1. Visit enabled sources: {sources_block}\n"
            f"{extra_boards}"
            "3. Open each matching job posting to verify it is currently open and read its exact browser URL, "
            "`posted_at` date, and description.\n"
            "4. Call `record_verified_job(...)` for each valid open vacancy (up to max_jobs), keeping exact '--' in URLs."
        )

    browser = _create_local_browser(
        BrowserCls,
        browser_profile_dir,
        browser_mode=browser_mode,
        headless=False,
        keep_alive=False,
    )
    llm = ChatGoogleCls(model=model_name, api_key=effective_key)
    init_params = inspect.signature(AgentCls.__init__).parameters
    agent_kwargs: dict[str, Any] = {
        "task": task,
        "llm": llm,
        "browser": browser,
    }
    if "tools" in init_params:
        agent_kwargs["tools"] = registry
    elif "controller" in init_params:
        agent_kwargs["controller"] = registry

    agent = AgentCls(**agent_kwargs)
    try:
        history = await agent.run(max_steps=35)
        return {
            "saved_jobs": context.saved_jobs,
            "saved_sources": context.saved_sources,
            "ingested_from_ai_mode": context.ingested_from_ai_mode,
            "details": clean_ai_text(str(history.final_result() or "")),
        }
    finally:
        stop_fn = getattr(browser, "stop", None) or getattr(browser, "close", None)
        if callable(stop_fn):
            try:
                await stop_fn()
            except Exception:  # noqa: BLE001
                pass
