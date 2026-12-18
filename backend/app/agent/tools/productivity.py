import json
import uuid
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.tools import BaseTool, tool
from sqlalchemy import any_, case, or_, select

from app.api.routes.notes import normalize_tags
from app.config import get_settings
from app.db.models import Note, Reminder, Task
from app.db.session import AsyncSessionLocal

VALID_TASK_STATUSES = {"todo", "in_progress", "done"}
VALID_TASK_PRIORITIES = {"low", "medium", "high"}
VALID_REMINDER_STATUSES = {"pending", "fired", "dismissed", "cancelled"}


def _parse_uuid(value: str, label: str = "id") -> tuple[uuid.UUID | None, str | None]:
    try:
        return uuid.UUID(value.strip()), None
    except ValueError:
        return None, f"Invalid {label}: '{value}' is not a valid UUID."


def _parse_datetime(value: str | None) -> tuple[datetime | None, str | None]:
    if value is None or not value.strip():
        return None, None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None, f"Invalid ISO-8601 datetime: '{value}'. Example: 2026-12-20T09:00:00Z"

    if dt.tzinfo is None:
        settings = get_settings()
        try:
            tz = ZoneInfo(settings.app_timezone)
        except ZoneInfoNotFoundError:
            tz = UTC
        dt = dt.replace(tzinfo=tz)
    return dt.astimezone(UTC), None


def _note_dict(note: Note) -> dict[str, Any]:
    return {
        "id": str(note.id),
        "title": note.title,
        "content": note.content,
        "tags": note.tags,
        "pinned": note.pinned,
        "updated_at": note.updated_at.isoformat(),
    }


def _task_dict(task: Task) -> dict[str, Any]:
    return {
        "id": str(task.id),
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "priority": task.priority,
        "due_at": task.due_at.isoformat() if task.due_at else None,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
    }


def _reminder_dict(reminder: Reminder) -> dict[str, Any]:
    return {
        "id": str(reminder.id),
        "title": reminder.title,
        "message": reminder.message,
        "remind_at": reminder.remind_at.isoformat(),
        "status": reminder.status,
        "task_id": str(reminder.task_id) if reminder.task_id else None,
    }


@tool
async def create_note(
    title: str,
    content: str = "",
    tags: list[str] | None = None,
    pinned: bool = False,
) -> str:
    """Create a new personal markdown note stored in Postgres."""
    async with AsyncSessionLocal() as session:
        note = Note(
            title=title.strip() or "Untitled note",
            content=content,
            tags=normalize_tags(tags or []),
            pinned=pinned,
        )
        session.add(note)
        await session.commit()
        await session.refresh(note)
        return json.dumps({"created": _note_dict(note)})


@tool
async def search_notes(
    query: str | None = None,
    tag: str | None = None,
    limit: int = 10,
) -> str:
    """Search or list personal notes by text query and/or tag."""
    capped = max(1, min(limit, 50))
    async with AsyncSessionLocal() as session:
        stmt = select(Note)
        if query and query.strip():
            pattern = f"%{query.strip()}%"
            stmt = stmt.where(or_(Note.title.ilike(pattern), Note.content.ilike(pattern)))
        if tag and tag.strip():
            stmt = stmt.where(tag.strip().lower() == any_(Note.tags))
        stmt = stmt.order_by(Note.pinned.desc(), Note.updated_at.desc()).limit(capped)
        notes = list((await session.execute(stmt)).scalars().all())
        return json.dumps({"count": len(notes), "notes": [_note_dict(n) for n in notes]})


@tool
async def update_note(
    note_id: str,
    title: str | None = None,
    content: str | None = None,
    tags: list[str] | None = None,
    pinned: bool | None = None,
) -> str:
    """Update an existing personal note by its UUID."""
    parsed_id, err = _parse_uuid(note_id, "note_id")
    if err:
        return json.dumps({"error": err})

    async with AsyncSessionLocal() as session:
        note = await session.get(Note, parsed_id)
        if note is None:
            return json.dumps({"error": f"Note {note_id} not found."})
        if title is not None:
            note.title = title.strip() or note.title
        if content is not None:
            note.content = content
        if tags is not None:
            note.tags = normalize_tags(tags)
        if pinned is not None:
            note.pinned = pinned
        note.updated_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(note)
        return json.dumps({"updated": _note_dict(note)})


