"""Isolated local browser-use tool for filling job application forms.

Modeled on browser-use's local `find_and_apply_to_jobs.py` workflow:
- Runs strictly locally in a visible Chrome/Chromium window with a persistent
  `user_data_dir` so existing sessions and cookies are reused.
- Registers dedicated local actions (`get_candidate_profile`,
  `get_cover_letter_text`, `prepare_cover_letter_pdf`,
  `report_application_result`) via `browser_tools.py`.
- Supports both `browser-use` 1.x (`Tools`, `workspace`) and 0.x
  (`Controller`, `available_file_paths`).
- Keeps the browser window open before final submission when `auto_submit=False`.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import inspect
import os
from pathlib import Path
import shutil
import sys
import tempfile
from typing import Any, TypeVar

from app.agent.tools.browser_tools import (
    JobApplicationToolContext,
    build_browser_use_tools,
)
from app.services.text_cleaner import clean_ai_text

_T = TypeVar("_T")


async def run_in_proactor_loop(coro_factory: Callable[[], Awaitable[_T]]) -> _T:
    """Execute a subprocess-using async coroutine inside a Windows ProactorEventLoop.

    Uvicorn with ``reload=True`` runs ``SelectorEventLoop`` on Windows, which breaks
    ``browser-use`` and ``playwright`` subprocess spawning. Running inside a worker
    thread with ``ProactorEventLoop`` keeps hot-reload intact and isolates browser work.
    """
    if sys.platform == "win32":
        running_loop = asyncio.get_running_loop()
        if not isinstance(running_loop, asyncio.ProactorEventLoop):
            def _runner() -> _T:
                return asyncio.run(coro_factory(), loop_factory=asyncio.ProactorEventLoop)

            return await asyncio.to_thread(_runner)
    return await coro_factory()


def _resolve_browser_use_imports() -> tuple[Any, Any, Any]:
    """Import Agent, Browser, and ChatGoogle across browser-use 0.x/1.x layouts."""
    from browser_use import Agent, Browser  # type: ignore[import-not-found]

    try:
        from browser_use import ChatGoogle  # type: ignore[import-not-found]
    except ImportError:
        from browser_use.llm import ChatGoogle  # type: ignore[import-not-found]

    return Agent, Browser, ChatGoogle


def _create_local_browser(
    BrowserCls: Any,
    browser_profile_dir: Path,
    browser_mode: str = "chromium",
    headless: bool = False,
    keep_alive: bool = False,
) -> Any:
    """Create a local browser instance compatible with browser-use 1.0+ and 0.x.

    - ``browser_mode == "chrome"`` attaches to the user's running Chrome
      (when started with remote debugging / testing mode enabled).
    - ``browser_mode == "chromium"`` launches a visible local Playwright Chromium
      with a dedicated persistent ``user_data_dir``.
    """
    profile_path = str(browser_profile_dir.resolve())
    mode = (browser_mode or "chromium").strip().lower()
    try:
        if mode == "chrome":
            return BrowserCls("chrome", keep_alive=keep_alive)
        return BrowserCls(
            "chromium",
            headless=headless,
            user_data_dir=profile_path,
            keep_alive=keep_alive,
        )
    except TypeError:
        try:
            return BrowserCls(headless=headless, user_data_dir=profile_path)
        except TypeError:
            from browser_use import BrowserConfig  # type: ignore[import-not-found]

            return BrowserCls(
                config=BrowserConfig(
                    headless=headless,
                    extra_chromium_args=[f"--user-data-dir={profile_path}"],
                )
            )


async def apply_with_browser_use(
    job: dict[str, Any],
    cv_path: Path,
    profile: dict[str, Any],
    browser_profile_dir: Path,
    templates_dir: Path,
    model_name: str = "gemini-3.5-flash-lite",
    api_key: str = "",
    auto_submit: bool = False,
    browser_mode: str = "chromium",
) -> dict[str, Any]:
    """Open a local browser session via browser-use to fill an application form.

    Returns a structured status dictionary:
        {"status": "applied" | "needs_manual", "reason": str, "details": str}
    """
    return await run_in_proactor_loop(
        lambda: _apply_with_browser_use_impl(
            job=job,
            cv_path=cv_path,
            profile=profile,
            browser_profile_dir=browser_profile_dir,
            templates_dir=templates_dir,
            model_name=model_name,
            api_key=api_key,
            auto_submit=auto_submit,
            browser_mode=browser_mode,
        )
    )


async def _apply_with_browser_use_impl(
    job: dict[str, Any],
    cv_path: Path,
    profile: dict[str, Any],
    browser_profile_dir: Path,
    templates_dir: Path,
    model_name: str = "gemini-3.5-flash-lite",
    api_key: str = "",
    auto_submit: bool = False,
    browser_mode: str = "chromium",
) -> dict[str, Any]:
    """Internal implementation executed inside a Windows ProactorEventLoop."""
    if not cv_path.is_file():
        return {
            "status": "needs_manual",
            "reason": "missing_cv",
            "details": f"CV file not found at {cv_path}",
        }

    url = str(job.get("url", "")).strip()
    if not url:
        return {
            "status": "needs_manual",
            "reason": "missing_url",
            "details": "Job record has no application URL.",
        }

    effective_key = api_key or os.getenv("GOOGLE_API_KEY", "")
    if not effective_key:
        return {
            "status": "needs_manual",
            "reason": "missing_api_key",
            "details": "GOOGLE_API_KEY is not configured.",
        }

    try:
        AgentCls, BrowserCls, ChatGoogleCls = _resolve_browser_use_imports()
    except ImportError as exc:
        return {
            "status": "needs_manual",
            "reason": "browser_use_not_installed",
            "details": f"Install browser-use dependencies to run browser automation: {exc}",
        }

    browser_profile_dir.mkdir(parents=True, exist_ok=True)
    personal = profile.get("personal", {})
    submit_instruction = (
        "After verifying every required field, click the final Submit / Absenden button, "
        "confirm submission, and call `report_application_result(status='applied', reason='submitted', details=...)`."
        if auto_submit
        else "STOP right before clicking the final Submit / Absenden button. Do NOT submit. "
        "Call `report_application_result(status='ready_for_review', reason='awaiting_user_submit', details=...)`."
    )

    with tempfile.TemporaryDirectory(prefix="automjob_ws_") as tmp_dir:
        workspace_dir = Path(tmp_dir)
        staged_cv = workspace_dir / cv_path.name
        shutil.copyfile(cv_path, staged_cv)

        context = JobApplicationToolContext(
            job=job,
            profile=profile,
            cv_workspace_path=staged_cv,
            workspace_dir=workspace_dir,
            templates_dir=templates_dir,
            auto_submit=auto_submit,
        )
        registry = build_browser_use_tools(context)

        needs_cl = bool(job.get("needs_cover_letter", True)) and bool(
            clean_ai_text(str(job.get("cover_letter_text") or "")).strip()
        )
        cl_step = (
            "5. Call `get_cover_letter_text()` to obtain the cleaned `short_message` and `cover_letter_text`:\n"
            "   - Paste them into any message / cover-letter text box.\n"
            "   - ONLY if the form explicitly requires a separate Cover Letter PDF file upload, "
            "call `prepare_cover_letter_pdf()` first and upload the returned `Cover_Letter.pdf` path.\n"
            if needs_cl
            else "5. No Cover Letter (CL) is needed for this job. Leave optional cover-letter upload fields empty "
            "(if a short message field is required, call `get_cover_letter_text()` for `short_message`).\n"
        )

        task = (
            f"1. Navigate to {url}.\n"
            "2. Dismiss cookie banners if present and open the job application form.\n"
            "3. Call `get_candidate_profile()` if you need full details or `do_not_invent` rules "
            "to answer screening questions truthfully.\n"
            "   Key details:\n"
            f"   - Full name: {clean_ai_text(str(personal.get('full_name', '')))}\n"
            f"   - Email: {clean_ai_text(str(personal.get('email', '')))}\n"
            f"   - Phone: {clean_ai_text(str(personal.get('phone', '')))}\n"
            f"   - Location: {clean_ai_text(str(personal.get('location', '')))}\n"
            f"4. Upload the selected CV PDF file `{staged_cv.name}` (path: `{staged_cv}`) into the CV/Resume upload field.\n"
            f"{cl_step}"
            f"6. {submit_instruction}\n"
            "7. If a CAPTCHA, login wall, or broken required field blocks progress, STOP immediately "
            "and call `report_application_result(status='needs_manual', reason='captcha' or 'login_required' or 'form_error', details=...)`."
        )

        browser = _create_local_browser(
            BrowserCls,
            browser_profile_dir,
            browser_mode=browser_mode,
            headless=False,
            keep_alive=not auto_submit,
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

        if "workspace" in init_params:
            agent_kwargs["workspace"] = workspace_dir
        elif "available_file_paths" in init_params:
            agent_kwargs["available_file_paths"] = [
                str(staged_cv),
                str(workspace_dir / "Cover_Letter.pdf"),
            ]

        agent = AgentCls(**agent_kwargs)
        should_close_browser = True

        try:
            history = await agent.run(max_steps=25)
            if context.result is not None:
                result = context.result
            else:
                final_text = clean_ai_text(str(history.final_result() or ""))
                lowered = final_text.lower()
                if any(token in lowered for token in ("captcha", "login", "blocked", "error")):
                    result = {
                        "status": "needs_manual",
                        "reason": "manual_intervention_required",
                        "details": final_text,
                    }
                else:
                    result = {
                        "status": "applied" if auto_submit else "needs_manual",
                        "reason": "submitted" if auto_submit else "awaiting_user_submit",
                        "details": final_text or "Form prepared in local browser.",
                    }

            if not auto_submit and result.get("reason") == "awaiting_user_submit":
                # Keep the visible browser window open so the user can review and click Submit.
                should_close_browser = False

            return result
        except Exception as exc:  # noqa: BLE001
            return {
                "status": "needs_manual",
                "reason": "browser_error",
                "details": clean_ai_text(str(exc)),
            }
        finally:
            if should_close_browser:
                stop_fn = getattr(browser, "stop", None) or getattr(browser, "close", None)
                if callable(stop_fn):
                    await stop_fn()
