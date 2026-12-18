import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool

from app.agent.tools.productivity import (
    cancel_reminder,
    complete_task,
    create_note,
    create_reminder,
    create_task,
    delete_note,
    delete_task,
    list_reminders,
    list_tasks,
    search_notes,
    update_note,
)
from app.config import Settings, get_settings
from app.main import app
from tests.test_conversations import parse_sse_events


class ToolCallingFakeModel(BaseChatModel):
    """Fake model that invokes create_note on turn 1, then replies with the result."""

    @property
    def _llm_type(self) -> str:
        return "fake-tool-caller"

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Any | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, AIMessage]:
        return self

    def _build_message(self, messages: list[BaseMessage]) -> AIMessage:
        if any(isinstance(m, ToolMessage) for m in messages):
            return AIMessage(content="Done! I saved your note in Postgres.")
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "call_create_note_1",
                    "name": "create_note",
                    "args": {
                        "title": "Agent Tool Note",
                        "content": "Created during LangGraph tool loop test.",
                        "tags": ["agent", "test"],
                        "pinned": True,
                    },
                }
            ],
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._build_message(messages))])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=self._build_message(messages))])


@pytest.fixture
async def api_client():
    base_settings = get_settings()
    mock_settings = Settings(
        database_url=base_settings.database_url,
        searxng_url=base_settings.searxng_url,
        llm_provider="mock",
        llm_model="mock-chat",
    )
    app.dependency_overrides[get_settings] = lambda: mock_settings
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_notes_crud_and_filters(api_client: httpx.AsyncClient):
    res = await api_client.post(
        "/api/notes",
        json={
            "title": "Architecture Ideas",
            "content": "Use pgvector for semantic memory.",
            "tags": ["Work", " work ", "Ideas"],
            "pinned": True,
        },
    )
    assert res.status_code == 201
    note = res.json()
    note_id = note["id"]
    assert note["tags"] == ["work", "ideas"]
    assert note["pinned"] is True

    try:
        # Search by query
        q_res = await api_client.get("/api/notes", params={"q": "pgvector"})
        assert q_res.status_code == 200
        assert any(n["id"] == note_id for n in q_res.json())

        # Filter by tag
        tag_res = await api_client.get("/api/notes", params={"tag": "ideas"})
        assert tag_res.status_code == 200
        assert any(n["id"] == note_id for n in tag_res.json())

        # Patch
        patch_res = await api_client.patch(
            f"/api/notes/{note_id}",
            json={"title": "Architecture v2", "pinned": False},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["title"] == "Architecture v2"
        assert patch_res.json()["pinned"] is False
    finally:
        del_res = await api_client.delete(f"/api/notes/{note_id}")
        assert del_res.status_code == 204


@pytest.mark.asyncio
async def test_tasks_and_reminders_lifecycle(api_client: httpx.AsyncClient):
    due = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    task_res = await api_client.post(
        "/api/tasks",
        json={
            "title": "Ship Milestone 2",
            "description": "Notes, tasks, reminders",
            "priority": "high",
            "due_at": due,
        },
    )
    assert task_res.status_code == 201
    task = task_res.json()
    task_id = task["id"]
    assert task["status"] == "todo"
    assert task["completed_at"] is None

    remind_at = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    rem_res = await api_client.post(
        "/api/reminders",
        json={
            "title": "Check Milestone 2 tests",
            "message": "Run pytest in docker",
            "remind_at": remind_at,
            "task_id": task_id,
        },
    )
    assert rem_res.status_code == 201
    rem_id = rem_res.json()["id"]
    assert rem_res.json()["task_id"] == task_id

    try:
        # Transition task to done -> sets completed_at
        done_res = await api_client.patch(f"/api/tasks/{task_id}", json={"status": "done"})
        assert done_res.status_code == 200
        assert done_res.json()["completed_at"] is not None

        # Transition back to in_progress & clear due_at
        reopen_res = await api_client.patch(
            f"/api/tasks/{task_id}", json={"status": "in_progress", "due_at": None}
        )
        assert reopen_res.status_code == 200
        assert reopen_res.json()["completed_at"] is None
        assert reopen_res.json()["due_at"] is None

        # Update reminder status
        rem_patch = await api_client.patch(
            f"/api/reminders/{rem_id}", json={"status": "dismissed"}
        )
        assert rem_patch.status_code == 200
        assert rem_patch.json()["status"] == "dismissed"

        # Deleting task sets reminder.task_id to NULL instead of failing
        del_task = await api_client.delete(f"/api/tasks/{task_id}")
        assert del_task.status_code == 204
        rem_after = await api_client.get(f"/api/reminders/{rem_id}")
        assert rem_after.status_code == 200
        assert rem_after.json()["task_id"] is None
    finally:
        await api_client.delete(f"/api/tasks/{task_id}")
        await api_client.delete(f"/api/reminders/{rem_id}")


@pytest.mark.asyncio
async def test_productivity_tools_directly():
    # Note tools
    created_note = json.loads(
        await create_note.ainvoke(
            {"title": "Direct Tool Note", "content": "Hello tools", "tags": ["pytest"]}
        )
    )["created"]
    note_id = created_note["id"]
    try:
        found = json.loads(await search_notes.ainvoke({"query": "Direct Tool"}))
        assert any(n["id"] == note_id for n in found["notes"])

        updated = json.loads(
            await update_note.ainvoke({"note_id": note_id, "pinned": True})
        )["updated"]
        assert updated["pinned"] is True
    finally:
        await delete_note.ainvoke({"note_id": note_id})

    # Task & Reminder tools
    created_task = json.loads(
        await create_task.ainvoke({"title": "Direct Tool Task", "priority": "high"})
    )["created"]
    task_id = created_task["id"]
    remind_at = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    created_rem = json.loads(
        await create_reminder.ainvoke(
            {"title": "Direct Tool Reminder", "remind_at": remind_at, "task_id": task_id}
        )
    )["created"]
    rem_id = created_rem["id"]

    try:
        listed = json.loads(await list_tasks.ainvoke({"priority": "high"}))
        assert any(t["id"] == task_id for t in listed["tasks"])

        completed = json.loads(await complete_task.ainvoke({"task_id": task_id}))["completed"]
        assert completed["status"] == "done"

        rems = json.loads(await list_reminders.ainvoke({"status": "pending"}))
        assert any(r["id"] == rem_id for r in rems["reminders"])

        cancelled = json.loads(await cancel_reminder.ainvoke({"reminder_id": rem_id}))[
            "cancelled"
        ]
        assert cancelled["status"] == "cancelled"
    finally:
        await delete_task.ainvoke({"task_id": task_id})
        # Clean up reminder via API-equivalent SQLAlchemy deletion
        from app.db.models import Reminder
        from app.db.session import AsyncSessionLocal

        async with AsyncSessionLocal() as session:
            import uuid

            rem = await session.get(Reminder, uuid.UUID(rem_id))
            if rem is not None:
                await session.delete(rem)
                await session.commit()


@pytest.mark.asyncio
async def test_langgraph_streaming_executes_productivity_tool(
    api_client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        "app.agent.graph.build_chat_model",
        lambda _settings: ToolCallingFakeModel(),
    )

    conv_id = (await api_client.post("/api/conversations", json={})).json()["id"]
    created_note_id: str | None = None

    try:
        res = await api_client.post(
            f"/api/conversations/{conv_id}/messages",
            json={"content": "Please save a note called Agent Tool Note"},
        )
        assert res.status_code == 200
        events = parse_sse_events(res.text)
        names = [e["event"] for e in events]
        assert "tool_start" in names
        assert "tool_end" in names
        assert names[-1] == "done"

        tool_end = next(e["data"] for e in events if e["event"] == "tool_end")
        assert tool_end["name"] == "create_note"
        created_note_id = json.loads(tool_end["output"])["created"]["id"]

        done_data = events[-1]["data"]
        assert "saved your note" in done_data["content"].lower()
        assert len(done_data["tool_calls"]) == 1
        assert done_data["tool_calls"][0]["status"] == "completed"

        # Confirm note is actually persisted and readable from REST API
        note_res = await api_client.get(f"/api/notes/{created_note_id}")
        assert note_res.status_code == 200
        assert note_res.json()["title"] == "Agent Tool Note"

        # Confirm tool_calls were persisted on the assistant Message row
        conv_detail = (await api_client.get(f"/api/conversations/{conv_id}")).json()
        assistant_msg = conv_detail["messages"][-1]
        assert assistant_msg["role"] == "assistant"
        assert assistant_msg["tool_calls"][0]["name"] == "create_note"
    finally:
        await api_client.delete(f"/api/conversations/{conv_id}")
        if created_note_id:
            await api_client.delete(f"/api/notes/{created_note_id}")
