import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.embeddings import embed_text_safe
from app.api.openapi import error_responses
from app.config import Settings, get_settings
from app.db.models import Memory
from app.db.session import get_db
from app.services.memory import (
    clamp_importance,
    normalize_category,
    normalize_key,
    search_memories,
    upsert_memory,
)

router = APIRouter(prefix="/memories", tags=["memories"])

MemoryCategory = Literal["profile", "preference", "fact", "project", "person"]
MemorySource = Literal["auto", "agent_tool", "manual"]

MemoryIdPath = Annotated[
    uuid.UUID,
    Path(description="Unique UUID of the memory."),
]


class MemoryCreate(BaseModel):
    category: MemoryCategory = Field(
        default="fact",
        description="Semantic category (`profile`, `preference`, `fact`, `project`, or `person`).",
        examples=["preference"],
    )
    key: str | None = Field(
        default=None,
        max_length=120,
        description=(
            "Optional short canonical key used to deduplicate/upsert memories within the "
            "same category."
        ),
        examples=["preferred_editor"],
    )
    content: str = Field(
        min_length=1,
        max_length=4000,
        description="Memory statement to store and embed.",
        examples=["Prefers Neovim with dark colorschemes."],
    )
    importance: int = Field(
        default=3,
        ge=1,
        le=5,
        description=(
            "Relative priority from 1 (low) to 5 (critical) used when ranking prompt context."
        ),
        examples=[4],
    )


class MemoryUpdate(BaseModel):
    category: MemoryCategory | None = Field(
        default=None,
        description="Updated category. Triggers re-embedding.",
    )
    key: str | None = Field(
        default=None,
        max_length=120,
        description="Updated canonical key, or `null` to clear. Triggers re-embedding.",
    )
    content: str | None = Field(
        default=None,
        min_length=1,
        max_length=4000,
        description="Updated memory text. Triggers re-embedding.",
    )
    importance: int | None = Field(
        default=None,
        ge=1,
        le=5,
        description="Updated importance score (1–5).",
    )


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(description="Unique UUID of the memory.")
    category: str = Field(
        description="Memory category (`profile`, `preference`, `fact`, `project`, or `person`).",
        examples=["preference"],
    )
    key: str | None = Field(
        description="Optional normalized deduplication key.",
        examples=["preferred_editor"],
    )
    content: str = Field(
        description="Stored memory content.",
        examples=["Prefers Neovim with dark colorschemes."],
    )
    importance: int = Field(description="Importance rank from 1 to 5.", examples=[4])
    source: str = Field(
        description="How the memory was created (`auto`, `agent_tool`, or `manual`).",
        examples=["manual"],
    )
    source_conversation_id: uuid.UUID | None = Field(
        description="UUID of the conversation this memory was extracted from, if any.",
    )
    has_embedding: bool = Field(
        description="Whether a `pgvector` embedding vector is stored for semantic search.",
        examples=[True],
    )
    created_at: datetime = Field(description="UTC timestamp when the memory was created.")
    updated_at: datetime = Field(description="UTC timestamp when the memory was last updated.")


def _to_out(mem: Memory) -> MemoryOut:
    return MemoryOut(
        id=mem.id,
        category=mem.category,
        key=mem.key,
        content=mem.content,
        importance=mem.importance,
        source=mem.source,
        source_conversation_id=mem.source_conversation_id,
        has_embedding=mem.embedding is not None,
        created_at=mem.created_at,
        updated_at=mem.updated_at,
    )


@router.get(
    "",
    response_model=list[MemoryOut],
    summary="List or search memories",
    description=(
        "Returns stored memories filtered by optional category and source. "
        "When `q` is provided, performs semantic vector search (`pgvector`) with keyword fallback."
    ),
)
async def list_memories(
    q: str | None = Query(
        default=None,
        description="Optional natural-language semantic or keyword search query.",
    ),
    category: MemoryCategory | None = Query(
        default=None,
        description=(
            "Filter by memory category (`profile`, `preference`, `fact`, `project`, or `person`)."
        ),
    ),
    source: MemorySource | None = Query(
        default=None,
        description="Filter by creation source (`auto`, `agent_tool`, or `manual`).",
    ),
    limit: int = Query(
        default=50,
        ge=1,
        le=100,
        description="Maximum number of memories to return (1–100).",
    ),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[MemoryOut]:
    memories = await search_memories(
        db,
        query=q,
        category=category,
        source=source,
        limit=limit,
        settings=settings,
    )
    return [_to_out(m) for m in memories]


@router.post(
    "",
    response_model=MemoryOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create or upsert a memory",
    description=(
        "Creates a manual memory and computes its embedding vector. If another memory "
        "with the same `category` and `key` already exists, it is updated in place."
    ),
)
async def create_memory(
    payload: MemoryCreate,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MemoryOut:
    mem, _created = await upsert_memory(
        db,
        content=payload.content,
        category=payload.category,
        key=payload.key,
        importance=payload.importance,
        source="manual",
        settings=settings,
    )
    return _to_out(mem)


@router.get(
    "/{memory_id}",
    response_model=MemoryOut,
    summary="Get a memory",
    description="Retrieves a single memory by its UUID.",
    responses=error_responses(not_found="Memory not found"),
)
async def get_memory(
    memory_id: MemoryIdPath,
    db: AsyncSession = Depends(get_db),
) -> MemoryOut:
    mem = await db.get(Memory, memory_id)
    if mem is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    return _to_out(mem)


@router.patch(
    "/{memory_id}",
    response_model=MemoryOut,
    summary="Update a memory",
    description=(
        "Partially updates a memory. Modifying `category`, `key`, or `content` automatically "
        "recomputes the stored embedding vector."
    ),
    responses=error_responses(not_found="Memory not found"),
)
async def update_memory_endpoint(
    memory_id: MemoryIdPath,
    payload: MemoryUpdate,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> MemoryOut:
    mem = await db.get(Memory, memory_id)
    if mem is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")

    needs_reembed = False
    if "category" in payload.model_fields_set and payload.category is not None:
        mem.category = normalize_category(payload.category)
        needs_reembed = True
    if "key" in payload.model_fields_set:
        mem.key = normalize_key(payload.key)
        needs_reembed = True
    if "content" in payload.model_fields_set and payload.content is not None:
        mem.content = payload.content.strip()
        needs_reembed = True
    if "importance" in payload.model_fields_set and payload.importance is not None:
        mem.importance = clamp_importance(payload.importance)

    if needs_reembed:
        embed_input = f"[{mem.category}] {mem.key + ': ' if mem.key else ''}{mem.content}"
        mem.embedding = await embed_text_safe(embed_input, settings)

    mem.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(mem)
    return _to_out(mem)


@router.delete(
    "/{memory_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a memory",
    description="Permanently deletes a memory by its UUID.",
    responses=error_responses(not_found="Memory not found"),
)
async def delete_memory(
    memory_id: MemoryIdPath,
    db: AsyncSession = Depends(get_db),
) -> None:
    mem = await db.get(Memory, memory_id)
    if mem is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    await db.delete(mem)
    await db.commit()
