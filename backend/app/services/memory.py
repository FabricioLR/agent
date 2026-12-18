import json
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.embeddings import embed_text_safe
from app.agent.llm import LLMConfigurationError, build_chat_model, extract_text_content
from app.config import Settings, get_settings
from app.db.models import BackgroundJob, Conversation, Memory

logger = logging.getLogger(__name__)

VALID_MEMORY_CATEGORIES = {"profile", "preference", "fact", "project", "person"}
VALID_MEMORY_SOURCES = {"auto", "agent_tool", "manual"}

EXTRACTION_SYSTEM_PROMPT = """You extract durable, long-term personal memories about the user.
Only extract lasting facts, preferences, profile info, ongoing projects, or important people.
Ignore ephemeral chit-chat, one-off questions, or temporary instructions.

Return ONLY a JSON array (empty [] if nothing worth remembering). Each element must have:
- "category": one of "profile", "preference", "fact", "project", "person"
- "key": optional short snake_case canonical key for deduplication (or null)
- "content": concise, standalone statement about the user
- "importance": integer from 1 to 5 (5 = core profile/preference, 3 = standard fact)

Example:
[
  {
    "category": "preference",
    "key": "favorite_language",
    "content": "User prefers Python and TypeScript for personal projects.",
    "importance": 4
  }
]
"""

MOCK_EXTRACTION_PATTERNS: list[tuple[re.Pattern[str], str, str, int]] = [
    (
        re.compile(r"\b(?:my name is|i am called)\s+([A-Za-z][A-Za-z0-9 _-]{1,40})", re.I),
        "profile",
        "user_name",
        5,
    ),
    (
        re.compile(r"\b(?:i prefer|i like|i love)\s+([^.!?\n]{3,120})", re.I),
        "preference",
        "user_preference",
        4,
    ),
    (
        re.compile(r"\b(?:i am working on|i'm working on|my project is)\s+([^.!?\n]{3,120})", re.I),
        "project",
        "current_project",
        4,
    ),
    (
        re.compile(r"\bremember(?:\s+that)?\s+([^.!?\n]{3,160})", re.I),
        "fact",
        "remembered_fact",
        4,
    ),
]


def normalize_category(category: str | None) -> str:
    if not category:
        return "fact"
    cleaned = category.strip().lower()
    return cleaned if cleaned in VALID_MEMORY_CATEGORIES else "fact"


def normalize_key(key: str | None) -> str | None:
    if not key or not key.strip():
        return None
    slug = re.sub(r"[^a-z0-9]+", "_", key.strip().lower()).strip("_")
    return slug[:120] or None


def clamp_importance(importance: int | None) -> int:
    if importance is None:
        return 3
    return max(1, min(5, int(importance)))


