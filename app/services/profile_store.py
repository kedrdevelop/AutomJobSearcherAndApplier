"""User profile (`profile.yaml`) and CV PDF storage service."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
from typing import Any

import yaml

from app.services.text_cleaner import clean_ai_text


class ProfileStore:
    """Manage the local user profile YAML and uploaded CV PDFs."""

    def __init__(self, profile_path: Path, cv_dir: Path, example_profile_path: Path) -> None:
        self.profile_path = Path(profile_path)
        self.cv_dir = Path(cv_dir)
        self.catalog_path = self.cv_dir / "catalog.json"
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

    def _load_catalog(self) -> dict[str, dict[str, Any]]:
        """Load per-CV metadata catalog (`label`, `language`, `target_roles`, `notes`)."""
        if not self.catalog_path.is_file():
            return {}
        try:
            raw = json.loads(self.catalog_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_catalog(self, catalog: dict[str, dict[str, Any]]) -> None:
        """Persist per-CV metadata catalog."""
        self.catalog_path.write_text(
            json.dumps(catalog, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def list_cvs(self) -> list[dict[str, Any]]:
        """List stored CV PDF files ordered newest-first with selection metadata."""
        catalog = self._load_catalog()
        files = sorted(
            self.cv_dir.glob("*.pdf"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        items: list[dict[str, Any]] = []
        for f in files:
            meta = catalog.get(f.name, {})
            items.append(
                {
                    "filename": f.name,
                    "size_bytes": f.stat().st_size,
                    "modified_at": f.stat().st_mtime,
                    "label": meta.get("label") or f.stem,
                    "language": meta.get("language") or "any",
                    "target_roles": meta.get("target_roles") or [],
                    "notes": meta.get("notes") or "",
                }
            )
        return items

    def get_active_cv(self) -> Path | None:
        """Return the path to the most recently uploaded CV PDF, if any."""
        files = sorted(
            self.cv_dir.glob("*.pdf"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        return files[0] if files else None

    def get_cv_path(self, filename: str | None = None) -> Path | None:
        """Return the requested CV path if present, otherwise fall back to the newest CV."""
        if filename:
            safe_name = Path(filename).name
            candidate = self.cv_dir / safe_name
            if candidate.is_file() and candidate.parent == self.cv_dir:
                return candidate
        return self.get_active_cv()

    def update_cv_metadata(
        self,
        filename: str,
        label: str | None = None,
        language: str | None = None,
        target_roles: list[str] | None = None,
        notes: str | None = None,
    ) -> dict[str, Any] | None:
        """Update selection metadata for an existing CV PDF file."""
        safe_name = Path(filename).name
        target = self.cv_dir / safe_name
        if not (target.is_file() and target.parent == self.cv_dir):
            return None

        catalog = self._load_catalog()
        entry = dict(catalog.get(safe_name, {}))
        if label is not None:
            entry["label"] = clean_ai_text(label).strip() or target.stem
        if language is not None:
            entry["language"] = clean_ai_text(language).strip().lower() or "any"
        if target_roles is not None:
            entry["target_roles"] = [
                clean_ai_text(str(role)).strip()
                for role in target_roles
                if str(role).strip()
            ]
        if notes is not None:
            entry["notes"] = clean_ai_text(notes).strip()

        catalog[safe_name] = entry
        self._save_catalog(catalog)
        return next((item for item in self.list_cvs() if item["filename"] == safe_name), None)

    def save_cv(self, filename: str, content: bytes) -> dict[str, Any]:
        """Validate and store an uploaded CV PDF file."""
        if not content.startswith(b"%PDF"):
            raise ValueError("Uploaded file must be a valid PDF document")
        safe_name = self._safe_filename(filename)
        target = self.cv_dir / safe_name
        target.write_bytes(content)

        catalog = self._load_catalog()
        if safe_name not in catalog:
            catalog[safe_name] = {
                "label": target.stem,
                "language": "any",
                "target_roles": [],
                "notes": "",
            }
            self._save_catalog(catalog)
        return next(item for item in self.list_cvs() if item["filename"] == safe_name)

    def delete_cv(self, filename: str) -> bool:
        """Remove a stored CV PDF by sanitized filename and clean its catalog entry."""
        safe_name = Path(filename).name
        target = self.cv_dir / safe_name
        if target.is_file() and target.parent == self.cv_dir:
            target.unlink()
            catalog = self._load_catalog()
            if safe_name in catalog:
                del catalog[safe_name]
                self._save_catalog(catalog)
            return True
        return False
