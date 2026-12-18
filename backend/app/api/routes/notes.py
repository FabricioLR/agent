import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import any_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import error_responses
from app.db.models import Note
from app.db.session import get_db

router = APIRouter(prefix="/notes", tags=["notes"])

NoteIdPath = Annotated[
    uuid.UUID,
    Path(description="Unique UUID of the note."),
]


def normalize_tags(tags: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in tags:
        tag = raw.strip().lower()
        if tag and tag not in seen:
            seen.add(tag)
            cleaned.append(tag[:64])
    return cleaned


class NoteCreate(BaseModel):
    title: str = Field(
        min_length=1,
        max_length=255,
        description="Title of the note.",
        examples=["Architecture Ideas"],
    )
    content: str = Field(
        default="",
        description="Markdown body content of the note.",
        examples=["Use pgvector for semantic memory retrieval."],
    )
    tags: list[str] = Field(
        default_factory=list,
        description=(
            "List of tags; normalized to lowercase, trimmed, deduplicated, and capped at 64 chars."
        ),
        examples=[["work", "ideas"]],
    )
    pinned: bool = Field(
        default=False,
        description="Whether the note is pinned to the top of note listings.",
        examples=[False],
    )


class NoteUpdate(BaseModel):
    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="Updated note title.",
        examples=["Architecture v2"],
    )
    content: str | None = Field(
        default=None,
        description="Updated Markdown body content.",
    )
    tags: list[str] | None = Field(
        default=None,
        description="Replacement list of tags (normalized on save).",
        examples=[["work", "architecture"]],
    )
    pinned: bool | None = Field(
        default=None,
        description="Updated pinned state.",
    )


class NoteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(description="Unique UUID of the note.")
    title: str = Field(description="Title of the note.", examples=["Architecture Ideas"])
    content: str = Field(description="Markdown content of the note.")
    tags: list[str] = Field(description="Normalized lowercase tags.", examples=[["work", "ideas"]])
    pinned: bool = Field(description="Whether the note is pinned.")
    created_at: datetime = Field(description="UTC timestamp when the note was created.")
    updated_at: datetime = Field(description="UTC timestamp when the note was last modified.")


@router.get(
    "",
    response_model=list[NoteOut],
    summary="List notes",
    description=(
        "Returns up to 200 notes ordered with pinned notes first and then most recently updated. "
        "Supports case-insensitive substring search and exact tag filtering."
    ),
)
async def list_notes(
    q: str | None = Query(
        default=None,
        description="Case-insensitive search across note title and content.",
    ),
    tag: str | None = Query(
        default=None,
        description="Filter notes containing this tag (matched case-insensitively).",
    ),
    db: AsyncSession = Depends(get_db),
) -> list[Note]:
    stmt = select(Note)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(or_(Note.title.ilike(pattern), Note.content.ilike(pattern)))
    if tag and tag.strip():
        stmt = stmt.where(tag.strip().lower() == any_(Note.tags))
    stmt = stmt.order_by(Note.pinned.desc(), Note.updated_at.desc()).limit(200)
    return list((await db.execute(stmt)).scalars().all())


@router.post(
    "",
    response_model=NoteOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a note",
    description="Creates a new note with normalized lowercase tags.",
)
async def create_note(
    payload: NoteCreate,
    db: AsyncSession = Depends(get_db),
) -> Note:
    note = Note(
        title=payload.title.strip(),
        content=payload.content,
        tags=normalize_tags(payload.tags),
        pinned=payload.pinned,
    )
    db.add(note)
    await db.commit()
    await db.refresh(note)
    return note


@router.get(
    "/{note_id}",
    response_model=NoteOut,
    summary="Get a note",
    description="Retrieves a single note by its UUID.",
    responses=error_responses(not_found="Note not found"),
)
async def get_note(
    note_id: NoteIdPath,
    db: AsyncSession = Depends(get_db),
) -> Note:
    note = await db.get(Note, note_id)
    if note is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    return note


@router.patch(
    "/{note_id}",
    response_model=NoteOut,
    summary="Update a note",
    description="Partially updates a note's title, content, tags, or pinned status.",
    responses=error_responses(not_found="Note not found"),
)
async def update_note(
    note_id: NoteIdPath,
    payload: NoteUpdate,
    db: AsyncSession = Depends(get_db),
) -> Note:
    note = await db.get(Note, note_id)
    if note is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")

    if "title" in payload.model_fields_set and payload.title is not None:
        note.title = payload.title.strip()
    if "content" in payload.model_fields_set and payload.content is not None:
        note.content = payload.content
    if "tags" in payload.model_fields_set and payload.tags is not None:
        note.tags = normalize_tags(payload.tags)
    if "pinned" in payload.model_fields_set and payload.pinned is not None:
        note.pinned = payload.pinned

    note.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(note)
    return note


@router.delete(
    "/{note_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a note",
    description="Permanently deletes a note by its UUID.",
    responses=error_responses(not_found="Note not found"),
)
async def delete_note(
    note_id: NoteIdPath,
    db: AsyncSession = Depends(get_db),
) -> None:
    note = await db.get(Note, note_id)
    if note is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    await db.delete(note)
    await db.commit()
