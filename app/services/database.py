"""SQLite persistence layer for jobs, sources, pipeline runs, and UI settings."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from app.services.text_cleaner import clean_ai_text, clean_ai_url

JOB_STATUSES = {
    "new",
    "evaluated",
    "draft_ready",
    "approved",
    "applied",
    "needs_manual",
    "skipped",
}

DEFAULT_SEARCH_PRIORITIES: dict[str, Any] = {
    "direct_company_weight": 8,
    "role_fit_weight": 8,
    "location_weight": 6,
    "language_fit_weight": 5,
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "search_model": "gemini-3.5-flash-lite",
    "max_age_days": 2,
    "only_direct_links": False,
    "max_jobs_default": 10,
    "search_country": "Germany",
    "exclude_keywords": [],
    "location_aliases": {
        "münchen": ["munich", "muenchen"],
        "deutschland": ["germany"],
    },
    "search_priorities": dict(DEFAULT_SEARCH_PRIORITIES),
    "search_queries": [],
}


def canonicalize_url(url: str) -> str:
    """Normalize a job URL by stripping tracking query parameters while keeping IDs and `--` hyphens."""
    cleaned = clean_ai_url(url)
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if not parsed.scheme or not parsed.netloc:
        return cleaned
    drop_prefixes = ("utm_", "fbclid", "gclid", "trk", "refid", "trackingid")
    kept_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith(drop_prefixes)
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            "",
            urlencode(kept_query, doseq=True),
            "",
        )
    )


def _utc_now() -> str:
    """Return ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    """SQLite database manager with URL deduplication and CSV export."""

    def __init__(
        self,
        db_path: Path,
        csv_path: Path | None = None,
        default_settings: dict[str, Any] | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.csv_path = Path(csv_path) if csv_path else None
        self._defaults = {**DEFAULT_SETTINGS, **(default_settings or {})}
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        """Open a SQLite connection configured with row factory and foreign keys."""
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def initialize(self) -> None:
        """Create schema tables if they do not yet exist."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL UNIQUE,
                    source_type TEXT NOT NULL DEFAULT 'career_page',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    discovered_by TEXT NOT NULL DEFAULT 'user',
                    last_checked_at TEXT,
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    company TEXT DEFAULT '',
                    location TEXT DEFAULT '',
                    language TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    fit_score INTEGER,
                    fit_reason TEXT DEFAULT '',
                    posted_at TEXT DEFAULT '',
                    dealbreakers_json TEXT DEFAULT '[]',
                    angles_json TEXT DEFAULT '[]',
                    needs_cover_letter INTEGER NOT NULL DEFAULT 1,
                    selected_cv_filename TEXT DEFAULT '',
                    cover_letter_text TEXT DEFAULT '',
                    short_message TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'new',
                    notes TEXT DEFAULT '',
                    source_id INTEGER REFERENCES sources(id) ON DELETE SET NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    summary TEXT DEFAULT '',
                    started_at TEXT NOT NULL,
                    finished_at TEXT
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                );
                """
            )
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(jobs)").fetchall()
            }
            if "needs_cover_letter" not in existing_cols:
                conn.execute(
                    "ALTER TABLE jobs ADD COLUMN needs_cover_letter INTEGER NOT NULL DEFAULT 1"
                )
            if "selected_cv_filename" not in existing_cols:
                conn.execute(
                    "ALTER TABLE jobs ADD COLUMN selected_cv_filename TEXT DEFAULT ''"
                )
            if "fit_reason" not in existing_cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN fit_reason TEXT DEFAULT ''")
            if "posted_at" not in existing_cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN posted_at TEXT DEFAULT ''")
            if "is_direct_link" not in existing_cols:
                conn.execute(
                    "ALTER TABLE jobs ADD COLUMN is_direct_link INTEGER NOT NULL DEFAULT 1"
                )
            if "source_url" not in existing_cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN source_url TEXT DEFAULT ''")
            if "source_board" not in existing_cols:
                conn.execute("ALTER TABLE jobs ADD COLUMN source_board TEXT DEFAULT ''")
            if "published_at_iso" not in existing_cols:
                conn.execute(
                    "ALTER TABLE jobs ADD COLUMN published_at_iso TEXT DEFAULT ''"
                )
            for key, value in self._defaults.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value_json) VALUES (?, ?)",
                    (key, json.dumps(value)),
                )

    # ------------------------------------------------------------------
    # Sources CRUD
    # ------------------------------------------------------------------
    def _row_to_source(self, row: sqlite3.Row) -> dict[str, Any]:
        """Convert a SQLite source row to a JSON-serializable dict."""
        data = dict(row)
        data["enabled"] = bool(data["enabled"])
        return data

    def list_sources(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        """Return all configured job sources ordered by id."""
        query = "SELECT * FROM sources"
        if enabled_only:
            query += " WHERE enabled = 1"
        query += " ORDER BY id ASC"
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()
        return [self._row_to_source(r) for r in rows]

    def add_source(
        self,
        name: str,
        url: str,
        source_type: str = "career_page",
        enabled: bool = True,
        discovered_by: str = "user",
        notes: str = "",
    ) -> dict[str, Any]:
        """Insert or update a job source keyed by URL."""
        clean_url = clean_ai_url(url)
        if not clean_url:
            raise ValueError("Source URL cannot be empty")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sources (name, url, source_type, enabled, discovered_by, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url) DO UPDATE SET
                    name = excluded.name,
                    source_type = excluded.source_type,
                    enabled = excluded.enabled,
                    notes = CASE
                        WHEN excluded.notes != '' THEN excluded.notes
                        ELSE sources.notes
                    END
                """,
                (
                    clean_ai_text(name.strip()) or clean_url,
                    clean_url,
                    source_type,
                    1 if enabled else 0,
                    discovered_by,
                    clean_ai_text(notes.strip()),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM sources WHERE url = ?", (clean_url,)).fetchone()
        return self._row_to_source(row)

    def update_source(self, source_id: int, fields: dict[str, Any]) -> dict[str, Any] | None:
        """Update allowed fields on a source record."""
        allowed = {"name", "url", "source_type", "enabled", "last_checked_at", "notes"}
        updates: list[str] = []
        params: list[Any] = []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "enabled":
                value = 1 if value else 0
            elif key in {"name", "notes"} and value is not None:
                value = clean_ai_text(str(value))
            updates.append(f"{key} = ?")
            params.append(value)

        if not updates:
            return self.get_source(source_id)

        params.append(source_id)
        with self._connect() as conn:
            conn.execute(f"UPDATE sources SET {', '.join(updates)} WHERE id = ?", params)
            row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        return self._row_to_source(row) if row else None

    def get_source(self, source_id: int) -> dict[str, Any] | None:
        """Fetch a single source by ID."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        return self._row_to_source(row) if row else None

    def delete_source(self, source_id: int) -> bool:
        """Delete a source by ID and return True if a row was removed."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        return cur.rowcount > 0

    def mark_source_checked(self, source_id: int) -> dict[str, Any] | None:
        """Update `last_checked_at` timestamp when a source is scanned."""
        return self.update_source(source_id, {"last_checked_at": _utc_now()})

    def import_sources_from_json(self, json_path: Path) -> int:
        """Import source records from a JSON file, returning count of processed entries."""
        items = json.loads(Path(json_path).read_text(encoding="utf-8"))
        count = 0
        for item in items:
            self.add_source(
                name=item.get("name", item["url"]),
                url=item["url"],
                source_type=item.get("source_type", "career_page"),
                enabled=bool(item.get("enabled", True)),
                discovered_by="example_import",
                notes=item.get("notes", ""),
            )
            count += 1
        return count

    # ------------------------------------------------------------------
    # Jobs CRUD & CSV sync
    # ------------------------------------------------------------------
    def _row_to_job(self, row: sqlite3.Row) -> dict[str, Any]:
        """Convert a SQLite job row to a dict with parsed JSON fields."""
        data = dict(row)
        data["dealbreakers"] = json.loads(data.pop("dealbreakers_json") or "[]")
        data["angles"] = json.loads(data.pop("angles_json") or "[]")
        data["needs_cover_letter"] = bool(data.get("needs_cover_letter", 1))
        data["selected_cv_filename"] = data.get("selected_cv_filename") or ""
        data["fit_reason"] = data.get("fit_reason") or ""
        data["posted_at"] = data.get("posted_at") or ""
        data["is_direct_link"] = bool(data.get("is_direct_link", 1))
        data["source_url"] = data.get("source_url") or ""
        data["source_board"] = data.get("source_board") or ""
        data["published_at_iso"] = data.get("published_at_iso") or ""
        return data

    def list_jobs(self, status: str | None = None) -> list[dict[str, Any]]:
        """Return jobs ordered by priority/fit score and recency."""
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE status = ? ORDER BY COALESCE(fit_score, -1) DESC, updated_at DESC, id DESC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY COALESCE(fit_score, -1) DESC, updated_at DESC, id DESC"
                ).fetchall()
        return [self._row_to_job(r) for r in rows]

    def get_job(self, job_id: int) -> dict[str, Any] | None:
        """Fetch a single job by ID."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def get_seen_signatures(self) -> tuple[set[str], set[str]]:
        """Return canonicalized seen URLs and normalized `company|title` keys from SQLite."""
        seen_urls: set[str] = set()
        seen_signatures: set[str] = set()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT url, source_url, company, title FROM jobs"
            ).fetchall()
        for row in rows:
            for raw in (row["url"], row["source_url"]):
                canon = canonicalize_url(str(raw or ""))
                if canon:
                    seen_urls.add(canon)
            comp = re.sub(r"[^a-z0-9]+", "", str(row["company"] or "").lower())
            ttl = re.sub(r"[^a-z0-9]+", "", str(row["title"] or "").lower())
            if comp and ttl:
                seen_signatures.add(f"{comp}|{ttl}")
        return seen_urls, seen_signatures

    def upsert_job(
        self,
        url: str,
        title: str,
        company: str = "",
        location: str = "",
        language: str = "",
        description: str = "",
        posted_at: str = "",
        source_id: int | None = None,
        is_direct_link: bool = True,
        source_url: str = "",
        source_board: str = "",
        published_at_iso: str = "",
    ) -> tuple[dict[str, Any], bool]:
        """Insert a job if URL is unseen; return (job_dict, created_flag)."""
        clean_url = clean_ai_url(url)
        if not clean_url:
            raise ValueError("Job URL cannot be empty")
        clean_source_url = clean_ai_url(source_url) if source_url else ""
        now = _utc_now()
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM jobs WHERE url = ?", (clean_url,)).fetchone()
            if existing:
                return self._row_to_job(existing), False

            cur = conn.execute(
                """
                INSERT INTO jobs (
                    url, title, company, location, language, description, posted_at,
                    is_direct_link, source_url, source_board, published_at_iso,
                    status, source_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?)
                """,
                (
                    clean_url,
                    clean_ai_text(title.strip()),
                    clean_ai_text(company.strip()),
                    clean_ai_text(location.strip()),
                    language.strip(),
                    clean_ai_text(description.strip()),
                    clean_ai_text(posted_at.strip()),
                    1 if is_direct_link else 0,
                    clean_source_url,
                    clean_ai_text(source_board.strip()),
                    clean_ai_text(published_at_iso.strip()),
                    source_id,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (cur.lastrowid,)).fetchone()
        self.export_applications_csv()
        return self._row_to_job(row), True

    def _build_job_update_clauses(self, fields: dict[str, Any]) -> tuple[list[str], list[Any]]:
        """Validate and sanitize update clauses shared by single and bulk job updates."""
        updates: list[str] = []
        params: list[Any] = []

        if "status" in fields and fields["status"] is not None:
            status = str(fields["status"]).strip()
            if status not in JOB_STATUSES:
                raise ValueError(f"Unsupported job status: {status}")
            updates.append("status = ?")
            params.append(status)

        if "url" in fields and fields["url"] is not None:
            clean_url = clean_ai_url(str(fields["url"]).strip())
            if not clean_url:
                raise ValueError("Job URL cannot be empty")
            updates.append("url = ?")
            params.append(clean_url)

        if "source_url" in fields and fields["source_url"] is not None:
            updates.append("source_url = ?")
            params.append(clean_ai_url(str(fields["source_url"]).strip()))

        for plain_field in (
            "title",
            "company",
            "location",
            "language",
            "description",
            "notes",
            "selected_cv_filename",
            "fit_reason",
            "posted_at",
            "source_board",
            "published_at_iso",
        ):
            if plain_field in fields and fields[plain_field] is not None:
                updates.append(f"{plain_field} = ?")
                params.append(clean_ai_text(str(fields[plain_field])))

        if "is_direct_link" in fields and fields["is_direct_link"] is not None:
            updates.append("is_direct_link = ?")
            params.append(1 if fields["is_direct_link"] else 0)

        if "needs_cover_letter" in fields and fields["needs_cover_letter"] is not None:
            updates.append("needs_cover_letter = ?")
            params.append(1 if fields["needs_cover_letter"] else 0)

        for ai_text_field in ("cover_letter_text", "short_message"):
            if ai_text_field in fields and fields[ai_text_field] is not None:
                updates.append(f"{ai_text_field} = ?")
                params.append(clean_ai_text(str(fields[ai_text_field])))

        if "fit_score" in fields:
            updates.append("fit_score = ?")
            params.append(fields["fit_score"])

        if "dealbreakers" in fields and fields["dealbreakers"] is not None:
            cleaned_list = [clean_ai_text(str(x)) for x in fields["dealbreakers"]]
            updates.append("dealbreakers_json = ?")
            params.append(json.dumps(cleaned_list, ensure_ascii=False))

        if "angles" in fields and fields["angles"] is not None:
            cleaned_list = [clean_ai_text(str(x)) for x in fields["angles"]]
            updates.append("angles_json = ?")
            params.append(json.dumps(cleaned_list, ensure_ascii=False))

        return updates, params

    def update_job(self, job_id: int, fields: dict[str, Any]) -> dict[str, Any] | None:
        """Update job attributes, automatically cleaning AI text fields."""
        updates, params = self._build_job_update_clauses(fields)
        if not updates:
            return self.get_job(job_id)

        updates.append("updated_at = ?")
        params.append(_utc_now())
        params.append(job_id)

        with self._connect() as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(updates)} WHERE id = ?", params)
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row:
            self.export_applications_csv()
            return self._row_to_job(row)
        return None

    def bulk_update_jobs(self, job_ids: list[int], fields: dict[str, Any]) -> list[dict[str, Any]]:
        """Update selected job IDs uniformly and refresh CSV export once."""
        unique_ids = list(dict.fromkeys(int(jid) for jid in job_ids if int(jid) > 0))
        if not unique_ids:
            return []

        updates, params = self._build_job_update_clauses(fields)
        placeholders = ", ".join("?" for _ in unique_ids)
        with self._connect() as conn:
            if updates:
                sql_updates = [*updates, "updated_at = ?"]
                sql_params = [*params, _utc_now(), *unique_ids]
                conn.execute(
                    f"UPDATE jobs SET {', '.join(sql_updates)} WHERE id IN ({placeholders})",
                    sql_params,
                )
            rows = conn.execute(
                f"SELECT * FROM jobs WHERE id IN ({placeholders}) ORDER BY COALESCE(fit_score, -1) DESC, updated_at DESC, id DESC",
                unique_ids,
            ).fetchall()
        if rows and updates:
            self.export_applications_csv()
        return [self._row_to_job(r) for r in rows]

    def delete_job(self, job_id: int) -> bool:
        """Delete a job by ID and refresh CSV export."""
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        deleted = cur.rowcount > 0
        if deleted:
            self.export_applications_csv()
        return deleted

    def bulk_delete_jobs(self, job_ids: list[int]) -> int:
        """Delete multiple jobs by ID and refresh CSV export once."""
        unique_ids = list(dict.fromkeys(int(jid) for jid in job_ids if int(jid) > 0))
        if not unique_ids:
            return 0
        placeholders = ", ".join("?" for _ in unique_ids)
        with self._connect() as conn:
            cur = conn.execute(f"DELETE FROM jobs WHERE id IN ({placeholders})", unique_ids)
        deleted = int(cur.rowcount or 0)
        if deleted > 0:
            self.export_applications_csv()
        return deleted

    def get_status_counts(self) -> dict[str, int]:
        """Return counts of jobs grouped by status."""
        counts = {status: 0 for status in sorted(JOB_STATUSES)}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status"
            ).fetchall()
        for row in rows:
            counts[row["status"]] = row["cnt"]
        counts["total"] = sum(counts.values())
        return counts

    def export_applications_csv(self, target_path: Path | None = None) -> Path | None:
        """Export jobs table to applications.csv for spreadsheet viewing."""
        out_path = Path(target_path) if target_path else self.csv_path
        if not out_path:
            return None
        out_path.parent.mkdir(parents=True, exist_ok=True)
        jobs = self.list_jobs()
        fieldnames = [
            "id",
            "status",
            "fit_score",
            "fit_reason",
            "posted_at",
            "published_at_iso",
            "is_direct_link",
            "source_board",
            "title",
            "company",
            "location",
            "language",
            "selected_cv_filename",
            "needs_cover_letter",
            "url",
            "source_url",
            "updated_at",
        ]
        with out_path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for job in jobs:
                writer.writerow({key: job.get(key, "") for key in fieldnames})
        return out_path

    # ------------------------------------------------------------------
    # Settings & Runs
    # ------------------------------------------------------------------
    def get_settings(self) -> dict[str, Any]:
        """Load all persisted UI settings merged with defaults."""
        merged = dict(self._defaults)
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
        for row in rows:
            merged[row["key"]] = json.loads(row["value_json"])
        return merged

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        """Persist updated settings keys."""
        with self._connect() as conn:
            for key, value in updates.items():
                if key not in DEFAULT_SETTINGS:
                    continue
                conn.execute(
                    """
                    INSERT INTO settings (key, value_json) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
                    """,
                    (key, json.dumps(value, ensure_ascii=False)),
                )
        return self.get_settings()

    def create_run(self, run_type: str, status: str = "running", summary: str = "") -> int:
        """Record the start of a pipeline run and return its ID."""
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO runs (run_type, status, summary, started_at) VALUES (?, ?, ?, ?)",
                (run_type, status, summary, _utc_now()),
            )
            return int(cur.lastrowid)

    def finish_run(self, run_id: int, status: str, summary: str = "") -> None:
        """Mark a pipeline run as completed or failed."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE runs SET status = ?, summary = ?, finished_at = ? WHERE id = ?",
                (status, summary, _utc_now(), run_id),
            )

    def list_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        """Return recent pipeline runs."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
