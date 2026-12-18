import json
import uuid
from datetime import UTC, datetime
from typing import Any

from langchain_core.tools import BaseTool, tool

from app.agent.embeddings import embed_text_safe
from app.config import get_settings
from app.db.models import Memory
from app.db.session import AsyncSessionLocal
from app.services.memory import (
    clamp_importance,
    normalize_category,
    normalize_key,
    search_memories,
    upsert_memory,
)


def _memory_dict(mem: Memory) -> dict[str, Any]:
    return {
        "id": str(mem.id),
        "category": mem.category,
        "key": mem.key,
        "content": mem.content,
        "importance": mem.importance,
        "source": mem.source,
        "has_embedding": mem.embedding is not None,
        "updated_at": mem.updated_at.isoformat(),
    }


@tool
async def save_memory(
    content: str,
    category: str = "fact",
    key: str | None = None,
    importance: int = 3,
) -> str:
    """Save or update a long-term personal memory about the user.

    category: profile | preference | fact | project | person.
    key: optional short snake_case key for structured updates/deduplication.
    importance: 1 (low) to 5 (core fact/preference).
    """
    if not content.strip():
        return json.dumps({"error": "Memory content cannot be empty."})

    async with AsyncSessionLocal() as session:
        mem, created = await upsert_memory(
            session,
            content=content,
            category=category,
            key=key,
            importance=importance,
            source="agent_tool",
        )
        return json.dumps(
            {"action": "created" if created else "updated", "memory": _memory_dict(mem)}
        )


@tool
async def search_memory(
    query: str,
    category: str | None = None,
    limit: int = 8,
) -> str:
    """Search long-term personal memories semantically (pgvector) and by keywords."""
    async with AsyncSessionLocal() as session:
        memories = await search_memories(
            session,
            query=query,
            category=category,
            limit=max(1, min(limit, 25)),
        )
        return json.dumps(
            {"count": len(memories), "memories": [_memory_dict(m) for m in memories]}
        )


@tool
async def update_memory(
    memory_id: str,
    content: str | None = None,
    category: str | None = None,
    key: str | None = None,
    importance: int | None = None,
) -> str:
    """Update an existing long-term memory by its UUID."""
    try:
        parsed_id = uuid.UUID(memory_id.strip())
    except ValueError:
        return json.dumps({"error": f"Invalid memory_id '{memory_id}'."})

    async with AsyncSessionLocal() as session:
        mem = await session.get(Memory, parsed_id)
        if mem is None:
            return json.dumps({"error": f"Memory {memory_id} not found."})

        content_changed = False
        if content is not None and content.strip():
            mem.content = content.strip()
            content_changed = True
        if category is not None:
            mem.category = normalize_category(category)
            content_changed = True
        if key is not None:
            mem.key = normalize_key(key)
            content_changed = True
        if importance is not None:
            mem.importance = clamp_importance(importance)

        if content_changed:
            embed_input = f"[{mem.category}] {mem.key + ': ' if mem.key else ''}{mem.content}"
            mem.embedding = await embed_text_safe(embed_input, get_settings())

        mem.updated_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(mem)
        return json.dumps({"updated": _memory_dict(mem)})


@tool
async def forget_memory(memory_id: str) -> str:
    """Permanently delete a long-term memory by its UUID."""
    try:
        parsed_id = uuid.UUID(memory_id.strip())
    except ValueError:
        return json.dumps({"error": f"Invalid memory_id '{memory_id}'."})

    async with AsyncSessionLocal() as session:
        mem = await session.get(Memory, parsed_id)
        if mem is None:
            return json.dumps({"error": f"Memory {memory_id} not found."})
        await session.delete(mem)
        await session.commit()
        return json.dumps({"deleted": memory_id})


MEMORY_TOOLS: list[BaseTool] = [
    save_memory,
    search_memory,
    update_memory,
    forget_memory,
]
