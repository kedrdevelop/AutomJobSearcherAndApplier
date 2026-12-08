"""User profile (`profile.yaml`) and CV PDF storage service."""

from __future__ import annotations

from pathlib import Path
import re
import shutil
from typing import Any

import yaml


class ProfileStore:
    """Manage the local user profile YAML and uploaded CV PDFs."""

    def __init__(self, profile_path: Path, cv_dir: Path, example_profile_path: Path) -> None:
        self.profile_path = Path(profile_path)
        self.cv_dir = Path(cv_dir)
        self.example_profile_path = Path(example_profile_path)
        self.profile_path.parent.mkdir(parents=True, exist_ok=True)
        self.cv_dir.mkdir(parents=True, exist_ok=True)
        self.ensure_initialized()

    def ensure_initialized(self) -> None:
        """Seed `profile.yaml` from the generic example template on first run."""
        if not self.profile_path.exists():
            if self.example_profile_path.exists():
                shutil.copyfile(self.example_profile_path, self.profile_path)
            else:
                self.save_profile(
                    {
                        "personal": {},
                        "targeting": {"roles": [], "locations": [], "min_fit_score": 70},
                        "summary": "",
                        "experience": [],
                        "projects": [],
                        "skills": [],
                        "do_not_invent": [],
                        "documents": {"accent_color": "#B55239", "default_language": "en"},
                    }
                )

    def load_profile(self) -> dict[str, Any]:
        """Read and parse `profile.yaml`."""
        self.ensure_initialized()
        data = yaml.safe_load(self.profile_path.read_text(encoding="utf-8")) or {}
        return data if isinstance(data, dict) else {}

    def save_profile(self, profile: dict[str, Any]) -> dict[str, Any]:
        """Persist `profile.yaml` cleanly as UTF-8 YAML."""
        rendered = yaml.safe_dump(
            profile,
            allow_unicode=True,
            sort_keys=False,
            default_flow_style=False,
        )
        self.profile_path.write_text(rendered, encoding="utf-8")
        return self.load_profile()

    @staticmethod
    def _safe_filename(filename: str) -> str:
        """Sanitize an uploaded PDF filename to prevent path traversal."""
        base = Path(filename).name
        sanitized = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._")
        if not sanitized:
            sanitized = "resume.pdf"
        if not sanitized.lower().endswith(".pdf"):
            sanitized += ".pdf"
        return sanitized

    def list_cvs(self) -> list[dict[str, Any]]:
        """List stored CV PDF files ordered newest-first."""
        files = sorted(
            self.cv_dir.glob("*.pdf"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        return [
            {
                "filename": f.name,
                "size_bytes": f.stat().st_size,
                "modified_at": f.stat().st_mtime,
            }
            for f in files
        ]

    def get_active_cv(self) -> Path | None:
        """Return the path to the most recently uploaded CV PDF, if any."""
        files = sorted(
            self.cv_dir.glob("*.pdf"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        return files[0] if files else None

    def save_cv(self, filename: str, content: bytes) -> dict[str, Any]:
        """Validate and store an uploaded CV PDF file."""
        if not content.startswith(b"%PDF"):
            raise ValueError("Uploaded file must be a valid PDF document")
        safe_name = self._safe_filename(filename)
        target = self.cv_dir / safe_name
        target.write_bytes(content)
        return {
            "filename": target.name,
            "size_bytes": target.stat().st_size,
            "modified_at": target.stat().st_mtime,
        }

    def delete_cv(self, filename: str) -> bool:
        """Remove a stored CV PDF by sanitized filename."""
        safe_name = Path(filename).name
        target = self.cv_dir / safe_name
        if target.is_file() and target.parent == self.cv_dir:
            target.unlink()
            return True
        return False