@tool
async def delete_note(note_id: str) -> str:
    """Delete a personal note by its UUID."""
    parsed_id, err = _parse_uuid(note_id, "note_id")
    if err:
        return json.dumps({"error": err})

    async with AsyncSessionLocal() as session:
        note = await session.get(Note, parsed_id)
        if note is None:
            return json.dumps({"error": f"Note {note_id} not found."})
        await session.delete(note)
        await session.commit()
        return json.dumps({"deleted": note_id})


@tool
async def create_task(
    title: str,
    description: str = "",
    priority: str = "medium",
    due_at: str | None = None,
) -> str:
    """Create a personal task. priority: low, medium, or high. due_at: ISO-8601 datetime."""
    normalized_priority = priority.strip().lower()
    if normalized_priority not in VALID_TASK_PRIORITIES:
        return json.dumps(
            {"error": f"Invalid priority '{priority}'. Must be one of: low, medium, high."}
        )
    parsed_due, due_err = _parse_datetime(due_at)
    if due_err:
        return json.dumps({"error": due_err})

    async with AsyncSessionLocal() as session:
        task = Task(
            title=title.strip() or "Untitled task",
            description=description,
            status="todo",
            priority=normalized_priority,
            due_at=parsed_due,
        )
        session.add(task)
        await session.commit()
        await session.refresh(task)
        return json.dumps({"created": _task_dict(task)})


@tool
async def list_tasks(
    status: str | None = None,
    priority: str | None = None,
    limit: int = 20,
) -> str:
    """List personal tasks optionally filtered by status (todo|in_progress|done) and priority."""
    capped = max(1, min(limit, 50))
    async with AsyncSessionLocal() as session:
        stmt = select(Task)
        if status and status.strip():
            s = status.strip().lower()
            if s not in VALID_TASK_STATUSES:
                return json.dumps({"error": f"Invalid status '{status}'."})
            stmt = stmt.where(Task.status == s)
        if priority and priority.strip():
            p = priority.strip().lower()
            if p not in VALID_TASK_PRIORITIES:
                return json.dumps({"error": f"Invalid priority '{priority}'."})
            stmt = stmt.where(Task.priority == p)

        status_rank = case(
            (Task.status == "in_progress", 0),
            (Task.status == "todo", 1),
            else_=2,
        )
        stmt = stmt.order_by(
            status_rank.asc(),
            Task.due_at.asc().nulls_last(),
            Task.updated_at.desc(),
        ).limit(capped)
        tasks = list((await session.execute(stmt)).scalars().all())
        return json.dumps({"count": len(tasks), "tasks": [_task_dict(t) for t in tasks]})


@tool
async def update_task(
    task_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    due_at: str | None = None,
) -> str:
    """Update a personal task's fields by its UUID."""
    parsed_id, err = _parse_uuid(task_id, "task_id")
    if err:
        return json.dumps({"error": err})

    if status is not None and status.strip().lower() not in VALID_TASK_STATUSES:
        return json.dumps({"error": f"Invalid status '{status}'."})
    if priority is not None and priority.strip().lower() not in VALID_TASK_PRIORITIES:
        return json.dumps({"error": f"Invalid priority '{priority}'."})

    parsed_due: datetime | None = None
    if due_at is not None:
        parsed_due, due_err = _parse_datetime(due_at)
        if due_err:
            return json.dumps({"error": due_err})

    async with AsyncSessionLocal() as session:
        task = await session.get(Task, parsed_id)
        if task is None:
            return json.dumps({"error": f"Task {task_id} not found."})

        if title is not None:
            task.title = title.strip() or task.title
        if description is not None:
            task.description = description
        if priority is not None:
            task.priority = priority.strip().lower()
        if due_at is not None:
            task.due_at = parsed_due
        if status is not None:
            new_status = status.strip().lower()
            if new_status == "done" and task.status != "done":
                task.completed_at = datetime.now(UTC)
            elif new_status != "done":
                task.completed_at = None
            task.status = new_status

        task.updated_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(task)
        return json.dumps({"updated": _task_dict(task)})


