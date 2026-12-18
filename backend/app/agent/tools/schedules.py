import json
import uuid
from datetime import UTC, datetime
from typing import Any

from langchain_core.tools import BaseTool, tool
from sqlalchemy import select

from app.config import get_settings
from app.db.models import ScheduledJob
from app.db.session import AsyncSessionLocal
from app.services.scheduler import compute_next_run


def _schedule_dict(job: ScheduledJob) -> dict[str, Any]:
    return {
        "id": str(job.id),
        "name": job.name,
        "prompt": job.prompt,
        "cron_expr": job.cron_expr,
        "timezone": job.timezone,
        "enabled": job.enabled,
        "next_run_at": job.next_run_at.isoformat() if job.next_run_at else None,
        "last_run_at": job.last_run_at.isoformat() if job.last_run_at else None,
    }


@tool
async def create_schedule(
    name: str,
    prompt: str,
    cron_expr: str,
    timezone: str | None = None,
    enabled: bool = True,
) -> str:
    """Create a recurring scheduled agent job using a 5-field cron expression.

    Example cron_expr: '0 8 * * *' (daily at 08:00), '0 9 * * 1-5' (weekdays at 09:00).
    """
    tz_name = (timezone or get_settings().app_timezone or "UTC").strip()
    cleaned_cron = " ".join(cron_expr.strip().split())
    try:
        next_run = compute_next_run(cleaned_cron, tz_name)
    except ValueError as exc:
        return json.dumps({"error": str(exc)})

    async with AsyncSessionLocal() as session:
        job = ScheduledJob(
            name=name.strip() or "Scheduled Task",
            prompt=prompt.strip(),
            cron_expr=cleaned_cron,
            timezone=tz_name,
            enabled=enabled,
            next_run_at=next_run if enabled else None,
        )
        session.add(job)
        await session.commit()
        await session.refresh(job)
        return json.dumps({"created": _schedule_dict(job)})


@tool
async def list_schedules() -> str:
    """List all configured recurring scheduled agent jobs."""
    async with AsyncSessionLocal() as session:
        stmt = select(ScheduledJob).order_by(ScheduledJob.created_at.desc()).limit(50)
        jobs = list((await session.execute(stmt)).scalars().all())
        return json.dumps({"count": len(jobs), "schedules": [_schedule_dict(j) for j in jobs]})


@tool
async def toggle_schedule(schedule_id: str, enabled: bool) -> str:
    """Enable or disable a scheduled agent job by its UUID."""
    try:
        parsed_id = uuid.UUID(schedule_id.strip())
    except ValueError:
        return json.dumps({"error": f"Invalid schedule_id '{schedule_id}'."})

    async with AsyncSessionLocal() as session:
        job = await session.get(ScheduledJob, parsed_id)
        if job is None:
            return json.dumps({"error": f"Schedule {schedule_id} not found."})

        job.enabled = enabled
        job.next_run_at = compute_next_run(job.cron_expr, job.timezone) if enabled else None
        job.updated_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(job)
        return json.dumps({"updated": _schedule_dict(job)})


@tool
async def delete_schedule(schedule_id: str) -> str:
    """Permanently delete a scheduled agent job by its UUID."""
    try:
        parsed_id = uuid.UUID(schedule_id.strip())
    except ValueError:
        return json.dumps({"error": f"Invalid schedule_id '{schedule_id}'."})

    async with AsyncSessionLocal() as session:
        job = await session.get(ScheduledJob, parsed_id)
        if job is None:
            return json.dumps({"error": f"Schedule {schedule_id} not found."})
        await session.delete(job)
        await session.commit()
        return json.dumps({"deleted": schedule_id})


SCHEDULE_TOOLS: list[BaseTool] = [
    create_schedule,
    list_schedules,
    toggle_schedule,
    delete_schedule,
]
