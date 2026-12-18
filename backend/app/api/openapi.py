from typing import Any

from pydantic import BaseModel, Field

OPENAPI_DESCRIPTION = """
REST and Server-Sent Events (SSE) API for the **Personal Agent** backend
(FastAPI + LangGraph + PostgreSQL/`pgvector`).

### Key Capabilities
- **Conversations & Streaming Chat**: Persistent multi-turn conversations backed by LangGraph
  checkpoints with real-time token and tool-call streaming over `text/event-stream`.
- **Productivity**: CRUD management for Markdown notes, prioritized tasks, and scheduled reminders.
- **Long-Term Memory**: Semantic (`pgvector`) and keyword memory storage with automatic extraction
  from conversations.
- **Scheduled Jobs**: Cron-based recurring agent tasks with run history and on-demand execution.
- **Notifications & Live Events**: Real-time push notifications bridged from PostgreSQL
  `LISTEN/NOTIFY` to SSE clients.
- **Generated Artifacts**: Inline viewing, downloading, and cleanup of agent-generated images and
  audio files.

### Error Format
Standard HTTP errors return JSON matching `ErrorResponse` (`{"detail": "..."}`).
Validation errors return FastAPI's `422 Unprocessable Entity` schema (`HTTPValidationError`).
""".strip()

OPENAPI_TAGS: list[dict[str, Any]] = [
    {
        "name": "system",
        "description": "Service metadata, dependency health checks, and global SSE event stream.",
    },
    {
        "name": "conversations",
        "description": "Create, manage, and stream messages in persistent agent conversations.",
    },
    {
        "name": "notes",
        "description": "Create, search, tag, pin, and organize personal Markdown notes.",
    },
    {
        "name": "tasks",
        "description": "Manage personal tasks with status workflow, priority, and due dates.",
    },
    {
        "name": "reminders",
        "description": "Schedule one-off reminders, optionally linked to tasks.",
    },
    {
        "name": "memories",
        "description": "Search and manage long-term user memories with semantic embeddings.",
    },
    {
        "name": "schedules",
        "description": (
            "Configure recurring cron-based agent jobs, inspect run logs, and trigger runs."
        ),
    },
    {
        "name": "notifications",
        "description": "List, count, mark as read, and delete reminder and schedule notifications.",
    },
    {
        "name": "artifacts",
        "description": "List, stream, download, and delete agent-generated media artifacts.",
    },
]

SWAGGER_UI_PARAMETERS: dict[str, Any] = {
    "docExpansion": "list",
    "defaultModelsExpandDepth": 1,
    "displayRequestDuration": True,
    "filter": True,
    "tryItOutEnabled": True,
}


class ErrorResponse(BaseModel):
    """Standard JSON error payload returned by HTTP error responses."""

    detail: str = Field(
        description="Human-readable error message explaining why the request failed.",
        examples=["Resource not found"],
    )


def error_responses(
    *,
    bad_request: str | None = None,
    not_found: str | None = None,
    unprocessable: str | None = None,
    service_unavailable: str | None = None,
) -> dict[int | str, dict[str, Any]]:
    """Build reusable OpenAPI error response definitions for FastAPI route decorators."""
    responses: dict[int | str, dict[str, Any]] = {}
    if bad_request:
        responses[400] = {
            "model": ErrorResponse,
            "description": bad_request,
            "content": {"application/json": {"example": {"detail": bad_request}}},
        }
    if not_found:
        responses[404] = {
            "model": ErrorResponse,
            "description": not_found,
            "content": {"application/json": {"example": {"detail": not_found}}},
        }
    if unprocessable:
        responses[422] = {
            "model": ErrorResponse,
            "description": unprocessable,
            "content": {"application/json": {"example": {"detail": unprocessable}}},
        }
    if service_unavailable:
        responses[503] = {
            "model": ErrorResponse,
            "description": service_unavailable,
            "content": {"application/json": {"example": {"detail": service_unavailable}}},
        }
    return responses
