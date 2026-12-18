import asyncio
import logging
import os
import signal
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.agent.graph import AgentRuntime
from app.agent.tools import get_default_tools
from app.config import Settings, get_settings
from app.db.models import BackgroundJob, WorkerHeartbeat
from app.db.session import AsyncSessionLocal, engine
from app.services.memory import extract_and_store_memories
from app.services.scheduler import process_due_reminders, process_due_scheduled_jobs

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [worker] %(message)s",
)
logger = logging.getLogger(__name__)

WORKER_ID = os.getenv("HOSTNAME", "worker-1")
POLL_INTERVAL_SECONDS = 3
MAX_JOB_ATTEMPTS = 3


async def record_heartbeat() -> None:
    now = datetime.now(UTC)
    stmt = (
        insert(WorkerHeartbeat)
        .values(worker_id=WORKER_ID, status="running", last_seen_at=now)
        .on_conflict_do_update(
            index_elements=[WorkerHeartbeat.worker_id],
            set_={"status": "running", "last_seen_at": now},
        )
    )
    async with AsyncSessionLocal() as session:
        await session.execute(stmt)
        await session.commit()


async def process_next_background_job(settings: Settings | None = None) -> bool:
    """Claim and process a single pending background job via FOR UPDATE SKIP LOCKED."""
    cfg = settings or get_settings()
    now = datetime.now(UTC)

    async with AsyncSessionLocal() as session:
        stmt = (
            select(BackgroundJob)
            .where(BackgroundJob.status == "pending", BackgroundJob.run_after <= now)
            .order_by(BackgroundJob.run_after.asc(), BackgroundJob.created_at.asc())
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        job = (await session.execute(stmt)).scalar_one_or_none()
        if job is None:
            return False

        job.status = "running"
        job.attempts += 1
        await session.commit()
        job_id = job.id
        job_type = job.job_type
        payload = dict(job.payload or {})
        attempts = job.attempts

    try:
        async with AsyncSessionLocal() as session:
            if job_type == "extract_memories":
                raw_conv_id = payload.get("conversation_id")
                conv_id = uuid.UUID(str(raw_conv_id)) if raw_conv_id else None
                stored = await extract_and_store_memories(
                    session,
                    conversation_id=conv_id,
                    user_message=str(payload.get("user_message") or ""),
                    assistant_message=str(payload.get("assistant_message") or ""),
                    settings=cfg,
                )
                logger.info("Job %s (extract_memories) stored %d memories", job_id, len(stored))
            else:
                logger.warning("Unknown background job_type '%s' for job %s", job_type, job_id)

            job_row = await session.get(BackgroundJob, job_id)
            if job_row is not None:
                job_row.status = "done"
                job_row.last_error = None
                job_row.finished_at = datetime.now(UTC)
                await session.commit()
    except Exception as exc:
        logger.exception("Background job %s (%s) failed", job_id, job_type)
        async with AsyncSessionLocal() as session:
            job_row = await session.get(BackgroundJob, job_id)
            if job_row is not None:
                job_row.last_error = str(exc)[:2000]
                if attempts < MAX_JOB_ATTEMPTS:
                    job_row.status = "pending"
                    job_row.run_after = datetime.now(UTC) + timedelta(seconds=15 * attempts)
                else:
                    job_row.status = "failed"
                    job_row.finished_at = datetime.now(UTC)
                await session.commit()

    return True


async def run_worker() -> None:
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    settings = get_settings()
    runtime = AgentRuntime(
        database_url=settings.database_url,
        tools=get_default_tools(),
    )
    await runtime.start()

    logger.info("Starting personal-agent worker (%s)", WORKER_ID)
    try:
        while not stop_event.is_set():
            try:
                await record_heartbeat()
                await process_due_reminders()
                await process_due_scheduled_jobs(runtime=runtime, settings=settings)
                for _ in range(5):
                    if stop_event.is_set():
                        break
                    processed = await process_next_background_job(settings=settings)
                    if not processed:
                        break
            except Exception as exc:
                logger.warning("Worker tick failed (waiting for DB/migrations): %s", exc)

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=POLL_INTERVAL_SECONDS)
            except TimeoutError:
                pass
    finally:
        logger.info("Shutting down worker (%s)", WORKER_ID)
        await runtime.stop()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run_worker())
