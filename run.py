"""Single entry point to start the AutomJobSearcher local FastAPI server."""

from __future__ import annotations

import logging
import os
import threading
import webbrowser

import uvicorn

from app.config import get_settings


class _StatusPollFilter(logging.Filter):
    """Hide noisy 200 OK polling lines for `/api/pipeline/status` from uvicorn access logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not ('"GET /api/pipeline/status' in msg and " 200" in msg)


def _open_browser_later(url: str, delay_seconds: float = 1.2) -> None:
    """Open the local web UI in the default browser after server startup."""

    def _open() -> None:
        webbrowser.open(url)

    timer = threading.Timer(delay_seconds, _open)
    timer.daemon = True
    timer.start()


def main() -> None:
    """Start Uvicorn with configured host, port, and auto-reload on app changes."""
    logging.getLogger("uvicorn.access").addFilter(_StatusPollFilter())

    settings = get_settings()
    url = f"http://{settings.app_host}:{settings.app_port}"

    if settings.auto_open_browser and os.environ.get("AUTOMJOB_BROWSER_OPENED") != "1":
        os.environ["AUTOMJOB_BROWSER_OPENED"] = "1"
        _open_browser_later(url)

    uvicorn_kwargs: dict[str, object] = {
        "host": settings.app_host,
        "port": settings.app_port,
        "log_level": settings.log_level.lower(),
        "reload": settings.app_reload,
        "timeout_graceful_shutdown": 2,
    }
    if settings.app_reload:
        uvicorn_kwargs["reload_dirs"] = [str(settings.base_dir / "app")]

    uvicorn.run("app.main:app", **uvicorn_kwargs)


if __name__ == "__main__":
    main()
