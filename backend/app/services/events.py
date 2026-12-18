import asyncio
import contextlib
import json
import logging
from typing import Any

import psycopg
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import to_psycopg_dsn

logger = logging.getLogger(__name__)

AGENT_EVENTS_CHANNEL = "agent_events"


async def emit_event(
    session: AsyncSession,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    """Emit a JSON payload on Postgres NOTIFY channel inside the active transaction."""
    envelope = json.dumps({"event": event_type, "data": payload})
    if len(envelope.encode("utf-8")) > 7500:
        trimmed = dict(payload)
        if isinstance(trimmed.get("body"), str):
            trimmed["body"] = trimmed["body"][:500] + "..."
        envelope = json.dumps({"event": event_type, "data": trimmed})

    await session.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": AGENT_EVENTS_CHANNEL, "payload": envelope},
    )


class EventBroadcaster:
    """Bridges Postgres LISTEN/NOTIFY events to all connected FastAPI SSE clients."""

    def __init__(self, database_url: str) -> None:
        self._dsn = to_psycopg_dsn(database_url)
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    async def start(self) -> None:
        self._stop_event.clear()
        self._task = asyncio.create_task(self._listen_loop(), name="pg-listen-broadcaster")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self._subscribers.clear()

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(queue)

    def publish_local(self, message: dict[str, Any]) -> None:
        for queue in list(self._subscribers):
            if queue.full():
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(message)

    async def _listen_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                conn = await psycopg.AsyncConnection.connect(self._dsn, autocommit=True)
                try:
                    await conn.execute(f"LISTEN {AGENT_EVENTS_CHANNEL}")
                    logger.info("Listening on Postgres channel '%s'", AGENT_EVENTS_CHANNEL)
                    async for notify in conn.notifies():
                        if self._stop_event.is_set():
                            break
                        try:
                            parsed = json.loads(notify.payload)
                            if isinstance(parsed, dict) and "event" in parsed:
                                self.publish_local(parsed)
                        except json.JSONDecodeError:
                            logger.warning("Ignoring non-JSON pg_notify payload")
                finally:
                    await conn.close()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Postgres LISTEN connection error (retrying in 2s): %s", exc)
                await asyncio.sleep(2)
