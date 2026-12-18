import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import AgentRuntime
from app.agent.llm import LLMConfigurationError
from app.api.openapi import error_responses
from app.api.routes.artifacts import cleanup_conversation_artifacts
from app.config import Settings, get_settings
from app.db.models import Conversation, Message
from app.db.session import AsyncSessionLocal, get_db
from app.services.memory import enqueue_memory_extraction

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/conversations", tags=["conversations"])

ConversationIdPath = Annotated[
    uuid.UUID,
    Path(description="Unique UUID of the conversation."),
]


class ConversationCreate(BaseModel):
    title: str | None = Field(
        default=None,
        max_length=255,
        description="Optional conversation title. Defaults to `'New chat'` when omitted or blank.",
        examples=["Trip planning"],
    )


class ConversationUpdate(BaseModel):
    title: str = Field(
        min_length=1,
        max_length=255,
        description="New non-empty title for the conversation.",
        examples=["Summer 2026 itinerary"],
    )


class ToolCallTrace(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(
        description="Unique identifier of the tool invocation.",
        examples=["call_abc123"],
    )
    name: str = Field(
        description="Name of the invoked agent tool.",
        examples=["create_note"],
    )
    args: dict[str, Any] = Field(
        default_factory=dict,
        description="Arguments passed to the tool.",
        examples=[{"title": "Grocery list", "tags": ["personal"]}],
    )
    output: str | None = Field(
        default=None,
        description="Serialized output returned by the tool, or `null` if still running.",
        examples=['{"created": {"id": "..."}}'],
    )
    status: str = Field(
        description="Execution status of the tool call (`running`, `completed`, or `error`).",
        examples=["completed"],
    )


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(description="Unique UUID of the message.")
    conversation_id: uuid.UUID = Field(description="UUID of the parent conversation.")
    role: str = Field(
        description="Message author role (`user`, `assistant`, `tool`, or `system`).",
        examples=["assistant"],
    )
    content: str = Field(
        description="Text/Markdown content of the message.",
        examples=["I created a note titled 'Grocery list'."],
    )
    tool_calls: list[ToolCallTrace] | None = Field(
        default=None,
        description="Recorded tool-call traces executed during this assistant turn, if any.",
    )
    created_at: datetime = Field(description="UTC timestamp when the message was created.")


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(description="Unique UUID of the conversation.")
    title: str = Field(
        description="Display title of the conversation.",
        examples=["Trip planning"],
    )
    source: str = Field(
        description=(
            "Origin of the conversation (`chat` for interactive threads, "
            "`schedule` for scheduled job runs)."
        ),
        examples=["chat"],
    )
    created_at: datetime = Field(description="UTC timestamp when the conversation was created.")
    updated_at: datetime = Field(description="UTC timestamp of the last conversation activity.")


class ConversationDetailOut(ConversationOut):
    messages: list[MessageOut] = Field(
        description="Chronologically ordered message history for the conversation.",
    )


class SendMessageRequest(BaseModel):
    content: str = Field(
        min_length=1,
        max_length=32000,
        description="User message prompt to send to the agent.",
        examples=["Remind me to call Alex tomorrow at 10am."],
    )


def _format_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _derive_title(content: str, max_len: int = 60) -> str:
    collapsed = " ".join(content.strip().split())
    if len(collapsed) <= max_len:
        return collapsed or "New chat"
    truncated = collapsed[:max_len].rsplit(" ", 1)[0].strip()
    return f"{truncated or collapsed[:max_len]}..."


def _get_runtime(request: Request) -> AgentRuntime:
    runtime = getattr(request.app.state, "agent_runtime", None)
    if runtime is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Agent runtime is not initialized",
        )
    return runtime


@router.get(
    "",
    response_model=list[ConversationOut],
    summary="List conversations",
    description=(
        "Returns conversations ordered by most recent activity (`updated_at DESC`), "
        "with offset pagination."
    ),
)
async def list_conversations(
    limit: int = Query(
        default=30,
        ge=1,
        le=100,
        description="Maximum number of conversations to return (1–100).",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="Number of conversations to skip for pagination.",
    ),
    db: AsyncSession = Depends(get_db),
) -> list[Conversation]:
    stmt = (
        select(Conversation)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .offset(offset)
        .limit(limit)
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.post(
    "",
    response_model=ConversationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a conversation",
    description=(
        "Creates a new interactive (`source='chat'`) conversation thread. "
        "If no title is supplied, it starts as `'New chat'` and is automatically renamed "
        "from the first user message."
    ),
)
async def create_conversation(
    payload: ConversationCreate | None = None,
    db: AsyncSession = Depends(get_db),
) -> Conversation:
    title = (payload.title.strip() if payload and payload.title else "") or "New chat"
    conversation = Conversation(title=title, source="chat")
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return conversation


@router.get(
    "/{conversation_id}",
    response_model=ConversationDetailOut,
    summary="Get conversation with messages",
    description=(
        "Retrieves a single conversation and its full message history in chronological order."
    ),
    responses=error_responses(not_found="Conversation not found"),
)
async def get_conversation(
    conversation_id: ConversationIdPath,
    db: AsyncSession = Depends(get_db),
) -> ConversationDetailOut:
    conversation = await db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc())
    )
    messages = list((await db.execute(stmt)).scalars().all())
    return ConversationDetailOut(
        id=conversation.id,
        title=conversation.title,
        source=conversation.source,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=[MessageOut.model_validate(m) for m in messages],
    )


