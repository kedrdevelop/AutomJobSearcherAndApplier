"""In-process background task runner and SSE event broadcaster."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from typing import Any, Awaitable, Callable


class TaskRunner:
    """Manage background pipeline runs and push live progress events over SSE."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._current_task: asyncio.Task[Any] | None = None
        self._shutdown_event = asyncio.Event()
        self._seq = 0
        self._events: list[dict[str, Any]] = []
        self._state: dict[str, Any] = {
            "running": False,
            "task_name": None,
            "message": "Idle",
            "started_at": None,
        }
        self._subscribers: set[asyncio.Queue[str | None]] = set()

    def get_events(self, since_seq: int = 0) -> list[dict[str, Any]]:
        """Return buffered pipeline events newer than `since_seq`."""
        return [evt for evt in self._events if evt["seq"] > since_seq]

    def is_shutting_down(self) -> bool:
        """Return True if the server lifespan is shutting down."""
        return self._shutdown_event.is_set()

    def signal_shutdown(self) -> None:
        """Notify all active SSE streams to close cleanly on shutdown."""
        self._shutdown_event.set()
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(None)
            except asyncio.QueueFull:
                pass

    def get_status(self) -> dict[str, Any]:
        """Return current runner status snapshot."""
        return dict(self._state)

    async def publish(self, event_type: str, message: str, payload: dict[str, Any] | None = None) -> None:
        """Broadcast a progress event to buffered history and any active SSE subscribers."""
        self._state["message"] = message
        self._seq += 1
        event = {
            "seq": self._seq,
            "type": event_type,
            "message": message,
            "timestamp": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "payload": payload or {},
        }
        self._events.append(event)
        if len(self._events) > 100:
            self._events = self._events[-100:]
        encoded = f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        stale: list[asyncio.Queue[str]] = []
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(encoded)
            except asyncio.QueueFull:
                stale.append(queue)
        for queue in stale:
            self._subscribers.discard(queue)

    async def subscribe(self) -> asyncio.Queue[str | None]:
        """Register a new SSE subscriber queue."""
        queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=100)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[str | None]) -> None:
        """Remove an SSE subscriber queue."""
        self._subscribers.discard(queue)

    async def start(
        self,
        task_name: str,
        coro_factory: Callable[[], Awaitable[Any]],
    ) -> bool:
        """Start a named background task if no task is currently running."""
        async with self._lock:
            if self._current_task and not self._current_task.done():
                return False

            self._state = {
                "running": True,
                "task_name": task_name,
                "message": f"Starting {task_name}...",
                "started_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            }
            await self.publish("started", f"Started {task_name}", {"task_name": task_name})

            async def _runner() -> None:
                try:
                    await coro_factory()
                    await self.publish("completed", f"Completed {task_name}", {"task_name": task_name})
                except Exception as exc:  # noqa: BLE001
                    await self.publish("error", f"{task_name} failed: {exc}", {"task_name": task_name})
                finally:
                    self._state["running"] = False
                    self._state["task_name"] = None

            self._current_task = asyncio.create_task(_runner())
            return True
