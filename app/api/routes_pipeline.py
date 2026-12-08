"""Pipeline execution and SSE live progress endpoints."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.agent.pipeline import run_apply_pipeline, run_discovery_pipeline

router = APIRouter(prefix="/api/pipeline", tags=["pipeline"])


class ApplyRequest(BaseModel):
    """Optional list of specific job IDs to process with browser-use."""

    job_ids: list[int] | None = None


@router.get("/status")
async def pipeline_status(request: Request) -> dict[str, Any]:
    """Return current task runner status, recent runs, and job status counts."""
    db = request.app.state.db
    runner = request.app.state.task_runner
    return {
        "runner": runner.get_status(),
        "runs": db.list_runs(limit=10),
        "counts": db.get_status_counts(),
    }


@router.post("/discover")
async def start_discovery(request: Request) -> dict[str, Any]:
    """Trigger background job discovery, evaluation, and drafting."""
    runner = request.app.state.task_runner
    settings = request.app.state.settings
    db = request.app.state.db
    profile_store = request.app.state.profile_store

    started = await runner.start(
        "discover",
        lambda: run_discovery_pipeline(settings, db, profile_store, runner),
    )
    if not started:
        raise HTTPException(status_code=409, detail="Another pipeline task is already running.")
    return {"started": True, "task_name": "discover"}


@router.post("/apply")
async def start_apply(request: Request, payload: ApplyRequest | None = None) -> dict[str, Any]:
    """Trigger local browser-use application filling for approved/selected jobs."""
    runner = request.app.state.task_runner
    settings = request.app.state.settings
    db = request.app.state.db
    profile_store = request.app.state.profile_store
    job_ids = payload.job_ids if payload else None

    started = await runner.start(
        "apply",
        lambda: run_apply_pipeline(settings, db, profile_store, runner, job_ids=job_ids),
    )
    if not started:
        raise HTTPException(status_code=409, detail="Another pipeline task is already running.")
    return {"started": True, "task_name": "apply"}


@router.get("/events")
async def stream_events(request: Request) -> StreamingResponse:
    """Server-Sent Events stream delivering real-time pipeline status updates."""
    runner = request.app.state.task_runner
    queue = await runner.subscribe()

    async def _event_stream():
        try:
            initial = json.dumps(
                {"type": "snapshot", "message": runner.get_status()["message"], "payload": runner.get_status()}
            )
            yield f"data: {initial}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield msg
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            runner.unsubscribe(queue)

    return StreamingResponse(_event_stream(), media_type="text/event-stream")