@tool
async def complete_task(task_id: str) -> str:
    """Mark a personal task as done by its UUID."""
    parsed_id, err = _parse_uuid(task_id, "task_id")
    if err:
        return json.dumps({"error": err})

    async with AsyncSessionLocal() as session:
        task = await session.get(Task, parsed_id)
        if task is None:
            return json.dumps({"error": f"Task {task_id} not found."})
        now = datetime.now(UTC)
        task.status = "done"
        task.completed_at = task.completed_at or now
        task.updated_at = now
        await session.commit()
        await session.refresh(task)
        return json.dumps({"completed": _task_dict(task)})


@tool
async def delete_task(task_id: str) -> str:
    """Delete a personal task by its UUID."""
    parsed_id, err = _parse_uuid(task_id, "task_id")
    if err:
        return json.dumps({"error": err})

    async with AsyncSessionLocal() as session:
        task = await session.get(Task, parsed_id)
        if task is None:
            return json.dumps({"error": f"Task {task_id} not found."})
        await session.delete(task)
        await session.commit()
        return json.dumps({"deleted": task_id})


@tool
async def create_reminder(
    title: str,
    remind_at: str,
    message: str = "",
    task_id: str | None = None,
) -> str:
    """Create a scheduled reminder. remind_at must be an ISO-8601 datetime string."""
    parsed_dt, dt_err = _parse_datetime(remind_at)
    if dt_err or parsed_dt is None:
        return json.dumps({"error": dt_err or "remind_at is required."})

    linked_task_id: uuid.UUID | None = None
    if task_id:
        linked_task_id, task_err = _parse_uuid(task_id, "task_id")
        if task_err:
            return json.dumps({"error": task_err})

    async with AsyncSessionLocal() as session:
        if linked_task_id is not None:
            task = await session.get(Task, linked_task_id)
            if task is None:
                return json.dumps({"error": f"Linked task {task_id} not found."})

        reminder = Reminder(
            title=title.strip() or "Reminder",
            message=message,
            remind_at=parsed_dt,
            status="pending",
            task_id=linked_task_id,
        )
        session.add(reminder)
        await session.commit()
        await session.refresh(reminder)
        return json.dumps({"created": _reminder_dict(reminder)})


@tool
async def list_reminders(
    status: str | None = "pending",
    limit: int = 20,
) -> str:
    """List reminders filtered by status (pending|fired|dismissed|cancelled) or all if empty."""
    capped = max(1, min(limit, 50))
    async with AsyncSessionLocal() as session:
        stmt = select(Reminder)
        if status and status.strip():
            s = status.strip().lower()
            if s not in VALID_REMINDER_STATUSES:
                return json.dumps({"error": f"Invalid status '{status}'."})
            stmt = stmt.where(Reminder.status == s)
        stmt = stmt.order_by(Reminder.remind_at.asc()).limit(capped)
        reminders = list((await session.execute(stmt)).scalars().all())
        return json.dumps(
            {"count": len(reminders), "reminders": [_reminder_dict(r) for r in reminders]}
        )


@tool
async def cancel_reminder(reminder_id: str) -> str:
    """Cancel a reminder by its UUID."""
    parsed_id, err = _parse_uuid(reminder_id, "reminder_id")
    if err:
        return json.dumps({"error": err})

    async with AsyncSessionLocal() as session:
        reminder = await session.get(Reminder, parsed_id)
        if reminder is None:
            return json.dumps({"error": f"Reminder {reminder_id} not found."})
        reminder.status = "cancelled"
        await session.commit()
        await session.refresh(reminder)
        return json.dumps({"cancelled": _reminder_dict(reminder)})


PRODUCTIVITY_TOOLS: list[BaseTool] = [
    create_note,
    search_notes,
    update_note,
    delete_note,
    create_task,
    list_tasks,
    update_task,
    complete_task,
    delete_task,
    create_reminder,
    list_reminders,
    cancel_reminder,
]
