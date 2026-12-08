"""Automated cross-platform setup and configuration checker for AutomJobSearcher.

Uses only the Python standard library so it can run before `.venv` exists.

Usage:
    python scripts/setup.py                # Full install + initialization + checks
    python scripts/setup.py --check-only   # Verify existing .venv, packages, browser, and config
    python scripts/setup.py --skip-browser # Install Python deps without installing Chromium
    python scripts/setup.py --skip-tests   # Skip pytest during checks
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
VENV_DIR = ROOT_DIR / ".venv"
ENV_FILE = ROOT_DIR / ".env"
ENV_EXAMPLE = ROOT_DIR / ".env.example"
MIN_PYTHON = (3, 11)

CORE_IMPORTS = [
    "fastapi",
    "uvicorn",
    "pydantic",
    "yaml",
    "httpx",
    "bs4",
    "jinja2",
    "google.adk",
    "browser_use",
    "playwright",
    "app.main",
]


def _venv_python() -> Path:
    """Return the expected Python executable path inside `.venv`."""
    if sys.platform == "win32":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def _run_cmd(cmd: list[str], cwd: Path = ROOT_DIR) -> subprocess.CompletedProcess[str]:
    """Run a subprocess command and stream or capture output cleanly."""
    print(f"-> Running: {' '.join(cmd)}")
    return subprocess.run(cmd, cwd=cwd, text=True)


def _capture_cmd(cmd: list[str], cwd: Path = ROOT_DIR) -> subprocess.CompletedProcess[str]:
    """Run a subprocess command capturing stdout/stderr."""
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)


def _read_env_key(env_path: Path, key: str) -> str:
    """Parse a single key from a `.env` file without printing secrets."""
    if not env_path.is_file():
        return ""
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == key:
            return v.strip().strip('"').strip("'")
    return ""


def _bootstrap_venv_and_deps(skip_browser: bool) -> list[tuple[str, str]]:
    """Create `.venv`, install dependencies, install Chromium, and bootstrap local data."""
    issues: list[tuple[str, str]] = []

    if sys.version_info < MIN_PYTHON:
        issues.append(
            (
                "FAIL",
                f"Python >= {MIN_PYTHON[0]}.{MIN_PYTHON[1]} required, found {sys.version.split()[0]}",
            )
        )
        return issues

    venv_py = _venv_python()
    if not venv_py.is_file():
        print(f"Creating virtual environment in {VENV_DIR} ...")
        res = _run_cmd([sys.executable, "-m", "venv", str(VENV_DIR)])
        if res.returncode != 0 or not venv_py.is_file():
            issues.append(("FAIL", "Failed to create .venv"))
            return issues
    else:
        print(f"Virtual environment already exists at {VENV_DIR}")

    res_pip = _run_cmd([str(venv_py), "-m", "pip", "install", "--upgrade", "pip"])
    if res_pip.returncode != 0:
        issues.append(("WARN", "pip upgrade returned non-zero exit code; continuing with install"))

    res_install = _run_cmd([str(venv_py), "-m", "pip", "install", "-e", ".[dev]"])
    if res_install.returncode != 0:
        issues.append(("FAIL", "pip install -e '.[dev]' failed"))
        return issues

    if not skip_browser:
        res_pw = _run_cmd([str(venv_py), "-m", "playwright", "install", "chromium"])
        if res_pw.returncode != 0:
            issues.append(("FAIL", "playwright install chromium failed"))

    if not ENV_FILE.is_file() and ENV_EXAMPLE.is_file():
        shutil.copyfile(ENV_EXAMPLE, ENV_FILE)
        print("Created .env from .env.example (remember to set GOOGLE_API_KEY).")

    bootstrap_code = (
        "from app.config import get_settings; "
        "from app.services.database import Database; "
        "from app.services.profile_store import ProfileStore; "
        "s = get_settings(); "
        "Database(s.db_path, s.csv_path); "
        "ProfileStore(s.profile_path, s.cv_dir, s.examples_dir / 'profile.example.yaml')"
    )
    res_boot = _capture_cmd([str(venv_py), "-c", bootstrap_code])
    if res_boot.returncode != 0:
        issues.append(("FAIL", f"Data directory/DB bootstrap failed: {res_boot.stderr.strip()}"))

    return issues


def _run_checks(skip_browser: bool, skip_tests: bool) -> list[tuple[str, str]]:
    """Run non-destructive verification checks and return status entries."""
    results: list[tuple[str, str]] = []
    venv_py = _venv_python()

    # 1. Venv & Python version
    if not venv_py.is_file():
        results.append(("FAIL", f"Virtual environment missing at {venv_py}. Run without --check-only."))
        return results

    ver_res = _capture_cmd(
        [
            str(venv_py),
            "-c",
            "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')",
        ]
    )
    if ver_res.returncode != 0:
        results.append(("FAIL", "Could not execute .venv Python interpreter."))
        return results

    ver_str = ver_res.stdout.strip()
    major, minor, *_ = (int(part) for part in ver_str.split("."))
    if (major, minor) < MIN_PYTHON:
        results.append(("FAIL", f".venv Python {ver_str} is below 3.11"))
    else:
        results.append(("OK", f".venv Python {ver_str} ({venv_py})"))

    # 2. Core imports
    import_script = (
        "import importlib, sys; "
        f"mods = {CORE_IMPORTS!r}; "
        "failed = [];\n"
        "for m in mods:\n"
        "    try: importlib.import_module(m)\n"
        "    except Exception as e: failed.append(f'{m}: {e}')\n"
        "if failed:\n"
        "    print('\\n'.join(failed)); sys.exit(1)"
    )
    imp_res = _capture_cmd([str(venv_py), "-c", import_script])
    if imp_res.returncode != 0:
        results.append(("FAIL", f"Package import check failed: {imp_res.stdout.strip() or imp_res.stderr.strip()}"))
    else:
        results.append(("OK", f"All {len(CORE_IMPORTS)} core modules import cleanly (including google.adk, browser_use, app.main)"))

    # 3. Playwright Chromium executable
    if skip_browser:
        results.append(("WARN", "Playwright Chromium check skipped (--skip-browser)"))
    else:
        pw_script = (
            "from pathlib import Path; "
            "from playwright.sync_api import sync_playwright; "
            "p = sync_playwright().start(); "
            "exe = Path(p.chromium.executable_path); "
            "p.stop(); "
            "print(exe); "
            "raise SystemExit(0 if exe.is_file() else 1)"
        )
        pw_res = _capture_cmd([str(venv_py), "-c", pw_script])
        if pw_res.returncode != 0:
            results.append(("FAIL", "Playwright Chromium binary not found. Run: .venv\\Scripts\\python -m playwright install chromium"))
        else:
            results.append(("OK", f"Playwright Chromium ready ({pw_res.stdout.strip()})"))

    # 4. .env & GOOGLE_API_KEY
    if not ENV_FILE.is_file():
        results.append(("WARN", ".env file missing (copy .env.example to .env and set GOOGLE_API_KEY)"))
    else:
        api_key = _read_env_key(ENV_FILE, "GOOGLE_API_KEY")
        placeholders = {"", "your_gemini_api_key_here", "changeme"}
        if api_key in placeholders:
            results.append(("WARN", ".env exists, but GOOGLE_API_KEY is empty/placeholder (required for AI agents)"))
        else:
            results.append(("OK", ".env exists and GOOGLE_API_KEY is configured"))

    # 5. Local data files (profile.yaml, jobs.db, CV PDF)
    profile_path = ROOT_DIR / "data" / "profile.yaml"
    db_path = ROOT_DIR / "data" / "jobs.db"
    cv_dir = ROOT_DIR / "data" / "cv"

    if profile_path.is_file() and db_path.is_file():
        results.append(("OK", "Local data initialized (data/profile.yaml and data/jobs.db)"))
    else:
        results.append(("WARN", "data/profile.yaml or data/jobs.db not yet initialized (created automatically on first run)"))

    cv_files = list(cv_dir.glob("*.pdf")) if cv_dir.is_dir() else []
    if cv_files:
        results.append(("OK", f"CV PDF uploaded ({len(cv_files)} file(s) in data/cv/)"))
    else:
        results.append(("WARN", "No CV PDF in data/cv/ yet (upload one in Profile & CV before running Applier)"))

    # 6. Unit tests
    if skip_tests:
        results.append(("WARN", "Unit tests skipped (--skip-tests)"))
    else:
        test_res = _capture_cmd([str(venv_py), "-m", "pytest", "-q"])
        if test_res.returncode != 0:
            detail = (test_res.stdout + "\n" + test_res.stderr).strip()
            results.append(("FAIL", f"pytest failed:\n{detail}"))
        else:
            summary_line = test_res.stdout.strip().splitlines()[-1] if test_res.stdout.strip() else "passed"
            results.append(("OK", f"pytest passed ({summary_line})"))

    return results


def main() -> int:
    """CLI entrypoint for automated installation and configuration verification."""
    parser = argparse.ArgumentParser(description="AutomJobSearcher setup and environment verifier.")
    parser.add_argument("--check-only", action="store_true", help="Only run verification checks without installing.")
    parser.add_argument("--skip-browser", action="store_true", help="Skip Playwright Chromium install and check.")
    parser.add_argument("--skip-tests", action="store_true", help="Skip running pytest.")
    args = parser.parse_args()

    all_results: list[tuple[str, str]] = []
    if not args.check_only:
        all_results.extend(_bootstrap_venv_and_deps(skip_browser=args.skip_browser))

    if not any(level == "FAIL" for level, _ in all_results):
        all_results.extend(_run_checks(skip_browser=args.skip_browser, skip_tests=args.skip_tests))

    print("\n=== AutomJobSearcher Configuration Checklist ===")
    has_fail = False
    for level, message in all_results:
        if level == "FAIL":
            has_fail = True
        print(f"[{level}] {message}")

    if has_fail:
        print("\nSetup/Check finished with errors. Fix [FAIL] items above.")
        return 1

    print("\nEnvironment is ready. Start the web cabinet with:")
    if sys.platform == "win32":
        print(r"  .venv\Scripts\python.exe run.py")
    else:
        print("  .venv/bin/python run.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
