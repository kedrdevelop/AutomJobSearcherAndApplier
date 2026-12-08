"""Custom local browser-use toolset for job application forms.

Provides four deterministic local actions to the isolated browser-use agent:
1. `get_candidate_profile`: reads candidate profile & `do_not_invent` rules.
2. `get_cover_letter_text`: returns AI-cleaned plain-text cover letter & short message.
3. `prepare_cover_letter_pdf`: renders a temporary cover-letter PDF on demand via
   HTML + Chromium Print-to-PDF only when the target form requires a PDF upload.
4. `report_application_result`: records the structured application outcome.

Compatible with both `browser-use` 1.x (`Tools`) and 0.x (`Controller`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

from app.services.pdf_renderer import render_cover_letter_pdf_bytes
from app.services.text_cleaner import clean_ai_text


def _clean_nested(value: Any) -> Any:
    """Recursively strip AI traces from strings inside profile structures."""
    if isinstance(value, str):
        return clean_ai_text(value)
    if isinstance(value, list):
        return [_clean_nested(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _clean_nested(v) for k, v in value.items()}
    return value


@dataclass
class JobApplicationToolContext:
    """Per-run state and plain Python handlers for browser-use custom actions."""

    job: dict[str, Any]
    profile: dict[str, Any]
    cv_workspace_path: Path
    workspace_dir: Path
    templates_dir: Path
    auto_submit: bool = False
    result: dict[str, Any] | None = field(default=None)
    generated_cover_pdf: Path | None = field(default=None)

    def get_candidate_profile(self) -> str:
        """Return candidate profile facts and `do_not_invent` constraints as JSON."""
        payload = _clean_nested(
            {
                "personal": self.profile.get("personal", {}),
                "summary": self.profile.get("summary", ""),
                "experience": self.profile.get("experience", []),
                "education": self.profile.get("education", []),
                "projects": self.profile.get("projects", []),
                "skills": self.profile.get("skills", []),
                "languages_spoken": self.profile.get("languages_spoken", []),
                "targeting": self.profile.get("targeting", {}),
                "application_details": self.profile.get("application_details", {}),
                "do_not_invent": self.profile.get("do_not_invent", []),
                "cv_file_path": str(self.cv_workspace_path),
                "cv_filename": self.cv_workspace_path.name,
            }
        )
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def get_cover_letter_text(self) -> str:
        """Return cleaned plain-text cover letter and short application message."""
        payload = {
            "short_message": clean_ai_text(str(self.job.get("short_message") or "")),
            "cover_letter_text": clean_ai_text(str(self.job.get("cover_letter_text") or "")),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    async def prepare_cover_letter_pdf(self) -> str:
        """Render temporary Cover_Letter.pdf on demand via browser Print-to-PDF."""
        cover_text = clean_ai_text(str(self.job.get("cover_letter_text") or "")).strip()
        if not cover_text:
            return json.dumps(
                {
                    "created": False,
                    "reason": "No cover_letter_text available on this job record.",
                },
                ensure_ascii=False,
            )

        if self.generated_cover_pdf and self.generated_cover_pdf.is_file():
            return json.dumps(
                {
                    "created": True,
                    "file_path": str(self.generated_cover_pdf),
                    "filename": self.generated_cover_pdf.name,
                },
                ensure_ascii=False,
            )

        pdf_bytes = await render_cover_letter_pdf_bytes(
            templates_dir=self.templates_dir,
            profile=self.profile,
            job=self.job,
        )
        target_path = self.workspace_dir / "Cover_Letter.pdf"
        target_path.write_bytes(pdf_bytes)
        self.generated_cover_pdf = target_path
        return json.dumps(
            {
                "created": True,
                "file_path": str(target_path),
                "filename": target_path.name,
            },
            ensure_ascii=False,
        )

    def report_application_result(
        self,
        status: str,
        reason: str,
        details: str = "",
    ) -> str:
        """Normalize and record the structured outcome of the browser run."""
        normalized_status = clean_ai_text(status).strip().lower()
        normalized_reason = clean_ai_text(reason).strip().lower()
        cleaned_details = clean_ai_text(details).strip()

        if normalized_status == "applied" and self.auto_submit:
            db_status = "applied"
            final_reason = normalized_reason or "submitted"
        elif normalized_status in {"ready_for_review", "awaiting_user_submit"}:
            db_status = "needs_manual"
            final_reason = normalized_reason or "awaiting_user_submit"
        else:
            db_status = "needs_manual"
            final_reason = normalized_reason or "manual_intervention_required"

        self.result = {
            "status": db_status,
            "reason": final_reason,
            "details": cleaned_details or "Browser form session finished.",
        }
        return json.dumps(self.result, ensure_ascii=False)


def build_browser_use_tools(context: JobApplicationToolContext) -> Any:
    """Register local job-application actions on browser-use Tools (or Controller fallback)."""
    try:
        from browser_use import Tools  # type: ignore[import-not-found]

        registry = Tools()
    except ImportError:
        from browser_use import Controller  # type: ignore[import-not-found]

        registry = Controller()

    @registry.action(
        "Read the candidate's personal details, work history, skills, CV path, and do_not_invent rules."
    )
    def get_candidate_profile() -> str:
        return context.get_candidate_profile()

    @registry.action(
        "Read the cleaned plain-text cover letter and short application message for pasting into text fields."
    )
    def get_cover_letter_text() -> str:
        return context.get_cover_letter_text()

    @registry.action(
        "Generate a temporary Cover_Letter.pdf file on demand ONLY if the form explicitly requires a PDF upload."
    )
    async def prepare_cover_letter_pdf() -> str:
        return await context.prepare_cover_letter_pdf()

    @registry.action(
        "Report the final application status: status ('applied', 'ready_for_review', or 'needs_manual'), "
        "reason (e.g. 'submitted', 'awaiting_user_submit', 'captcha', 'login_required', 'form_error'), and details."
    )
    def report_application_result(status: str, reason: str, details: str = "") -> str:
        return context.report_application_result(status=status, reason=reason, details=details)

    return registry
