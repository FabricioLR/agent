import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import error_responses
from app.db.models import Reminder, Task
from app.db.session import get_db

router = APIRouter(prefix="/reminders", tags=["reminders"])

ReminderStatus = Literal["pending", "fired", "dismissed", "cancelled"]

ReminderIdPath = Annotated[
    uuid.UUID,
    Path(description="Unique UUID of the reminder."),
]


class ReminderCreate(BaseModel):
    title: str = Field(
        min_length=1,
        max_length=255,
        description="Short title for the reminder notification.",
        examples=["Call Alex"],
    )
    message: str = Field(
        default="",
        description="Optional detailed reminder message.",
        examples=["Confirm flight details for Friday."],
    )
    remind_at: datetime = Field(
        description="ISO-8601 timestamp (timezone-aware) when the reminder should fire.",
        examples=["2026-12-19T14:00:00Z"],
    )
    task_id: uuid.UUID | None = Field(
        default=None,
        description="Optional UUID of an existing task to link to this reminder.",
    )


class ReminderUpdate(BaseModel):
    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="Updated reminder title.",
    )
    message: str | None = Field(
        default=None,
        description="Updated reminder message.",
    )
    remind_at: datetime | None = Field(
        default=None,
        description="Updated ISO-8601 fire timestamp.",
    )
    status: ReminderStatus | None = Field(
        default=None,
        description="Updated status (`pending`, `fired`, `dismissed`, or `cancelled`).",
    )
    task_id: uuid.UUID | None = Field(
        default=None,
        description="Updated linked task UUID, or `null` to unlink.",
    )


class ReminderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(description="Unique UUID of the reminder.")
    title: str = Field(description="Reminder title.", examples=["Call Alex"])
    message: str = Field(description="Detailed reminder message.")
    remind_at: datetime = Field(description="Scheduled UTC timestamp when the reminder fires.")
    status: str = Field(
        description="Current status (`pending`, `fired`, `dismissed`, or `cancelled`).",
        examples=["pending"],
    )
    task_id: uuid.UUID | None = Field(description="Optional linked task UUID.")
    fired_at: datetime | None = Field(
        description="UTC timestamp when the worker fired the reminder, or `null` if not yet fired.",
    )
    created_at: datetime = Field(description="UTC timestamp when the reminder was created.")


@router.get(
    "",
    response_model=list[ReminderOut],
    summary="List reminders",
    description=(
        "Returns up to 200 reminders ordered chronologically by `remind_at ASC`, "
        "optionally filtered by status."
    ),
)
async def list_reminders(
    reminder_status: ReminderStatus | None = Query(
        default=None,
        alias="status",
        description="Filter reminders by status (`pending`, `fired`, `dismissed`, or `cancelled`).",
    ),
    db: AsyncSession = Depends(get_db),
) -> list[Reminder]:
    stmt = select(Reminder)
    if reminder_status is not None:
        stmt = stmt.where(Reminder.status == reminder_status)
    stmt = stmt.order_by(Reminder.remind_at.asc()).limit(200)
    return list((await db.execute(stmt)).scalars().all())


@router.post(
    "",
    response_model=ReminderOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a reminder",
    description=(
        "Creates a new `pending` reminder that the background worker will fire when `remind_at` "
        "is reached, generating a live notification."
    ),
    responses=error_responses(not_found="Linked task not found"),
)
async def create_reminder(
    payload: ReminderCreate,
    db: AsyncSession = Depends(get_db),
) -> Reminder:
    if payload.task_id is not None:
        task = await db.get(Task, payload.task_id)
        if task is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Linked task not found"
            )

    reminder = Reminder(
        title=payload.title.strip(),
        message=payload.message,
        remind_at=payload.remind_at,
        status="pending",
        task_id=payload.task_id,
    )
    db.add(reminder)
    await db.commit()
    await db.refresh(reminder)
    return reminder


@router.get(
    "/{reminder_id}",
    response_model=ReminderOut,
    summary="Get a reminder",
    description="Retrieves a single reminder by its UUID.",
    responses=error_responses(not_found="Reminder not found"),
)
async def get_reminder(
    reminder_id: ReminderIdPath,
    db: AsyncSession = Depends(get_db),
) -> Reminder:
    reminder = await db.get(Reminder, reminder_id)
    if reminder is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found")
    return reminder


@router.patch(
    "/{reminder_id}",
    response_model=ReminderOut,
    summary="Update a reminder",
    description=(
        "Partially updates a reminder's title, message, schedule time, status, or linked task."
    ),
    responses=error_responses(not_found="Reminder or linked task not found"),
)
async def update_reminder(
    reminder_id: ReminderIdPath,
    payload: ReminderUpdate,
    db: AsyncSession = Depends(get_db),
) -> Reminder:
    reminder = await db.get(Reminder, reminder_id)
    if reminder is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found")

    if "task_id" in payload.model_fields_set and payload.task_id is not None:
        task = await db.get(Task, payload.task_id)
        if task is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Linked task not found"
            )

    if "title" in payload.model_fields_set and payload.title is not None:
        reminder.title = payload.title.strip()
    if "message" in payload.model_fields_set and payload.message is not None:
        reminder.message = payload.message
    if "remind_at" in payload.model_fields_set and payload.remind_at is not None:
        reminder.remind_at = payload.remind_at
    if "status" in payload.model_fields_set and payload.status is not None:
        reminder.status = payload.status
    if "task_id" in payload.model_fields_set:
        reminder.task_id = payload.task_id

    await db.commit()
    await db.refresh(reminder)
    return reminder


@router.delete(
    "/{reminder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a reminder",
    description="Permanently deletes a reminder by its UUID.",
    responses=error_responses(not_found="Reminder not found"),
)
async def delete_reminder(
    reminder_id: ReminderIdPath,
    db: AsyncSession = Depends(get_db),
) -> None:
    reminder = await db.get(Reminder, reminder_id)
    if reminder is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Reminder not found")
    await db.delete(reminder)
    await db.commit()
