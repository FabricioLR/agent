import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import error_responses
from app.db.models import Task
from app.db.session import get_db

router = APIRouter(prefix="/tasks", tags=["tasks"])

TaskStatus = Literal["todo", "in_progress", "done"]
TaskPriority = Literal["low", "medium", "high"]

TaskIdPath = Annotated[
    uuid.UUID,
    Path(description="Unique UUID of the task."),
]


class TaskCreate(BaseModel):
    title: str = Field(
        min_length=1,
        max_length=255,
        description="Short summary of the task.",
        examples=["Prepare quarterly review"],
    )
    description: str = Field(
        default="",
        description="Detailed notes or checklist for the task.",
        examples=["Collect metrics from Q4 and summarize key wins."],
    )
    status: TaskStatus = Field(
        default="todo",
        description=(
            "Initial workflow status (`todo`, `in_progress`, or `done`). "
            "Setting `done` sets `completed_at`."
        ),
        examples=["todo"],
    )
    priority: TaskPriority = Field(
        default="medium",
        description="Priority level (`low`, `medium`, or `high`).",
        examples=["high"],
    )
    due_at: datetime | None = Field(
        default=None,
        description="Optional ISO-8601 due date/time (timezone-aware).",
        examples=["2026-12-20T17:00:00Z"],
    )


class TaskUpdate(BaseModel):
    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="Updated task title.",
    )
    description: str | None = Field(
        default=None,
        description="Updated task description.",
    )
    status: TaskStatus | None = Field(
        default=None,
        description=(
            "Updated status. Transitioning to `done` sets `completed_at`; "
            "leaving `done` clears it."
        ),
    )
    priority: TaskPriority | None = Field(
        default=None,
        description="Updated priority (`low`, `medium`, or `high`).",
    )
    due_at: datetime | None = Field(
        default=None,
        description="Updated due date/time, or `null` to clear the due date.",
    )


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(description="Unique UUID of the task.")
    title: str = Field(description="Task title.", examples=["Prepare quarterly review"])
    description: str = Field(description="Task details.")
    status: str = Field(
        description="Current workflow status (`todo`, `in_progress`, or `done`).",
        examples=["todo"],
    )
    priority: str = Field(
        description="Priority level (`low`, `medium`, or `high`).",
        examples=["high"],
    )
    due_at: datetime | None = Field(description="Optional UTC due timestamp.")
    completed_at: datetime | None = Field(
        description="UTC timestamp when the task was marked `done`, or `null` if incomplete.",
    )
    created_at: datetime = Field(description="UTC timestamp when the task was created.")
    updated_at: datetime = Field(description="UTC timestamp when the task was last updated.")


@router.get(
    "",
    response_model=list[TaskOut],
    summary="List tasks",
    description=(
        "Returns up to 200 tasks ordered by status (`in_progress`, then `todo`, then `done`), "
        "earliest due date first, and most recently updated."
    ),
)
async def list_tasks(
    task_status: TaskStatus | None = Query(
        default=None,
        alias="status",
        description="Filter by workflow status (`todo`, `in_progress`, or `done`).",
    ),
    priority: TaskPriority | None = Query(
        default=None,
        description="Filter by priority (`low`, `medium`, or `high`).",
    ),
    db: AsyncSession = Depends(get_db),
) -> list[Task]:
    stmt = select(Task)
    if task_status is not None:
        stmt = stmt.where(Task.status == task_status)
    if priority is not None:
        stmt = stmt.where(Task.priority == priority)

    status_rank = case(
        (Task.status == "in_progress", 0),
        (Task.status == "todo", 1),
        else_=2,
    )
    stmt = stmt.order_by(
        status_rank.asc(),
        Task.due_at.asc().nulls_last(),
        Task.updated_at.desc(),
    ).limit(200)
    return list((await db.execute(stmt)).scalars().all())


@router.post(
    "",
    response_model=TaskOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a task",
    description=(
        "Creates a new task. Automatically populates `completed_at` if created with "
        "`status='done'`."
    ),
)
async def create_task(
    payload: TaskCreate,
    db: AsyncSession = Depends(get_db),
) -> Task:
    now = datetime.now(UTC)
    task = Task(
        title=payload.title.strip(),
        description=payload.description,
        status=payload.status,
        priority=payload.priority,
        due_at=payload.due_at,
        completed_at=now if payload.status == "done" else None,
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)
    return task


@router.get(
    "/{task_id}",
    response_model=TaskOut,
    summary="Get a task",
    description="Retrieves a single task by its UUID.",
    responses=error_responses(not_found="Task not found"),
)
async def get_task(
    task_id: TaskIdPath,
    db: AsyncSession = Depends(get_db),
) -> Task:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    return task


@router.patch(
    "/{task_id}",
    response_model=TaskOut,
    summary="Update a task",
    description=(
        "Partially updates a task. Automatically manages `completed_at` when transitioning "
        "into or out of `done` status; pass `\"due_at\": null` to clear an existing due date."
    ),
    responses=error_responses(not_found="Task not found"),
)
async def update_task(
    task_id: TaskIdPath,
    payload: TaskUpdate,
    db: AsyncSession = Depends(get_db),
) -> Task:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    if "title" in payload.model_fields_set and payload.title is not None:
        task.title = payload.title.strip()
    if "description" in payload.model_fields_set and payload.description is not None:
        task.description = payload.description
    if "priority" in payload.model_fields_set and payload.priority is not None:
        task.priority = payload.priority
    if "due_at" in payload.model_fields_set:
        task.due_at = payload.due_at
    if "status" in payload.model_fields_set and payload.status is not None:
        if payload.status == "done" and task.status != "done":
            task.completed_at = datetime.now(UTC)
        elif payload.status != "done":
            task.completed_at = None
        task.status = payload.status

    task.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(task)
    return task


@router.delete(
    "/{task_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a task",
    description=(
        "Deletes a task by its UUID. Any linked reminders remain intact with `task_id` "
        "set to `null`."
    ),
    responses=error_responses(not_found="Task not found"),
)
async def delete_task(
    task_id: TaskIdPath,
    db: AsyncSession = Depends(get_db),
) -> None:
    task = await db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    await db.delete(task)
    await db.commit()
