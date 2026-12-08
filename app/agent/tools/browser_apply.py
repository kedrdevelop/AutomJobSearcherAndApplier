"""Isolated local browser-use tool for filling job application forms.

Modeled on browser-use's local `find_and_apply_to_jobs.py` workflow:
- Runs strictly locally using a persistent Chrome/Chromium user_data_dir.
- Keeps DOM steps isolated from the main Google ADK conversation context.
- Prefers plain-text cover letters for form textareas/emails, generating a
  temporary PDF via Print-to-PDF only if a file upload is required.
- Pauses before clicking the final Submit button when `auto_submit=False`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from app.agent.tools.pdf_gen import create_temp_cover_letter_pdf
from app.services.text_cleaner import clean_ai_text


async def apply_with_browser_use(
    job: dict[str, Any],
    cv_path: Path,
    profile: dict[str, Any],
    browser_profile_dir: Path,
    templates_dir: Path,
    model_name: str = "gemini-2.5-flash-lite",
    api_key: str = "",
    auto_submit: bool = False,
) -> dict[str, Any]:
    """Open a local browser session via browser-use to fill an application form.

    Returns a structured status dictionary:
        {"status": "applied" | "needs_manual", "reason": str, "details": str}
    """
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

    cover_letter_text = clean_ai_text(job.get("cover_letter_text") or "")
    short_message = clean_ai_text(job.get("short_message") or "")
    personal = profile.get("personal", {})

    try:
        from browser_use import Agent, Browser, ChatGoogle
    except ImportError as exc:
        return {
            "status": "needs_manual",
            "reason": "browser_use_not_installed",
            "details": f"Install browser-use dependencies to run browser automation: {exc}",
        }

    browser_profile_dir.mkdir(parents=True, exist_ok=True)
    submit_instruction = (
        "Click the final Submit / Absenden button only after verifying all required fields."
        if auto_submit
        else "STOP right before clicking the final Submit / Absenden button so the user can review and submit manually."
    )

    async with create_temp_cover_letter_pdf(templates_dir, profile, job) as temp_cover_pdf:
        available_paths = [str(cv_path.resolve())]
        if cover_letter_text:
            available_paths.append(str(temp_cover_pdf.resolve()))

        task = (
            f"1. Navigate to {url}.\n"
            "2. Dismiss cookie banners if present and open the application form.\n"
            "3. Fill personal details strictly from this profile data (do not invent anything):\n"
            f"   - Full name: {personal.get('full_name', '')}\n"
            f"   - Email: {personal.get('email', '')}\n"
            f"   - Phone: {personal.get('phone', '')}\n"
            f"   - Location: {personal.get('location', '')}\n"
            f"   - LinkedIn: {personal.get('linkedin', '')}\n"
            f"   - Portfolio: {personal.get('portfolio', '')}\n"
            f"4. Upload CV PDF from: {cv_path.resolve()}\n"
            "5. If there is a message/cover-letter text box, paste the cleaned text below.\n"
            f"   Short message: {short_message}\n"
            f"   Full cover letter text: {cover_letter_text}\n"
            f"   If the form explicitly requires a cover letter PDF file upload, upload: {temp_cover_pdf.resolve()}\n"
            f"6. {submit_instruction}\n"
            "7. If you encounter a CAPTCHA, login wall, or broken required field, stop immediately and explain why."
        )

        browser = Browser(
            headless=False,
            user_data_dir=str(browser_profile_dir.resolve()),
        )
        llm = ChatGoogle(model=model_name, api_key=effective_key)
        agent = Agent(
            task=task,
            llm=llm,
            browser=browser,
            available_file_paths=available_paths,
        )

        try:
            history = await agent.run(max_steps=25)
            final_text = clean_ai_text(str(history.final_result() or ""))
            if any(token in final_text.lower() for token in ("captcha", "login", "blocked", "error")):
                return {
                    "status": "needs_manual",
                    "reason": "manual_intervention_required",
                    "details": final_text,
                }
            return {
                "status": "applied" if auto_submit else "needs_manual",
                "reason": "submitted" if auto_submit else "awaiting_user_submit",
                "details": final_text or "Form prepared in local browser.",
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "status": "needs_manual",
                "reason": "browser_error",
                "details": str(exc),
            }
        finally:
            await browser.close()
