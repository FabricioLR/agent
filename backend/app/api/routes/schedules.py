import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import AgentRuntime
from app.api.openapi import error_responses
from app.config import Settings, get_settings
from app.db.models import ScheduledJob, ScheduledJobRun
from app.db.session import get_db
from app.services.scheduler import compute_next_run, execute_scheduled_job

router = APIRouter(prefix="/schedules", tags=["schedules"])

ScheduleIdPath = Annotated[
    uuid.UUID,
    Path(description="Unique UUID of the scheduled job."),
]


class ScheduleCreate(BaseModel):
    name: str = Field(
        min_length=1,
        max_length=160,
        description="Human-readable name for the recurring scheduled job.",
        examples=["Morning briefing"],
    )
    prompt: str = Field(
        min_length=1,
        max_length=8000,
        description="Prompt executed by the agent on each scheduled run.",
        examples=["Summarize my open high-priority tasks and today's reminders."],
    )
    cron_expr: str = Field(
        min_length=5,
        max_length=100,
        description="Standard 5-field cron expression (`minute hour day month weekday`).",
        examples=["0 8 * * 1-5"],
    )
    timezone: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "IANA timezone name used to evaluate `cron_expr`. Defaults to the server's "
            "`APP_TIMEZONE`."
        ),
        examples=["America/Sao_Paulo"],
    )
    enabled: bool = Field(
        default=True,
        description="Whether the job is active and scheduled for upcoming runs.",
        examples=[True],
    )


class ScheduleUpdate(BaseModel):
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=160,
        description="Updated schedule name.",
    )
    prompt: str | None = Field(
        default=None,
        min_length=1,
        max_length=8000,
        description="Updated agent prompt.",
    )
    cron_expr: str | None = Field(
        default=None,
        min_length=5,
        max_length=100,
        description="Updated 5-field cron expression.",
        examples=["30 9 * * *"],
    )
    timezone: str | None = Field(
        default=None,
        max_length=64,
        description="Updated IANA timezone name.",
        examples=["UTC"],
    )
    enabled: bool | None = Field(
        default=None,
        description="Enable or pause automatic execution (pausing clears `next_run_at`).",
    )


class ScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(description="Unique UUID of the scheduled job.")
    name: str = Field(description="Display name of the schedule.", examples=["Morning briefing"])
    prompt: str = Field(description="Prompt run by the agent on trigger.")
    cron_expr: str = Field(
        description="Normalized 5-field cron expression.",
        examples=["0 8 * * 1-5"],
    )
    timezone: str = Field(description="IANA timezone used to compute run times.", examples=["UTC"])
    enabled: bool = Field(description="Whether automatic runs are enabled.")
    next_run_at: datetime | None = Field(
        description="Next scheduled UTC execution timestamp, or `null` when disabled.",
    )
    last_run_at: datetime | None = Field(
        description="UTC timestamp of the most recent execution, or `null` if never run.",
    )
    created_at: datetime = Field(description="UTC timestamp when the schedule was created.")
    updated_at: datetime = Field(description="UTC timestamp when the schedule was last updated.")


class ScheduleRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(description="Unique UUID of the job run record.")
    job_id: uuid.UUID = Field(description="UUID of the parent scheduled job.")
    conversation_id: uuid.UUID | None = Field(
        description="UUID of the `source='schedule'` conversation created for this run.",
    )
    status: str = Field(
        description="Run status (`running`, `succeeded`, or `failed`).",
        examples=["succeeded"],
    )
    summary: str | None = Field(
        description="Truncated preview (up to 400 chars) of the agent's reply on success.",
    )
    error: str | None = Field(
        description="Error detail if the run failed, otherwise `null`.",
    )
    started_at: datetime = Field(description="UTC timestamp when execution started.")
    finished_at: datetime | None = Field(
        description="UTC timestamp when execution finished, or `null` while running.",
    )


@router.get(
    "",
    response_model=list[ScheduleOut],
    summary="List scheduled jobs",
    description="Returns up to 100 scheduled jobs ordered by creation date descending.",
)
async def list_schedules(
    db: AsyncSession = Depends(get_db),
) -> list[ScheduledJob]:
    stmt = select(ScheduledJob).order_by(ScheduledJob.created_at.desc()).limit(100)
    return list((await db.execute(stmt)).scalars().all())


