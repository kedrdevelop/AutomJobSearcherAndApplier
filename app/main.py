"""FastAPI application entrypoint mounting API routers and MD3 web cabinet."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes_jobs import router as jobs_router
from app.api.routes_pipeline import router as pipeline_router
from app.api.routes_profile import router as profile_router
from app.api.routes_settings import router as settings_router
from app.api.routes_sources import router as sources_router
from app.config import get_settings
from app.services.database import Database
from app.services.profile_store import ProfileStore
from app.services.task_runner import TaskRunner


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize SQLite database, profile storage, and task runner on startup."""
    settings = get_settings()
    settings.ensure_data_dirs()

    app.state.settings = settings
    app.state.db = Database(
        settings.db_path,
        settings.csv_path,
        default_settings={
            "scout_model": settings.scout_model,
            "evaluator_model": settings.evaluator_model,
            "writer_model": settings.writer_model,
            "applier_model": settings.applier_model,
        },
    )
    app.state.profile_store = ProfileStore(
        profile_path=settings.profile_path,
        cv_dir=settings.cv_dir,
        example_profile_path=settings.examples_dir / "profile.example.yaml",
    )
    app.state.task_runner = TaskRunner()
    try:
        yield
    finally:
        app.state.task_runner.signal_shutdown()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title="AutomJobSearcher",
        version="0.1.0",
        lifespan=lifespan,
    )

    @application.middleware("http")
    async def disable_static_cache(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    application.include_router(profile_router)
    application.include_router(jobs_router)
    application.include_router(sources_router)
    application.include_router(settings_router)
    application.include_router(pipeline_router)

    application.mount(
        "/static",
        StaticFiles(directory=str(settings.web_dir)),
        name="static",
    )

    @application.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(settings.web_dir / "index.html")

    return application


app = create_app()