async def upsert_memory(
    session: AsyncSession,
    *,
    content: str,
    category: str = "fact",
    key: str | None = None,
    importance: int = 3,
    source: str = "manual",
    source_conversation_id: uuid.UUID | None = None,
    settings: Settings | None = None,
) -> tuple[Memory, bool]:
    """Create or deduplicate/update a memory in Postgres with pgvector embedding.

    Returns (memory, created_new).
    """
    cfg = settings or get_settings()
    cleaned_content = content.strip()
    cat = normalize_category(category)
    norm_key = normalize_key(key)
    imp = clamp_importance(importance)
    src = source if source in VALID_MEMORY_SOURCES else "manual"

    embed_input = f"[{cat}] {norm_key + ': ' if norm_key else ''}{cleaned_content}"
    embedding = await embed_text_safe(embed_input, cfg)

    existing: Memory | None = None

    # 1. Exact (category, key) match for structured upsert
    if norm_key is not None:
        stmt = (
            select(Memory)
            .where(Memory.category == cat, Memory.key == norm_key)
            .order_by(Memory.updated_at.desc())
            .limit(1)
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()

    # 2. Near-duplicate semantic match within same category
    if existing is None and embedding is not None:
        distance = Memory.embedding.cosine_distance(embedding)
        stmt = (
            select(Memory)
            .where(
                Memory.category == cat,
                Memory.embedding.is_not(None),
                distance < 0.08,
            )
            .order_by(distance.asc())
            .limit(1)
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()

    now = datetime.now(UTC)
    if existing is not None:
        existing.content = cleaned_content
        existing.importance = max(existing.importance, imp)
        if norm_key is not None:
            existing.key = norm_key
        if embedding is not None:
            existing.embedding = embedding
        if source_conversation_id is not None:
            existing.source_conversation_id = source_conversation_id
        existing.updated_at = now
        await session.commit()
        await session.refresh(existing)
        return existing, False

    memory = Memory(
        category=cat,
        key=norm_key,
        content=cleaned_content,
        importance=imp,
        source=src,
        source_conversation_id=source_conversation_id,
        embedding=embedding,
        created_at=now,
        updated_at=now,
    )
    session.add(memory)
    await session.commit()
    await session.refresh(memory)
    return memory, True


async def search_memories(
    session: AsyncSession,
    *,
    query: str | None = None,
    category: str | None = None,
    source: str | None = None,
    limit: int = 20,
    settings: Settings | None = None,
) -> list[Memory]:
    """List or semantically search personal memories (gracefully falling back to ILIKE)."""
    cfg = settings or get_settings()
    capped = max(1, min(limit, 100))

    base_filters = []
    if category and category.strip():
        base_filters.append(Memory.category == normalize_category(category))
    if source and source.strip() and source.strip().lower() in VALID_MEMORY_SOURCES:
        base_filters.append(Memory.source == source.strip().lower())

    cleaned_query = (query or "").strip()
    if not cleaned_query:
        stmt = (
            select(Memory)
            .where(*base_filters)
            .order_by(Memory.importance.desc(), Memory.updated_at.desc())
            .limit(capped)
        )
        return list((await session.execute(stmt)).scalars().all())

    results: list[Memory] = []
    seen_ids: set[uuid.UUID] = set()

    # Semantic pgvector search first when embeddings are available
    query_vec = await embed_text_safe(cleaned_query, cfg)
    if query_vec is not None:
        distance = Memory.embedding.cosine_distance(query_vec)
        vec_stmt = (
            select(Memory)
            .where(*base_filters, Memory.embedding.is_not(None))
            .order_by(distance.asc())
            .limit(capped)
        )
        for mem in (await session.execute(vec_stmt)).scalars().all():
            results.append(mem)
            seen_ids.add(mem.id)

    # Supplement / fallback with ILIKE search (covers un-embedded memories or exact key matches)
    if len(results) < capped:
        pattern = f"%{cleaned_query}%"
        kw_stmt = (
            select(Memory)
            .where(
                *base_filters,
                or_(Memory.content.ilike(pattern), Memory.key.ilike(pattern)),
            )
            .order_by(Memory.importance.desc(), Memory.updated_at.desc())
            .limit(capped)
        )
        for mem in (await session.execute(kw_stmt)).scalars().all():
            if mem.id not in seen_ids:
                results.append(mem)
                seen_ids.add(mem.id)
                if len(results) >= capped:
                    break

    return results


async def build_memory_context(
    session: AsyncSession,
    *,
    query: str,
    settings: Settings | None = None,
    top_k: int = 6,
) -> str:
    """Build a compact personal memory block for system prompt injection."""
    cfg = settings or get_settings()
    collected: list[Memory] = []
    seen: set[uuid.UUID] = set()

    # 1. Core profile & high-importance preferences always included
    core_stmt = (
        select(Memory)
        .where(Memory.category.in_(["profile", "preference"]), Memory.importance >= 4)
        .order_by(Memory.importance.desc(), Memory.updated_at.desc())
        .limit(6)
    )
    for mem in (await session.execute(core_stmt)).scalars().all():
        collected.append(mem)
        seen.add(mem.id)

    # 2. Query-relevant semantic/keyword memories
    relevant = await search_memories(session, query=query, limit=top_k, settings=cfg)
    for mem in relevant:
        if mem.id not in seen:
            collected.append(mem)
            seen.add(mem.id)

    if not collected:
        return ""

    lines = ["Known long-term memories about the user:"]
    for mem in collected:
        key_part = f" ({mem.key})" if mem.key else ""
        lines.append(f"- [{mem.category}{key_part}] {mem.content}")
    return "\n".join(lines)


async def enqueue_memory_extraction(
    session: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user_message: str,
    assistant_message: str,
) -> BackgroundJob:
    job = BackgroundJob(
        job_type="extract_memories",
        payload={
            "conversation_id": str(conversation_id),
            "user_message": user_message[:4000],
            "assistant_message": assistant_message[:4000],
        },
        status="pending",
        run_after=datetime.now(UTC),
    )
    session.add(job)
    await session.flush()
    return job


def _parse_extraction_json(raw: str) -> list[dict[str, Any]]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\[.*\]", text, re.DOTALL)
        if not match:
            return []
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, dict) and item.get("content")]


def _mock_extract_memories(user_message: str) -> list[dict[str, Any]]:
    extracted: list[dict[str, Any]] = []
    for pattern, category, key, importance in MOCK_EXTRACTION_PATTERNS:
        match = pattern.search(user_message)
        if match:
            snippet = match.group(0).strip().rstrip(".,;:")
            extracted.append(
                {
                    "category": category,
                    "key": key,
                    "content": snippet,
                    "importance": importance,
                }
            )
    return extracted


async def extract_and_store_memories(
    session: AsyncSession,
    *,
    conversation_id: uuid.UUID | None,
    user_message: str,
    assistant_message: str,
    settings: Settings | None = None,
) -> list[Memory]:
    """Extract durable personal facts from a conversation turn and upsert them."""
    cfg = settings or get_settings()
    if not user_message.strip():
        return []

    if conversation_id is not None:
        conv = await session.get(Conversation, conversation_id)
        if conv is None:
            logger.info(
                "Skipping memory extraction: conversation %s was deleted", conversation_id
            )
            return []

    candidates: list[dict[str, Any]] = []
    if cfg.llm_provider.strip().lower() == "mock":
        candidates = _mock_extract_memories(user_message)
    else:
        try:
            model = build_chat_model(cfg)
            response = await model.ainvoke(
                [
                    SystemMessage(content=EXTRACTION_SYSTEM_PROMPT),
                    HumanMessage(
                        content=(
                            f"User message:\n{user_message}\n\n"
                            f"Assistant reply:\n{assistant_message}"
                        )
                    ),
                ]
            )
            candidates = _parse_extraction_json(extract_text_content(response.content))
        except LLMConfigurationError as exc:
            logger.debug("Skipping background memory extraction: %s", exc)
            return []

    stored: list[Memory] = []
    for item in candidates[:5]:
        content = str(item.get("content", "")).strip()
        if not content:
            continue
        mem, _created = await upsert_memory(
            session,
            content=content,
            category=str(item.get("category") or "fact"),
            key=str(item["key"]) if item.get("key") else None,
            importance=int(item.get("importance") or 3),
            source="auto",
            source_conversation_id=conversation_id,
            settings=cfg,
        )
        stored.append(mem)
    return stored
