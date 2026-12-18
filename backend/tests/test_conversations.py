import json
from typing import Any

import httpx
import pytest

from app.config import Settings, get_settings
from app.main import app


def parse_sse_events(raw_body: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                data_lines.append(line.removeprefix("data:").strip())
        if data_lines:
            events.append({"event": event_name, "data": json.loads("\n".join(data_lines))})
    return events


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
async def test_health_endpoint(api_client: httpx.AsyncClient):
    res = await api_client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["services"]["postgres"]["ok"] is True


@pytest.mark.asyncio
async def test_conversation_crud_lifecycle(api_client: httpx.AsyncClient):
    # Create
    create_res = await api_client.post("/api/conversations", json={"title": "Test Thread"})
    assert create_res.status_code == 201
    conv = create_res.json()
    conv_id = conv["id"]
    assert conv["title"] == "Test Thread"
    assert conv["source"] == "chat"

    try:
        # List (including pagination params)
        list_res = await api_client.get("/api/conversations", params={"limit": 10, "offset": 0})
        assert list_res.status_code == 200
        ids = [item["id"] for item in list_res.json()]
        assert conv_id in ids

        paged_empty = await api_client.get(
            "/api/conversations", params={"limit": 10, "offset": 10000}
        )
        assert paged_empty.status_code == 200
        assert paged_empty.json() == []

        # Detail
        detail_res = await api_client.get(f"/api/conversations/{conv_id}")
        assert detail_res.status_code == 200
        assert detail_res.json()["messages"] == []

        # Rename
        patch_res = await api_client.patch(
            f"/api/conversations/{conv_id}", json={"title": "Renamed Thread"}
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["title"] == "Renamed Thread"
    finally:
        # Delete
        del_res = await api_client.delete(f"/api/conversations/{conv_id}")
        assert del_res.status_code == 204

    # Verify deleted
    missing_res = await api_client.get(f"/api/conversations/{conv_id}")
    assert missing_res.status_code == 404


@pytest.mark.asyncio
async def test_streaming_multiturn_chat_and_langgraph_checkpointing(
    api_client: httpx.AsyncClient,
):
    create_res = await api_client.post("/api/conversations", json={})
    assert create_res.status_code == 201
    conv_id = create_res.json()["id"]

    try:
        # Turn 1
        res1 = await api_client.post(
            f"/api/conversations/{conv_id}/messages",
            json={"content": "Hello personal agent, remember alpha-42"},
        )
        assert res1.status_code == 200
        assert res1.headers["content-type"].startswith("text/event-stream")

        events1 = parse_sse_events(res1.text)
        event_names1 = [e["event"] for e in events1]
        assert "message_start" in event_names1
        assert "title_updated" in event_names1
        assert "token" in event_names1
        assert event_names1[-1] == "done"

        tokens1 = "".join(e["data"]["content"] for e in events1 if e["event"] == "token")
        done1 = events1[-1]["data"]
        assert tokens1 == done1["content"]
        assert "alpha-42" in done1["content"]

        # Turn 2 — proves LangGraph AsyncPostgresSaver restored Turn 1 from Postgres
        res2 = await api_client.post(
            f"/api/conversations/{conv_id}/messages",
            json={"content": "What was my previous message?"},
        )
        assert res2.status_code == 200
        events2 = parse_sse_events(res2.text)
        assert events2[-1]["event"] == "done"
        done2 = events2[-1]["data"]
        assert "Turn 2 received" in done2["content"]
        assert "alpha-42" in done2["content"]

        # Verify persisted history
        detail_res = await api_client.get(f"/api/conversations/{conv_id}")
        assert detail_res.status_code == 200
        detail = detail_res.json()
        assert detail["title"] == "Hello personal agent, remember alpha-42"
        assert len(detail["messages"]) == 4
        assert [m["role"] for m in detail["messages"]] == [
            "user",
            "assistant",
            "user",
            "assistant",
        ]
    finally:
        await api_client.delete(f"/api/conversations/{conv_id}")


@pytest.mark.asyncio
async def test_missing_api_key_streams_clear_error():
    base_settings = get_settings()
    bad_settings = Settings(
        database_url=base_settings.database_url,
        searxng_url=base_settings.searxng_url,
        llm_provider="openai",
        llm_model="gpt-4o-mini",
        openai_api_key=None,
    )
    app.dependency_overrides[get_settings] = lambda: bad_settings
    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                conv_id = (await client.post("/api/conversations", json={})).json()["id"]
                try:
                    res = await client.post(
                        f"/api/conversations/{conv_id}/messages",
                        json={"content": "Hi"},
                    )
                    assert res.status_code == 200
                    events = parse_sse_events(res.text)
                    assert any(
                        e["event"] == "error" and "OPENAI_API_KEY" in e["data"]["detail"]
                        for e in events
                    )
                finally:
                    await client.delete(f"/api/conversations/{conv_id}")
    finally:
        app.dependency_overrides.clear()