@router.patch(
    "/{conversation_id}",
    response_model=ConversationOut,
    summary="Rename a conversation",
    description=(
        "Updates the title of an existing conversation and refreshes its `updated_at` timestamp."
    ),
    responses=error_responses(not_found="Conversation not found"),
)
async def update_conversation(
    conversation_id: ConversationIdPath,
    payload: ConversationUpdate,
    db: AsyncSession = Depends(get_db),
) -> Conversation:
    conversation = await db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    conversation.title = payload.title.strip()
    conversation.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(conversation)
    return conversation


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a conversation",
    description=(
        "Deletes the conversation, cascades to its messages and artifact records, removes "
        "conversation artifact files from disk, and clears its LangGraph checkpoint thread."
    ),
    responses=error_responses(not_found="Conversation not found"),
)
async def delete_conversation(
    conversation_id: ConversationIdPath,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    conversation = await db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    await db.delete(conversation)
    await db.commit()

    cleanup_conversation_artifacts(settings.artifacts_dir, conversation_id)

    runtime = getattr(request.app.state, "agent_runtime", None)
    if runtime is not None:
        await runtime.delete_thread(str(conversation_id))


@router.post(
    "/{conversation_id}/messages",
    response_class=StreamingResponse,
    summary="Send a message and stream the agent reply (SSE)",
    description=(
        "Persists the user message, runs a LangGraph agent turn with memory context and tools, "
        "streams progress over Server-Sent Events (`text/event-stream`), persists the final "
        "assistant message, and enqueues background memory extraction.\n\n"
        "### SSE Event Types\n"
        '- `message_start`: `{"conversation_id": "<uuid>", "user_message_id": "<uuid>"}`\n'
        "- `title_updated`: Emitted on the first turn when `'New chat'` is auto-renamed: "
        '`{"conversation_id": "<uuid>", "title": "..."}`\n'
        '- `token`: Incremental assistant text chunk: `{"content": "..."}`\n'
        "- `tool_start`: Tool invocation started: "
        '`{"id": "...", "name": "...", "args": {...}}`\n'
        "- `tool_end`: Tool invocation finished: "
        '`{"id": "...", "name": "...", "output": "..."}`\n'
        "- `done`: Final persisted assistant turn: "
        '`{"message_id": "<uuid>", "content": "...", "tool_calls": [...] | null}`\n'
        '- `error`: Streamed runtime or LLM configuration error: `{"detail": "..."}`'
    ),
    responses={
        200: {
            "description": "Server-Sent Events stream of the agent turn.",
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                    "example": (
                        'event: message_start\n'
                        'data: {"conversation_id": "550e8400-e29b-41d4-a716-446655440000", '
                        '"user_message_id": "660e8400-e29b-41d4-a716-446655440001"}\n\n'
                        'event: token\n'
                        'data: {"content": "Hello! "}\n\n'
                        'event: done\n'
                        'data: {"message_id": "770e8400-e29b-41d4-a716-446655440002", '
                        '"content": "Hello! How can I help?", "tool_calls": null}\n\n'
                    ),
                }
            },
        },
        **error_responses(
            not_found="Conversation not found",
            unprocessable="Message content cannot be empty",
            service_unavailable="Agent runtime is not initialized",
        ),
    },
)
async def send_message(
    conversation_id: ConversationIdPath,
    payload: SendMessageRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    runtime = _get_runtime(request)

    conversation = await db.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    user_content = payload.content.strip()
    if not user_content:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Message content cannot be empty",
        )

    now = datetime.now(UTC)
    user_msg = Message(
        conversation_id=conversation_id,
        role="user",
        content=user_content,
        created_at=now,
    )
    db.add(user_msg)

    new_title: str | None = None
    if conversation.title == "New chat":
        new_title = _derive_title(user_content)
        conversation.title = new_title

    conversation.updated_at = now
    await db.commit()
    await db.refresh(user_msg)

    async def event_stream():
        yield _format_sse(
            "message_start",
            {
                "conversation_id": str(conversation_id),
                "user_message_id": str(user_msg.id),
            },
        )
        if new_title is not None:
            yield _format_sse(
                "title_updated",
                {"conversation_id": str(conversation_id), "title": new_title},
            )

        assistant_text = ""
        tool_calls: list[dict[str, Any]] | None = None

        try:
            async for item in runtime.stream_turn(
                conversation_id=str(conversation_id),
                user_content=user_content,
                settings=settings,
            ):
                if await request.is_disconnected():
                    logger.info("Client disconnected during stream for %s", conversation_id)
                    break

                event_name = item["event"]
                data = item["data"]
                if event_name == "_final":
                    assistant_text = data["content"]
                    tool_calls = data["tool_calls"]
                else:
                    yield _format_sse(event_name, data)

            async with AsyncSessionLocal() as session:
                assistant_msg = Message(
                    conversation_id=conversation_id,
                    role="assistant",
                    content=assistant_text,
                    tool_calls=tool_calls,
                    created_at=datetime.now(UTC),
                )
                session.add(assistant_msg)
                conv = await session.get(Conversation, conversation_id)
                if conv is not None:
                    conv.updated_at = datetime.now(UTC)
                if assistant_text.strip():
                    await enqueue_memory_extraction(
                        session,
                        conversation_id=conversation_id,
                        user_message=user_content,
                        assistant_message=assistant_text,
                    )
                await session.commit()
                await session.refresh(assistant_msg)

            yield _format_sse(
                "done",
                {
                    "message_id": str(assistant_msg.id),
                    "content": assistant_text,
                    "tool_calls": tool_calls,
                },
            )
        except LLMConfigurationError as exc:
            yield _format_sse("error", {"detail": str(exc)})
        except Exception as exc:
            logger.exception("Error streaming agent turn for %s", conversation_id)
            yield _format_sse("error", {"detail": f"Agent error: {exc}"})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
