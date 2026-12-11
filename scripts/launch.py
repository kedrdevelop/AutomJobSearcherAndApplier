"""Smart 1-click launcher: opens browser immediately if server is running, else starts run.py."""

from __future__ import annotations

import socket
import sys
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import get_settings  # noqa: E402
import run as server_entry  # noqa: E402


def _is_port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    """Return True if the local FastAPI server is already accepting connections."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def main() -> None:
    settings = get_settings()
    url = f"http://{settings.app_host}:{settings.app_port}"
    if _is_port_open(settings.app_host, settings.app_port):
        webbrowser.open(url)
        return
    server_entry.main()


if __name__ == "__main__":
    main()