@router.post(
    "",
    response_model=ScheduleOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a scheduled job",
    description=(
        "Validates the 5-field cron expression and IANA timezone, computes `next_run_at` when "
        "enabled, and saves the recurring scheduled job."
    ),
    responses=error_responses(
        unprocessable="Invalid 5-field cron expression or IANA timezone",
    ),
)
async def create_schedule(
    payload: ScheduleCreate,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ScheduledJob:
    tz_name = (payload.timezone or settings.app_timezone or "UTC").strip()
    cron_expr = " ".join(payload.cron_expr.strip().split())
    try:
        next_run = compute_next_run(cron_expr, tz_name)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    job = ScheduledJob(
        name=payload.name.strip(),
        prompt=payload.prompt.strip(),
        cron_expr=cron_expr,
        timezone=tz_name,
        enabled=payload.enabled,
        next_run_at=next_run if payload.enabled else None,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job


@router.get(
    "/{schedule_id}",
    response_model=ScheduleOut,
    summary="Get a scheduled job",
    description="Retrieves a single scheduled job by its UUID.",
    responses=error_responses(not_found="Schedule not found"),
)
async def get_schedule(
    schedule_id: ScheduleIdPath,
    db: AsyncSession = Depends(get_db),
) -> ScheduledJob:
    job = await db.get(ScheduledJob, schedule_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    return job


@router.patch(
    "/{schedule_id}",
    response_model=ScheduleOut,
    summary="Update a scheduled job",
    description=(
        "Partially updates a scheduled job, re-validates its cron expression and timezone, "
        "and recomputes `next_run_at` (or clears it when disabled)."
    ),
    responses=error_responses(
        not_found="Schedule not found",
        unprocessable="Invalid 5-field cron expression or IANA timezone",
    ),
)
async def update_schedule(
    schedule_id: ScheduleIdPath,
    payload: ScheduleUpdate,
    db: AsyncSession = Depends(get_db),
) -> ScheduledJob:
    job = await db.get(ScheduledJob, schedule_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")

    if "name" in payload.model_fields_set and payload.name is not None:
        job.name = payload.name.strip()
    if "prompt" in payload.model_fields_set and payload.prompt is not None:
        job.prompt = payload.prompt.strip()
    if "cron_expr" in payload.model_fields_set and payload.cron_expr is not None:
        job.cron_expr = " ".join(payload.cron_expr.strip().split())
    if "timezone" in payload.model_fields_set and payload.timezone is not None:
        job.timezone = payload.timezone.strip()
    if "enabled" in payload.model_fields_set and payload.enabled is not None:
        job.enabled = payload.enabled

    try:
        next_run = compute_next_run(job.cron_expr, job.timezone)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc

    job.next_run_at = next_run if job.enabled else None
    job.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(job)
    return job


@router.delete(
    "/{schedule_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a scheduled job",
    description="Deletes a scheduled job and cascades deletion to its recorded run history.",
    responses=error_responses(not_found="Schedule not found"),
)
async def delete_schedule(
    schedule_id: ScheduleIdPath,
    db: AsyncSession = Depends(get_db),
) -> None:
    job = await db.get(ScheduledJob, schedule_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    await db.delete(job)
    await db.commit()


@router.get(
    "/{schedule_id}/runs",
    response_model=list[ScheduleRunOut],
    summary="List schedule run history",
    description=(
        "Returns up to 50 most recent execution runs for a scheduled job (`started_at DESC`)."
    ),
    responses=error_responses(not_found="Schedule not found"),
)
async def list_schedule_runs(
    schedule_id: ScheduleIdPath,
    db: AsyncSession = Depends(get_db),
) -> list[ScheduledJobRun]:
    job = await db.get(ScheduledJob, schedule_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")
    stmt = (
        select(ScheduledJobRun)
        .where(ScheduledJobRun.job_id == schedule_id)
        .order_by(ScheduledJobRun.started_at.desc())
        .limit(50)
    )
    return list((await db.execute(stmt)).scalars().all())


@router.post(
    "/{schedule_id}/run",
    response_model=ScheduleRunOut,
    summary="Trigger a scheduled job immediately",
    description=(
        "Executes the scheduled job synchronously through the LangGraph agent runtime, creates "
        "a linked conversation and run record, and emits a live `notification` event on finish."
    ),
    responses=error_responses(
        not_found="Schedule not found",
        service_unavailable="Agent runtime is not initialized",
    ),
)
async def trigger_schedule_now(
    schedule_id: ScheduleIdPath,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ScheduledJobRun:
    job = await db.get(ScheduledJob, schedule_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Schedule not found")

    runtime: AgentRuntime | None = getattr(request.app.state, "agent_runtime", None)
    if runtime is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Agent runtime is not initialized",
        )

    return await execute_scheduled_job(schedule_id, runtime=runtime, settings=settings)
