"""Deterministic Playwright automation for Google AI Mode (`https://www.google.com/search?udm=50`).

Replaces multi-step LLM browser loops for driving the Google AI Mode UI:
1. Opens Google AI Mode in the user's Chrome (CDP / DevToolsActivePort) or persistent Chrome/Chromium profile.
2. Detects CAPTCHA / login walls immediately without bypassing them.
3. Locates the `+` menu strictly inside the prompt input container and selects the
   configured model (e.g. `4 Neon`) so Google account limits are used instead of API tokens.
4. Submits the Deep Research Career Market Analyst prompt.
5. Waits deterministically until streaming + network requests settle and a complete
   JSON response is stable in the DOM/shadow-DOM, then extracts JSON + external citation URLs.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from playwright.async_api import Page, async_playwright

from app.agent.tools.browser_apply import run_in_proactor_loop
from app.services.text_cleaner import clean_ai_text, clean_ai_url

AI_MODE_URL = "https://www.google.com/search?udm=50"

COOKIE_ACCEPT_SELECTORS = (
    'button:has-text("Accept all")',
    'button:has-text("Alle akzeptieren")',
    'button:has-text("Принять все")',
    'button:has-text("Прийняти всі")',
    'button#L2AGLb',
)

AI_MODE_TAB_SELECTORS = (
    'a:has-text("Режим ИИ")',
    'a:has-text("AI Mode")',
    'a:has-text("KI-Modus")',
    '[role="tab"]:has-text("Режим ИИ")',
    '[role="tab"]:has-text("AI Mode")',
    '[role="tab"]:has-text("KI-Modus")',
)

PROMPT_INPUT_SELECTORS = (
    'textarea[placeholder*="Задайте" i]',
    'textarea[placeholder*="Ask" i]',
    'textarea[placeholder*="Fragen" i]',
    'textarea[placeholder*="Запитайте" i]',
    'textarea',
    '[role="textbox"][contenteditable="true"]',
    '[contenteditable="true"]',
)

STOP_GENERATING_SELECTORS = (
    'button[aria-label*="Stop" i]',
    'button[aria-label*="Остановить" i]',
    'button[aria-label*="Зупинити" i]',
    'button[aria-label*="Anhalten" i]',
    'button:has-text("Stop generating")',
    'button:has-text("Остановить")',
)

DEEP_EXTRACT_JS = r"""() => {
  const preBlocks = [];
  const citationUrls = [];
  const seenUrls = new Set();

  function unwrapExternalUrl(raw) {
    if (!raw || typeof raw !== 'string') return '';
    let candidate = raw.trim();
    try {
      const parsed = new URL(candidate, window.location.origin);
      const host = (parsed.hostname || '').toLowerCase();
      if (host.includes('google.') && (parsed.pathname === '/url' || parsed.searchParams.has('q') || parsed.searchParams.has('url'))) {
        const inner = parsed.searchParams.get('url') || parsed.searchParams.get('q') || parsed.searchParams.get('dest');
        if (inner && inner.startsWith('http')) {
          candidate = inner;
        }
      }
      const finalUrl = new URL(candidate);
      const finalHost = (finalUrl.hostname || '').toLowerCase();
      if (
        finalHost.endsWith('.google.com') ||
        finalHost === 'google.com' ||
        finalHost.endsWith('.google.de') ||
        finalHost === 'google.de' ||
        finalHost.includes('gstatic.com') ||
        finalHost.includes('googleusercontent.com')
      ) {
        return '';
      }
      return finalUrl.toString();
    } catch {
      return '';
    }
  }

  function addCitation(rawUrl, contextEl, fallbackLabel) {
    const clean = unwrapExternalUrl(rawUrl);
    if (!clean || !clean.startsWith('http') || seenUrls.has(clean)) return;
    seenUrls.add(clean);
    const parent = contextEl && contextEl.closest ? contextEl.closest('li, p, article, div') : null;
    const label = (
      (contextEl && (contextEl.innerText || contextEl.getAttribute('aria-label') || contextEl.getAttribute('title'))) ||
      fallbackLabel ||
      (parent ? parent.innerText : '') ||
      ''
    ).trim().slice(0, 180);
    citationUrls.push({ url: clean, text: label });
  }

  function walk(root) {
    if (!root) return;
    const pres = root.querySelectorAll ? root.querySelectorAll('pre, code') : [];
    for (const el of pres) {
      const txt = (el.innerText || el.textContent || '').trim();
      if (txt && txt.includes('"jobs"')) {
        preBlocks.push(txt);
      }
    }
    const anchors = root.querySelectorAll ? root.querySelectorAll('a[href], [data-url], [data-href], [data-target-url]') : [];
    for (const el of anchors) {
      const rawUrl =
        el.href ||
        el.getAttribute('href') ||
        el.getAttribute('data-url') ||
        el.getAttribute('data-href') ||
        el.getAttribute('data-target-url') ||
        '';
      addCitation(rawUrl, el, '');
    }
    const all = root.querySelectorAll ? root.querySelectorAll('*') : [];
    for (const el of all) {
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  }

  walk(document);
  const bodyText = (document.body && document.body.innerText) ? document.body.innerText : '';
  return { preBlocks, citationUrls, bodyText };
}"""


def unwrap_google_redirect_url(raw_url: str) -> str:
    """Extract the destination external URL if wrapped in a Google `/url?q=` or `?url=` redirect."""
    text = (raw_url or "").strip()
    if not text:
        return ""
    parsed = urlparse(text)
    host = parsed.netloc.lower()
    if "google." in host and parsed.path == "/url":
        params = parse_qs(parsed.query)
        for key in ("url", "q", "dest"):
            vals = params.get(key)
            if vals and vals[0].startswith(("http://", "https://")):
                return clean_ai_url(vals[0])
    return clean_ai_url(text)


def extract_json_candidate_from_text(text: str) -> str | None:
    """Return the last plausible real JSON block containing `jobs` (ignoring template placeholders)."""
    if not text or '"jobs"' not in text:
        return None

    def _is_real_jobs_payload(raw_candidate: str) -> bool:
        if "exact-direct-job-url" in raw_candidate:
            return False
        try:
            parsed = json.loads(raw_candidate)
            if isinstance(parsed, dict) and isinstance(parsed.get("jobs"), list):
                return len(parsed["jobs"]) > 0
        except json.JSONDecodeError:
            return False
        return False

    # Prefer fenced ```json ... ``` blocks first (take the last complete block).
    fences: list[str] = []
    marker = "```"
    pos = 0
    while True:
        start = text.find(marker, pos)
        if start == -1:
            break
        nl = text.find("\n", start)
        if nl == -1:
            break
        end = text.find(marker, nl + 1)
        if end == -1:
            break
        fences.append(text[nl + 1 : end].strip())
        pos = end + len(marker)

    for block in reversed(fences):
        if '"jobs"' in block and _is_real_jobs_payload(block):
            return block

    # Fallback: scan balanced `{ ... }` objects containing `"jobs"`.
    idx = text.rfind('"jobs"')
    while idx != -1:
        open_idx = text.rfind("{", 0, idx)
        while open_idx != -1:
            snippet = text[open_idx:]
            depth = 0
            in_str = False
            escape = False
            for end_i, ch in enumerate(snippet):
                if escape:
                    escape = False
                    continue
                if ch == "\\" and in_str:
                    escape = True
                    continue
                if ch == '"':
                    in_str = not in_str
                    continue
                if in_str:
                    continue
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        candidate = snippet[: end_i + 1]
                        if _is_real_jobs_payload(candidate):
                            return candidate
                        break
            open_idx = text.rfind("{", 0, open_idx)
        idx = text.rfind('"jobs"', 0, idx)
    return None


async def _emit(on_status: Callable[[str], Any] | None, message: str) -> None:
    """Invoke status callback safely from any event loop/thread."""
    if not on_status:
        return
    res = on_status(message)
    if inspect.isawaitable(res):
        await res


async def _click_first_visible(page: Page, selectors: tuple[str, ...], timeout_ms: int = 1800) -> bool:
    """Click the first visible locator matching any selector in `selectors`."""
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            if await loc.is_visible(timeout=timeout_ms):
                await loc.click()
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


async def _find_prompt_input(page: Page) -> Any | None:
    """Return the visible Google AI Mode prompt input locator."""
    for sel in PROMPT_INPUT_SELECTORS:
        loc = page.locator(sel).first
        try:
            if await loc.is_visible(timeout=2000):
                return loc
        except Exception:  # noqa: BLE001
            continue
    return None


async def _detect_blocker(page: Page) -> str | None:
    """Detect CAPTCHA or mandatory Google sign-in without bypassing any gate."""
    url = (page.url or "").lower()
    if "/sorry/" in url:
        return "captcha"
    if "accounts.google.com" in url:
        return "login_required"
    try:
        body_text = (await page.locator("body").inner_text(timeout=2000)).lower()
        if any(
            phrase in body_text
            for phrase in (
                "unusual traffic",
                "nicht-automatisiert",
                "необычный трафик",
                "verify you are human",
                "i'm not a robot",
                "я не робот",
            )
        ):
            return "captcha"
    except Exception:  # noqa: BLE001
        pass
    return None


async def _select_ai_mode_model(page: Page, model_label: str) -> bool:
    """Open the `+` menu strictly inside the prompt composer and select `model_label` (e.g. `4 Neon`)."""
    prompt_loc = await _find_prompt_input(page)
    if prompt_loc is None:
        return False

    # Look ONLY inside the prompt composer box (closest 4 ancestors) so we never click sidebar buttons!
    clicked_plus = await prompt_loc.evaluate(
        """(inputEl) => {
            let container = inputEl;
            for (let depth = 0; depth < 5 && container && container.parentElement; depth++) {
                container = container.parentElement;
                const buttons = Array.from(container.querySelectorAll('button, [role="button"]'));
                // Prefer a compact '+' button inside the composer that is not the Send/Voice button
                for (const btn of buttons) {
                    const rect = btn.getBoundingClientRect();
                    if (rect.width === 0 || rect.height === 0) continue;
                    const txt = (btn.innerText || '').trim();
                    const aria = (btn.getAttribute('aria-label') || '').toLowerCase();
                    if (
                        txt === '+' ||
                        aria.includes('добавить') ||
                        aria.includes('add') ||
                        aria.includes('tools') ||
                        aria.includes('инструмент') ||
                        aria.includes('more') ||
                        aria.includes('плюс')
                    ) {
                        if (!aria.includes('отправить') && !aria.includes('send') && !aria.includes('микрофон') && !aria.includes('voice')) {
                            btn.click();
                            return true;
                        }
                    }
                }
            }
            return false;
        }"""
    )
    if not clicked_plus:
        return False

    await asyncio.sleep(0.6)

    # Click the menu item matching `model_label` (e.g., "4 Neon") inside the opened overlay/menu.
    menu_selectors = (
        f'[role="menuitem"]:has-text("{model_label}")',
        f'[role="menuitemradio"]:has-text("{model_label}")',
        f'[role="option"]:has-text("{model_label}")',
        f'li:has-text("{model_label}")',
        f'button:has-text("{model_label}")',
        f'div[role="button"]:has-text("{model_label}")',
    )
    if await _click_first_visible(page, menu_selectors, timeout_ms=2500):
        await asyncio.sleep(0.4)
        return True

    # Fallback: click the deepest visible leaf element whose text includes model_label.
    clicked_text = await page.evaluate(
        """(label) => {
            const norm = label.toLowerCase();
            const candidates = Array.from(document.querySelectorAll('div, span, button, li, a'))
                .filter(el => {
                    const rect = el.getBoundingClientRect();
                    if (rect.width === 0 || rect.height === 0) return false;
                    const txt = (el.innerText || '').trim().toLowerCase();
                    return txt === norm || (txt.includes(norm) && txt.length < 40);
                });
            if (!candidates.length) return false;
            candidates[candidates.length - 1].click();
            return true;
        }""",
        model_label,
    )
    if clicked_text:
        await asyncio.sleep(0.4)
    return bool(clicked_text)


async def _fill_and_submit_prompt(page: Page, prompt_text: str) -> bool:
    """Insert the Career Analyst prompt cleanly into the AI Mode input and submit."""
    loc = await _find_prompt_input(page)
    if loc is None:
        return False
    try:
        await loc.click()
        tag = await loc.evaluate("el => el.tagName.toLowerCase()")
        if tag in {"textarea", "input"}:
            await loc.fill(prompt_text)
        else:
            await page.keyboard.insert_text(prompt_text)
        await asyncio.sleep(0.4)

        send_selectors = (
            'button[aria-label*="Send" i]',
            'button[aria-label*="Submit" i]',
            'button[aria-label*="Отправить" i]',
            'button[aria-label*="Надіслати" i]',
            'button[aria-label*="Senden" i]',
            'button[type="submit"]',
        )
        if not await _click_first_visible(page, send_selectors, timeout_ms=1500):
            await page.keyboard.press("Enter")
        return True
    except Exception:  # noqa: BLE001
        return False


async def _collect_expanded_citations(
    page: Page,
    existing_citations: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Expand visible Google AI Mode citation/sources drawer buttons (never sidebar nav) to capture deep URLs."""
    merged: dict[str, dict[str, str]] = {
        c["url"]: c for c in existing_citations if isinstance(c, dict) and c.get("url")
    }
    try:
        clicked = await page.evaluate(
            """() => {
                const btns = Array.from(document.querySelectorAll('button, [role="button"]'));
                let hits = 0;
                const re = /(источник|сайт|ссылк|показать все|source|site|link|show all|alle anzeigen)/i;
                for (const btn of btns) {
                    if (hits >= 2) break;
                    if (btn.closest('nav, aside, form')) continue;
                    const rect = btn.getBoundingClientRect();
                    if (rect.width === 0 || rect.height === 0 || rect.left < 240) continue;
                    const label = ((btn.innerText || '') + ' ' + (btn.getAttribute('aria-label') || '')).trim();
                    if (label.length <= 60 && re.test(label)) {
                        btn.click();
                        hits += 1;
                    }
                }
                return hits;
            }"""
        )
        if clicked:
            await asyncio.sleep(1.0)
            snap = await page.evaluate(DEEP_EXTRACT_JS)
            for cit in snap.get("citationUrls") or []:
                url = cit.get("url")
                if url and url not in merged:
                    merged[url] = cit
    except Exception:  # noqa: BLE001
        pass
    return list(merged.values())


async def _wait_and_extract_response(
    page: Page,
    on_status: Callable[[str], Any] | None = None,
    max_wait_seconds: float = 210.0,
) -> tuple[str, str | None, list[dict[str, str]]]:
    """Wait until streaming + web requests finish and extract the JSON/raw response + citation URLs."""
    inflight_requests: set[Any] = set()
    last_network_ts = time.monotonic()

    def _on_request(req: Any) -> None:
        nonlocal last_network_ts
        if req.resource_type in {"xhr", "fetch"}:
            inflight_requests.add(req)
            last_network_ts = time.monotonic()

    def _on_request_done(req: Any) -> None:
        nonlocal last_network_ts
        inflight_requests.discard(req)
        last_network_ts = time.monotonic()

    page.on("request", _on_request)
    page.on("requestfinished", _on_request_done)
    page.on("requestfailed", _on_request_done)

    start_ts = time.monotonic()
    deadline = start_ts + max_wait_seconds
    last_snapshot_sig = ""
    stable_ticks = 0
    last_json: str | None = None
    latest_text = ""
    latest_citations: list[dict[str, str]] = []
    last_log_ts = start_ts

    # Allow 4 Neon Deep Research / Search time to begin streaming.
    await asyncio.sleep(3.0)

    while time.monotonic() < deadline:
        is_generating = False
        for sel in STOP_GENERATING_SELECTORS:
            try:
                if await page.locator(sel).first.is_visible(timeout=200):
                    is_generating = True
                    break
            except Exception:  # noqa: BLE001
                pass

        try:
            snap = await page.evaluate(DEEP_EXTRACT_JS)
        except Exception:  # noqa: BLE001
            snap = {"preBlocks": [], "citationUrls": [], "bodyText": ""}

        pre_blocks: list[str] = snap.get("preBlocks") or []
        citation_urls: list[dict[str, str]] = snap.get("citationUrls") or []
        body_text: str = snap.get("bodyText") or ""

        candidate_json = None
        for ct in reversed(pre_blocks):
            candidate_json = extract_json_candidate_from_text(ct)
            if candidate_json:
                break
        if not candidate_json:
            candidate_json = extract_json_candidate_from_text(body_text)

        # Build response text from code blocks if available, else tail of body_text.
        if pre_blocks:
            candidate_blocks = [b for b in pre_blocks if "exact-direct-job-url" not in b]
            response_text = "\n\n".join(candidate_blocks) if candidate_blocks else body_text
        else:
            response_text = body_text

        snapshot_sig = f"{len(pre_blocks)}:{len(response_text)}:{len(body_text)}"
        elapsed = time.monotonic() - start_ts
        network_quiet = len(inflight_requests) == 0 and (time.monotonic() - last_network_ts) >= 2.5

        if not is_generating and snapshot_sig == last_snapshot_sig and network_quiet:
            stable_ticks += 1
        else:
            stable_ticks = 0

        last_snapshot_sig = snapshot_sig
        latest_text = response_text
        latest_citations = citation_urls
        if candidate_json:
            last_json = candidate_json

        if last_json and not is_generating and stable_ticks >= 3:
            expanded_citations = await _collect_expanded_citations(page, latest_citations)
            return latest_text, last_json, expanded_citations

        # Never exit without JSON early while 4 Neon is still thinking/searching.
        if (
            not last_json
            and not is_generating
            and elapsed >= 25.0
            and len(latest_text) > 500
            and stable_ticks >= 15
            and (time.monotonic() - last_network_ts) >= 6.0
        ):
            return latest_text, None, latest_citations

        if on_status and (time.monotonic() - last_log_ts) >= 10.0:
            last_log_ts = time.monotonic()
            await _emit(
                on_status,
                f"Waiting for Google AI Mode ({int(elapsed)}s, blocks={len(pre_blocks)}, json={'ready' if last_json else 'pending'}, inflight={len(inflight_requests)})...",
            )
        await asyncio.sleep(1.0)

    expanded_citations = await _collect_expanded_citations(page, latest_citations)
    return latest_text, last_json, expanded_citations


def _resolve_chrome_cdp_endpoints(
    devtools_paths: list[Path] | None = None,
) -> list[str]:
    """Resolve Chrome DevTools CDP endpoints, supporting Chrome 136+ DevToolsActivePort."""
    endpoints: list[str] = []
    if devtools_paths is None:
        candidates: list[Path] = []
        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA", "")
            if local_app_data:
                candidates.append(Path(local_app_data) / "Google" / "Chrome" / "User Data" / "DevToolsActivePort")
        elif sys.platform == "darwin":
            candidates.append(Path.home() / "Library" / "Application Support" / "Google" / "Chrome" / "DevToolsActivePort")
        else:
            candidates.append(Path.home() / ".config" / "google-chrome" / "DevToolsActivePort")
    else:
        candidates = devtools_paths

    for port_file in candidates:
        try:
            if not port_file.is_file():
                continue
            lines = [ln.strip() for ln in port_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if len(lines) >= 2 and lines[0].isdigit() and lines[1].startswith("/"):
                ws_url = f"ws://127.0.0.1:{lines[0]}{lines[1]}"
                if ws_url not in endpoints:
                    endpoints.append(ws_url)
        except OSError:
            continue

    if "http://127.0.0.1:9222" not in endpoints:
        endpoints.append("http://127.0.0.1:9222")
    return endpoints


async def _connect_to_open_chrome(playwright_obj: Any, on_status: Callable[[str], Any] | None = None) -> Any:
    """Connect Playwright to the user's open Chrome via DevToolsActivePort ws:// or :9222."""
    endpoints = _resolve_chrome_cdp_endpoints()
    last_exc: Exception | None = None
    for endpoint in endpoints:
        try:
            if on_status:
                await _emit(
                    on_status,
                    f"Connecting to open Google Chrome ({endpoint.split('/devtools')[0]}) — click Allow if Chrome asks...",
                )
            return await playwright_obj.chromium.connect_over_cdp(endpoint, timeout=30000)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise RuntimeError(
        "Could not connect to open Google Chrome (checked DevToolsActivePort and http://127.0.0.1:9222). "
        "Make sure Remote Debugging is enabled in Chrome (`chrome://inspect/#remote-debugging` or `--remote-debugging-port=9222`) "
        "and click Allow if Chrome displays a confirmation dialog. "
        f"Detail: {last_exc}"
    )


async def run_google_ai_mode_search(
    analyst_prompt: str,
    browser_profile_dir: Path,
    browser_mode: str = "chromium",
    ai_mode_model: str = "4 Neon",
    on_status: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Deterministically drive Google AI Mode (`udm=50`) via Playwright and extract response."""
    return await run_in_proactor_loop(
        lambda: _run_google_ai_mode_search_impl(
            analyst_prompt=analyst_prompt,
            browser_profile_dir=browser_profile_dir,
            browser_mode=browser_mode,
            ai_mode_model=ai_mode_model,
            on_status=on_status,
        )
    )


async def _run_google_ai_mode_search_impl(
    analyst_prompt: str,
    browser_profile_dir: Path,
    browser_mode: str = "chromium",
    ai_mode_model: str = "4 Neon",
    on_status: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Internal implementation executed inside a Windows ProactorEventLoop."""
    browser_profile_dir.mkdir(parents=True, exist_ok=True)
    mode = (browser_mode or "chromium").strip().lower()

    async with async_playwright() as p:
        cdp_browser = None
        persistent_ctx = None
        page: Page | None = None
        close_browser_on_exit = False

        try:
            if mode == "chrome":
                try:
                    cdp_browser = await _connect_to_open_chrome(p, on_status=on_status)
                except Exception as exc:  # noqa: BLE001
                    return {
                        "ok": False,
                        "reason": "chrome_cdp_unavailable",
                        "error": str(exc),
                    }
                ctx = cdp_browser.contexts[0] if cdp_browser.contexts else await cdp_browser.new_context()
                page = await ctx.new_page()
            else:
                try:
                    persistent_ctx = await p.chromium.launch_persistent_context(
                        str(browser_profile_dir.resolve()),
                        channel="chrome",
                        headless=False,
                    )
                except Exception:  # noqa: BLE001
                    persistent_ctx = await p.chromium.launch_persistent_context(
                        str(browser_profile_dir.resolve()),
                        headless=False,
                    )
                close_browser_on_exit = True
                page = (
                    persistent_ctx.pages[0]
                    if persistent_ctx.pages
                    else await persistent_ctx.new_page()
                )

            if on_status:
                await _emit(on_status, f"Opening Google AI Mode ({AI_MODE_URL})...")

            await page.goto(AI_MODE_URL, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(1.5)
            await _click_first_visible(page, COOKIE_ACCEPT_SELECTORS, timeout_ms=2000)

            blocker = await _detect_blocker(page)
            if blocker:
                close_browser_on_exit = False
                return {
                    "ok": False,
                    "reason": blocker,
                    "error": (
                        f"Google AI Mode requires manual {blocker}. "
                        "Complete sign-in / verification in the visible browser window and run Stage 1 again."
                    ),
                }

            await _click_first_visible(page, AI_MODE_TAB_SELECTORS, timeout_ms=1200)

            model_selected = await _select_ai_mode_model(page, ai_mode_model)
            if on_status:
                await _emit(
                    on_status,
                    f"Model `{ai_mode_model}` selection: {'OK' if model_selected else 'menu not found, using active model'}. Submitting Deep Research prompt...",
                )

            submitted = await _fill_and_submit_prompt(page, analyst_prompt)
            if not submitted:
                return {
                    "ok": False,
                    "reason": "ui_selector_mismatch",
                    "error": "Could not locate Google AI Mode prompt input box deterministically.",
                }

            raw_text, json_str, citation_urls = await _wait_and_extract_response(
                page=page,
                on_status=on_status,
            )

            if not json_str and not raw_text.strip():
                return {
                    "ok": False,
                    "reason": "empty_response",
                    "error": "Timed out waiting for Google AI Mode response.",
                }

            cleaned_citations = []
            seen_cit_urls: set[str] = set()
            for cit in citation_urls:
                resolved = unwrap_google_redirect_url(str(cit.get("url") or ""))
                if resolved and resolved not in seen_cit_urls:
                    seen_cit_urls.add(resolved)
                    cleaned_citations.append(
                        {
                            "url": resolved,
                            "text": clean_ai_text(str(cit.get("text") or "")),
                        }
                    )

            return {
                "ok": True,
                "model_selected": model_selected,
                "raw_text": clean_ai_text(raw_text),
                "json_text": json_str,
                "citation_urls": cleaned_citations,
            }
        finally:
            if page is not None and mode == "chrome":
                try:
                    await page.close()
                except Exception:  # noqa: BLE001
                    pass
            if persistent_ctx is not None and close_browser_on_exit:
                try:
                    await persistent_ctx.close()
                except Exception:  # noqa: BLE001
                    pass
            if cdp_browser is not None:
                try:
                    await cdp_browser.close()
                except Exception:  # noqa: BLE001
                    pass
