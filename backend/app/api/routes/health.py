import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.models import WorkerHeartbeat
from app.db.session import get_db

router = APIRouter(tags=["system"])


class ServiceStatus(BaseModel):
    ok: bool = Field(
        description="Whether this dependency passed its health check.",
        examples=[True],
    )
    detail: str = Field(
        description="Human-readable status detail or error message for the dependency.",
        examples=["connected (pgvector 0.8.0)"],
    )


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"] = Field(
        description=(
            "Overall system health (`ok` when all dependencies are healthy, otherwise `degraded`)."
        ),
        examples=["ok"],
    )
    agent_name: str = Field(
        description="Configured display name of the agent.",
        examples=["Personal Agent"],
    )
    llm_provider: str = Field(
        description="Active chat LLM provider identifier.",
        examples=["openai"],
    )
    llm_model: str = Field(
        description="Active chat LLM model name.",
        examples=["gpt-4o-mini"],
    )
    embedding_provider: str = Field(
        description="Active text embedding provider identifier.",
        examples=["openai"],
    )
    embedding_model: str = Field(
        description="Active text embedding model name.",
        examples=["text-embedding-3-small"],
    )
    timezone: str = Field(
        description="Configured default IANA timezone for prompts and schedules.",
        examples=["UTC"],
    )
    services: dict[str, ServiceStatus] = Field(
        description=(
            "Per-dependency health check results keyed by service name "
            "(`postgres`, `worker`, `searxng`, `puter`)."
        ),
    )


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Check system health",
    description=(
        "Checks connectivity and readiness of backend dependencies: PostgreSQL (with `pgvector`), "
        "background worker heartbeat freshness (< 30s), SearXNG search engine, and the Puter.js "
        "image generation service. Also returns active LLM, embedding, and timezone configuration."
    ),
    response_description="Overall health status, active configuration, and per-service checks.",
)
async def health_check(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    services: dict[str, ServiceStatus] = {}

    # 1. Postgres + pgvector
    try:
        res = await db.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        )
        pgvector_version = res.scalar_one_or_none()
        if pgvector_version:
            services["postgres"] = ServiceStatus(
                ok=True, detail=f"connected (pgvector {pgvector_version})"
            )
        else:
            services["postgres"] = ServiceStatus(
                ok=False, detail="connected, but pgvector extension is missing"
            )
    except Exception as exc:
        services["postgres"] = ServiceStatus(ok=False, detail=str(exc))

    # 2. Worker heartbeat
    try:
        stmt = (
            select(WorkerHeartbeat)
            .order_by(WorkerHeartbeat.last_seen_at.desc())
            .limit(1)
        )
        hb = (await db.execute(stmt)).scalar_one_or_none()
        if hb is None:
            services["worker"] = ServiceStatus(ok=False, detail="no heartbeat recorded yet")
        else:
            age = datetime.now(UTC) - hb.last_seen_at
            is_fresh = age < timedelta(seconds=30)
            services["worker"] = ServiceStatus(
                ok=is_fresh,
                detail=f"{hb.worker_id} ({hb.status}, {int(age.total_seconds())}s ago)",
            )
    except Exception as exc:
        services["worker"] = ServiceStatus(ok=False, detail=str(exc))

    # 3. SearXNG
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            resp = await client.get(f"{settings.searxng_url.rstrip('/')}/healthz")
            if resp.status_code < 400:
                services["searxng"] = ServiceStatus(ok=True, detail="reachable")
            else:
                services["searxng"] = ServiceStatus(
                    ok=False, detail=f"HTTP {resp.status_code}"
                )
    except Exception as exc:
        services["searxng"] = ServiceStatus(ok=False, detail=str(exc))

    # 4. Puter.js image generation service
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            resp = await client.get(f"{settings.puter_service_url.rstrip('/')}/health")
            if resp.status_code < 400:
                data = resp.json()
                configured = bool(data.get("configured"))
                detail = (
                    f"ready ({data.get('default_model', 'puter')})"
                    if configured
                    else "reachable (PUTER_AUTH_TOKEN not set)"
                )
                services["puter"] = ServiceStatus(ok=True, detail=detail)
            else:
                services["puter"] = ServiceStatus(
                    ok=False, detail=f"HTTP {resp.status_code}"
                )
    except Exception as exc:
        services["puter"] = ServiceStatus(ok=False, detail=str(exc))

    overall_ok = all(svc.ok for svc in services.values())
    return HealthResponse(
        status="ok" if overall_ok else "degraded",
        agent_name=settings.agent_name,
        llm_provider=settings.llm_provider,
        llm_model=settings.llm_model,
        embedding_provider=settings.embedding_provider,
        embedding_model=settings.embedding_model,
        timezone=settings.app_timezone,
        services=services,
    )


@router.get(
    "/events",
    response_class=StreamingResponse,
    summary="Subscribe to live system events (SSE)",
    description=(
        "Opens a long-lived Server-Sent Events (`text/event-stream`) connection for real-time "
        "updates bridged from PostgreSQL `LISTEN/NOTIFY`.\n\n"
        "### Emitted Events\n"
        "- `system`: Sent immediately upon connecting with "
        "`{\"type\": \"connected\", \"timestamp\": \"<ISO-8601>\"}`.\n"
        "- `notification`: Sent whenever a reminder fires or a scheduled job completes/fails; "
        "payload matches `NotificationOut`.\n"
        "- Keep-alive comment (`: keep-alive`) emitted every 15 seconds while idle."
    ),
    responses={
        200: {
            "description": "Server-Sent Events stream.",
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                    "example": (
                        'event: system\n'
                        'data: {"type": "connected", "timestamp": "2026-12-18T15:00:00+00:00"}\n\n'
                        'event: notification\n'
                        'data: {"id": "550e8400-e29b-41d4-a716-446655440000", '
                        '"kind": "reminder", "title": "Reminder: Standup", '
                        '"body": "Join daily sync", "conversation_id": null, '
                        '"read_at": null, "created_at": "2026-12-18T15:05:00+00:00"}\n\n'
                    ),
                }
            },
        }
    },
)
async def sse_events(request: Request) -> StreamingResponse:
    broadcaster = getattr(request.app.state, "event_broadcaster", None)

    async def event_stream():
        payload = json.dumps(
            {"type": "connected", "timestamp": datetime.now(UTC).isoformat()}
        )
        yield f"event: system\ndata: {payload}\n\n"

        if broadcaster is None:
            while not await request.is_disconnected():
                await asyncio.sleep(15)
                yield ": keep-alive\n\n"
            return

        queue = broadcaster.subscribe()
        try:
            while not await request.is_disconnected():
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=15.0)
                    ev = msg.get("event", "message")
                    data = json.dumps(msg.get("data", {}))
                    yield f"event: {ev}\ndata: {data}\n\n"
                except TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            broadcaster.unsubscribe(queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
