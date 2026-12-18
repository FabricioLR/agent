import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import error_responses
from app.db.models import Notification
from app.db.session import get_db

router = APIRouter(prefix="/notifications", tags=["notifications"])

NotificationIdPath = Annotated[
    uuid.UUID,
    Path(description="Unique UUID of the notification."),
]


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(description="Unique UUID of the notification.")
    kind: str = Field(
        description="Notification source category (`reminder`, `schedule`, or `system`).",
        examples=["reminder"],
    )
    title: str = Field(
        description="Short notification headline.",
        examples=["Reminder: Standup"],
    )
    body: str = Field(
        description="Notification detail text or scheduled job summary.",
        examples=["Join daily engineering sync."],
    )
    conversation_id: uuid.UUID | None = Field(
        description=(
            "Optional UUID of the linked conversation (set for scheduled job notifications)."
        ),
    )
    read_at: datetime | None = Field(
        description="UTC timestamp when marked as read, or `null` if unread.",
    )
    created_at: datetime = Field(description="UTC timestamp when the notification was created.")


class UnreadCountOut(BaseModel):
    unread_count: int = Field(
        description="Total number of unread notifications.",
        examples=[3],
    )


@router.get(
    "",
    response_model=list[NotificationOut],
    summary="List notifications",
    description=(
        "Returns notifications ordered newest first (`created_at DESC`), optionally "
        "restricted to unread items."
    ),
)
async def list_notifications(
    unread_only: bool = Query(
        default=False,
        description="When `true`, returns only notifications with `read_at = null`.",
    ),
    limit: int = Query(
        default=50,
        ge=1,
        le=200,
        description="Maximum number of notifications to return (1–200).",
    ),
    db: AsyncSession = Depends(get_db),
) -> list[Notification]:
    stmt = select(Notification)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    stmt = stmt.order_by(Notification.created_at.desc()).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


@router.get(
    "/unread-count",
    response_model=UnreadCountOut,
    summary="Get unread notification count",
    description="Returns the total count of notifications that have not yet been marked as read.",
)
async def get_unread_count(
    db: AsyncSession = Depends(get_db),
) -> UnreadCountOut:
    stmt = select(func.count(Notification.id)).where(Notification.read_at.is_(None))
    count = (await db.execute(stmt)).scalar_one()
    return UnreadCountOut(unread_count=int(count))


@router.patch(
    "/{notification_id}/read",
    response_model=NotificationOut,
    summary="Mark a notification as read",
    description=(
        "Marks a single notification as read by setting `read_at` if it is currently unread."
    ),
    responses=error_responses(not_found="Notification not found"),
)
async def mark_notification_read(
    notification_id: NotificationIdPath,
    db: AsyncSession = Depends(get_db),
) -> Notification:
    notif = await db.get(Notification, notification_id)
    if notif is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found"
        )
    if notif.read_at is None:
        notif.read_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(notif)
    return notif


@router.post(
    "/read-all",
    response_model=UnreadCountOut,
    summary="Mark all notifications as read",
    description="Marks every currently unread notification as read and returns `unread_count: 0`.",
)
async def mark_all_notifications_read(
    db: AsyncSession = Depends(get_db),
) -> UnreadCountOut:
    stmt = (
        update(Notification)
        .where(Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    await db.execute(stmt)
    await db.commit()
    return UnreadCountOut(unread_count=0)


@router.delete(
    "/{notification_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a notification",
    description="Permanently deletes a notification by its UUID.",
    responses=error_responses(not_found="Notification not found"),
)
async def delete_notification(
    notification_id: NotificationIdPath,
    db: AsyncSession = Depends(get_db),
) -> None:
    notif = await db.get(Notification, notification_id)
    if notif is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found"
        )
    await db.delete(notif)
    await db.commit()
