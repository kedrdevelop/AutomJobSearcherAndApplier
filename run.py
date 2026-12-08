"""Single entry point to start the AutomJobSearcher local FastAPI server."""

from __future__ import annotations

import threading
import webbrowser

import uvicorn

from app.config import get_settings


def _open_browser_later(url: str, delay_seconds: float = 1.2) -> None:
    """Open the local web UI in the default browser after server startup."""

    def _open() -> None:
        webbrowser.open(url)

    timer = threading.Timer(delay_seconds, _open)
    timer.daemon = True
    timer.start()


def main() -> None:
    """Start Uvicorn with configured host and port."""
    settings = get_settings()
    url = f"http://{settings.app_host}:{settings.app_port}"
    if settings.auto_open_browser:
        _open_browser_later(url)

    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        log_level=settings.log_level.lower(),
        reload=False,
    )


if __name__ == "__main__":
    main()
