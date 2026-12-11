"""Build standalone Windows desktop bundle (`dist/AutomJobSearcher/AutomJobSearcher.exe`) via PyInstaller."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.create_shortcut import write_ico  # noqa: E402

ICON_PATH = ROOT_DIR / "app" / "web" / "icon.ico"


def build_exe(onefile: bool = False) -> Path:
    """Compile AutomJobSearcher with PyInstaller and return the resulting executable path."""
    if not ICON_PATH.is_file():
        write_ico(ICON_PATH)

    sep = ";" if sys.platform == "win32" else ":"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--noconsole",
        "--onefile" if onefile else "--onedir",
        "--name",
        "AutomJobSearcher",
        "--icon",
        str(ICON_PATH),
        "--add-data",
        f"{ROOT_DIR / 'app' / 'web'}{sep}app/web",
        "--add-data",
        f"{ROOT_DIR / 'examples'}{sep}examples",
        "--collect-all",
        "curl_cffi",
        "--collect-all",
        "tzdata",
        "--collect-all",
        "truststore",
        "--collect-submodules",
        "app",
        "--collect-submodules",
        "uvicorn",
        "--collect-submodules",
        "pystray",
        "--hidden-import",
        "PIL.Image",
        str(ROOT_DIR / "run.py"),
    ]
    print("-> Building standalone executable:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=ROOT_DIR)
    if res.returncode != 0:
        raise SystemExit(res.returncode)

    exe_path = (
        ROOT_DIR / "dist" / "AutomJobSearcher.exe"
        if onefile
        else ROOT_DIR / "dist" / "AutomJobSearcher" / "AutomJobSearcher.exe"
    )
    print(f"Standalone build ready: {exe_path}")
    return exe_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone AutomJobSearcher.exe")
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="Package into a single AutomJobSearcher.exe (slower startup than default --onedir).",
    )
    args = parser.parse_args()
    build_exe(onefile=args.onefile)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
