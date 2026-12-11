"""Single entry point to start AutomJobSearcher (dev server or standalone desktop tray app)."""

from __future__ import annotations

import logging
import os
import socket
import sys
import threading
import time
import webbrowser

import uvicorn

from app.config import get_settings, is_frozen


class _StatusPollFilter(logging.Filter):
    """Hide noisy 200 OK polling lines for `/api/pipeline/status` from uvicorn access logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not ('"GET /api/pipeline/status' in msg and " 200" in msg)


def _is_port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    """Return True if a local server is already listening on host:port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _wait_and_open_browser(host: str, port: int, url: str, timeout_seconds: float = 10.0) -> None:
    """Wait until the local server accepts connections, then open the default browser."""

    def _worker() -> None:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            if _is_port_open(host, port, timeout=0.3):
                webbrowser.open(url)
                return
            time.sleep(0.25)

    t = threading.Thread(target=_worker, daemon=True)
    t.start()


def _configure_standalone_logging(log_file: str, level_name: str) -> None:
    """Configure file logging safely when running windowless (--noconsole) where stdout may be None."""
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        filename=log_file,
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        encoding="utf-8",
        force=True,
    )


def _run_standalone_with_tray(settings, url: str) -> None:
    """Run FastAPI in a background thread and host a Windows System Tray icon on the main thread."""
    _configure_standalone_logging(str(settings.log_dir / "app.log"), settings.log_level)

    from app.main import app as fastapi_app

    config = uvicorn.Config(
        fastapi_app,
        host=settings.app_host,
        port=settings.app_port,
        log_config=None,
        timeout_graceful_shutdown=2,
    )
    server = uvicorn.Server(config)

    if settings.auto_open_browser:
        _wait_and_open_browser(settings.app_host, settings.app_port, url)

    try:
        from PIL import Image
        import pystray
    except ImportError:
        server.run()
        return

    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    icon_file = settings.web_dir / "icon.ico"
    if icon_file.is_file():
        image = Image.open(icon_file)
    else:
        image = Image.new("RGBA", (64, 64), (56, 86, 190, 255))

    def _on_open(_icon, _item) -> None:
        webbrowser.open(url)

    def _on_open_data(_icon, _item) -> None:
        if sys.platform == "win32":
            os.startfile(str(settings.base_dir))  # type: ignore[attr-defined]

    def _on_quit(tray_icon, _item) -> None:
        server.should_exit = True
        tray_icon.stop()

    tray = pystray.Icon(
        "AutomJobSearcher",
        image,
        "AutomJobSearcher",
        menu=pystray.Menu(
            pystray.MenuItem("Открыть кабинет", _on_open, default=True),
            pystray.MenuItem("Открыть папку данных", _on_open_data),
            pystray.MenuItem("Выход", _on_quit),
        ),
    )
    tray.run()
    server.should_exit = True
    server_thread.join(timeout=3.0)


def main() -> None:
    """Start AutomJobSearcher in standalone tray mode (frozen/--tray) or dev reload mode."""
    settings = get_settings()
    url = f"http://{settings.app_host}:{settings.app_port}"

    if _is_port_open(settings.app_host, settings.app_port):
        if settings.auto_open_browser:
            webbrowser.open(url)
        return

    use_tray = is_frozen() or "--tray" in sys.argv
    if use_tray:
        _run_standalone_with_tray(settings, url)
        return

    logging.getLogger("uvicorn.access").addFilter(_StatusPollFilter())

    if settings.auto_open_browser and os.environ.get("AUTOMJOB_BROWSER_OPENED") != "1":
        os.environ["AUTOMJOB_BROWSER_OPENED"] = "1"
        _wait_and_open_browser(settings.app_host, settings.app_port, url)

    uvicorn_kwargs: dict[str, object] = {
        "host": settings.app_host,
        "port": settings.app_port,
        "log_level": settings.log_level.lower(),
        "reload": settings.app_reload,
        "timeout_graceful_shutdown": 2,
    }
    if settings.app_reload:
        uvicorn_kwargs["reload_dirs"] = [str(settings.bundle_dir / "app")]

    uvicorn.run("app.main:app", **uvicorn_kwargs)


if __name__ == "__main__":
    main()
