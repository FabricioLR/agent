import logging
import uuid
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter
from sqlalchemy import select

from app.agent.graph import AgentRuntime
from app.config import Settings, get_settings
from app.db.models import (
    Conversation,
    Message,
    Notification,
    Reminder,
    ScheduledJob,
    ScheduledJobRun,
)
from app.db.session import AsyncSessionLocal
from app.services.events import emit_event
from app.services.memory import enqueue_memory_extraction

logger = logging.getLogger(__name__)


def validate_timezone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name.strip())
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Invalid IANA timezone: '{tz_name}'") from exc


def compute_next_run(
    cron_expr: str,
    tz_name: str,
    base_time: datetime | None = None,
) -> datetime:
    """Validate 5-field cron expression and timezone, returning next UTC run datetime."""
    cleaned_cron = " ".join(cron_expr.strip().split())
    if len(cleaned_cron.split()) != 5 or not croniter.is_valid(cleaned_cron):
        raise ValueError(
            f"Invalid 5-field cron expression: '{cron_expr}'. Example: '0 8 * * *'"
        )
    tz = validate_timezone(tz_name)
    now_local = (base_time or datetime.now(UTC)).astimezone(tz)
    itr = croniter(cleaned_cron, now_local)
    next_local: datetime = itr.get_next(datetime)
    if next_local.tzinfo is None:
        next_local = next_local.replace(tzinfo=tz)
    return next_local.astimezone(UTC)


def _notification_event_payload(notif: Notification) -> dict[str, Any]:
    return {
        "id": str(notif.id),
        "kind": notif.kind,
        "title": notif.title,
        "body": notif.body[:500],
        "conversation_id": str(notif.conversation_id) if notif.conversation_id else None,
        "read_at": notif.read_at.isoformat() if notif.read_at else None,
        "created_at": notif.created_at.isoformat(),
    }


async def execute_scheduled_job(
    job_id: uuid.UUID,
    *,
    runtime: AgentRuntime,
    settings: Settings | None = None,
) -> ScheduledJobRun:
    """Run a scheduled job through LangGraph, persist linked thread/run, and emit notification."""
    cfg = settings or get_settings()

    async with AsyncSessionLocal() as session:
        job = await session.get(ScheduledJob, job_id)
        if job is None:
            raise ValueError(f"Scheduled job {job_id} not found")

        try:
            tz = ZoneInfo(job.timezone)
        except ZoneInfoNotFoundError:
            tz = UTC
        stamp = datetime.now(tz).strftime("%b %d, %H:%M")

        conv = Conversation(
            title=f"{job.name} — {stamp}",
            source="schedule",
        )
        session.add(conv)
        await session.flush()

        user_msg = Message(
            conversation_id=conv.id,
            role="user",
            content=job.prompt,
        )
        session.add(user_msg)

        run = ScheduledJobRun(
            job_id=job.id,
            conversation_id=conv.id,
            status="running",
            started_at=datetime.now(UTC),
        )
        session.add(run)
        job.last_run_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(run)

        run_id = run.id
        conv_id = conv.id
        job_name = job.name
        job_prompt = job.prompt

    assistant_text = ""
    tool_calls: list[dict[str, Any]] | None = None
    run_error: str | None = None

    try:
        async for item in runtime.stream_turn(
            conversation_id=str(conv_id),
            user_content=job_prompt,
            settings=cfg,
        ):
            if item["event"] == "_final":
                assistant_text = item["data"]["content"]
                tool_calls = item["data"]["tool_calls"]
    except Exception as exc:
        logger.exception("Scheduled job %s (%s) execution failed", job_id, job_name)
        run_error = str(exc)

    finished_at = datetime.now(UTC)
    async with AsyncSessionLocal() as session:
        run_row = await session.get(ScheduledJobRun, run_id)
        assert run_row is not None

        if run_error is None:
            assistant_msg = Message(
                conversation_id=conv_id,
                role="assistant",
                content=assistant_text,
                tool_calls=tool_calls,
                created_at=finished_at,
            )
            session.add(assistant_msg)

            conv_row = await session.get(Conversation, conv_id)
            if conv_row is not None:
                conv_row.updated_at = finished_at

            if assistant_text.strip():
                await enqueue_memory_extraction(
                    session,
                    conversation_id=conv_id,
                    user_message=job_prompt,
                    assistant_message=assistant_text,
                )

            summary = assistant_text.strip()[:400] or "Scheduled task completed."
            run_row.status = "succeeded"
            run_row.summary = summary
            run_row.finished_at = finished_at

            notif = Notification(
                kind="schedule",
                title=job_name,
                body=summary,
                conversation_id=conv_id,
                created_at=finished_at,
            )
        else:
            run_row.status = "failed"
            run_row.error = run_error[:2000]
            run_row.finished_at = finished_at

            notif = Notification(
                kind="schedule",
                title=f"Schedule failed: {job_name}",
                body=run_error[:400],
                conversation_id=conv_id,
                created_at=finished_at,
            )

        session.add(notif)
        await session.flush()
        await emit_event(session, "notification", _notification_event_payload(notif))
        await session.commit()
        await session.refresh(run_row)
        return run_row


async def process_due_scheduled_jobs(
    runtime: AgentRuntime,
    settings: Settings | None = None,
) -> int:
    """Claim due enabled schedules via FOR UPDATE SKIP LOCKED and execute them."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)
    claimed_ids: list[uuid.UUID] = []

    async with AsyncSessionLocal() as session:
        stmt = (
            select(ScheduledJob)
            .where(
                ScheduledJob.enabled.is_(True),
                ScheduledJob.next_run_at.is_not(None),
                ScheduledJob.next_run_at <= now,
            )
            .order_by(ScheduledJob.next_run_at.asc())
            .with_for_update(skip_locked=True)
            .limit(5)
        )
        due_jobs = list((await session.execute(stmt)).scalars().all())
        for job in due_jobs:
            job.last_run_at = now
            try:
                job.next_run_at = compute_next_run(job.cron_expr, job.timezone, base_time=now)
            except ValueError as exc:
                logger.error("Disabling schedule %s with invalid cron/tz: %s", job.id, exc)
                job.enabled = False
                job.next_run_at = None
            claimed_ids.append(job.id)
        await session.commit()

    for job_id in claimed_ids:
        await execute_scheduled_job(job_id, runtime=runtime, settings=cfg)

    return len(claimed_ids)


async def process_due_reminders() -> int:
    """Fire pending reminders whose remind_at <= NOW() and emit live notifications."""
    now = datetime.now(UTC)
    fired_count = 0

    async with AsyncSessionLocal() as session:
        stmt = (
            select(Reminder)
            .where(Reminder.status == "pending", Reminder.remind_at <= now)
            .order_by(Reminder.remind_at.asc())
            .with_for_update(skip_locked=True)
            .limit(20)
        )
        due = list((await session.execute(stmt)).scalars().all())
        if not due:
            return 0

        for rem in due:
            rem.status = "fired"
            rem.fired_at = now
            notif = Notification(
                kind="reminder",
                title=f"Reminder: {rem.title}",
                body=rem.message.strip() or rem.title,
                conversation_id=None,
                created_at=now,
            )
            session.add(notif)
            await session.flush()
            await emit_event(session, "notification", _notification_event_payload(notif))
            fired_count += 1

        await session.commit()

    if fired_count:
        logger.info("Fired %d due reminder(s)", fired_count)
    return fired_count
