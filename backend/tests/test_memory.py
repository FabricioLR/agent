import json
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.agent.tools.memory import forget_memory, save_memory, search_memory, update_memory
from app.config import Settings, get_settings
from app.db.models import BackgroundJob, Memory
from app.db.session import AsyncSessionLocal
from app.main import app
from app.services.memory import build_memory_context
from app.worker.main import process_next_background_job
from tests.test_conversations import parse_sse_events


@pytest.fixture
async def api_client():
    base_settings = get_settings()
    mock_settings = Settings(
        database_url=base_settings.database_url,
        searxng_url=base_settings.searxng_url,
        llm_provider="mock",
        llm_model="mock-chat",
        embedding_provider="mock",
        embedding_model="mock-embed",
        embedding_dimensions=base_settings.embedding_dimensions,
    )
    app.dependency_overrides[get_settings] = lambda: mock_settings
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_memories_crud_and_pgvector_semantic_search(api_client: httpx.AsyncClient):
    created_ids: list[str] = []
    try:
        m1 = (
            await api_client.post(
                "/api/memories",
                json={
                    "category": "preference",
                    "key": "backend_stack",
                    "content": "Fabricio loves building FastAPI and Postgres pgvector apps.",
                    "importance": 5,
                },
            )
        ).json()
        created_ids.append(m1["id"])
        assert m1["has_embedding"] is True
        assert m1["key"] == "backend_stack"
        assert m1["source"] == "manual"

        m2 = (
            await api_client.post(
                "/api/memories",
                json={
                    "category": "fact",
                    "content": "Enjoys hiking in the Patagonia mountains during summer.",
                    "importance": 3,
                },
            )
        ).json()
        created_ids.append(m2["id"])

        # Semantic search for FastAPI Postgres should rank m1 above m2 via pgvector cosine distance
        search_res = await api_client.get(
            "/api/memories", params={"q": "FastAPI Postgres database"}
        )
        assert search_res.status_code == 200
        items = search_res.json()
        assert len(items) >= 2
        ids_in_order = [item["id"] for item in items]
        assert ids_in_order.index(m1["id"]) < ids_in_order.index(m2["id"])

        # Structured key upsert deduplicates instead of creating a second row
        upsert_res = await api_client.post(
            "/api/memories",
            json={
                "category": "preference",
                "key": "backend_stack",
                "content": "Fabricio builds FastAPI, LangGraph, and Postgres pgvector apps.",
                "importance": 5,
            },
        )
        assert upsert_res.status_code == 201
        assert upsert_res.json()["id"] == m1["id"]
        assert "LangGraph" in upsert_res.json()["content"]

        # Patch memory content & re-embed
        patch_res = await api_client.patch(
            f"/api/memories/{m2['id']}",
            json={"importance": 4, "content": "Loves hiking in Patagonia and Andes trails."},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["importance"] == 4
        assert patch_res.json()["has_embedding"] is True
    finally:
        for mid in created_ids:
            await api_client.delete(f"/api/memories/{mid}")


@pytest.mark.asyncio
async def test_memory_agent_tools_and_context_builder(monkeypatch: pytest.MonkeyPatch):
    base_settings = get_settings()
    mock_settings = Settings(
        database_url=base_settings.database_url,
        searxng_url=base_settings.searxng_url,
        llm_provider="mock",
        embedding_provider="mock",
        embedding_dimensions=base_settings.embedding_dimensions,
    )
    monkeypatch.setattr("app.services.memory.get_settings", lambda: mock_settings)
    monkeypatch.setattr("app.agent.tools.memory.get_settings", lambda: mock_settings)

    saved = json.loads(
        await save_memory.ainvoke(
            {
                "content": "Prefers concise engineering explanations.",
                "category": "preference",
                "key": "comm_style",
                "importance": 5,
            }
        )
    )
    assert saved["action"] == "created"
    mem_id = saved["memory"]["id"]

    try:
        # Upsert via same key updates existing
        saved2 = json.loads(
            await save_memory.ainvoke(
                {
                    "content": "Prefers concise, direct engineering explanations.",
                    "category": "preference",
                    "key": "comm_style",
                    "importance": 5,
                }
            )
        )
        assert saved2["action"] == "updated"
        assert saved2["memory"]["id"] == mem_id

        # Search tool
        found = json.loads(await search_memory.ainvoke({"query": "engineering explanations"}))
        assert any(m["id"] == mem_id for m in found["memories"])

        # Update tool
        updated = json.loads(
            await update_memory.ainvoke({"memory_id": mem_id, "importance": 4})
        )
        assert updated["updated"]["importance"] == 4

        # Context builder injects core preference into prompt block
        async with AsyncSessionLocal() as session:
            ctx = await build_memory_context(
                session, query="how should I explain code?", settings=mock_settings
            )
        assert "Known long-term memories" in ctx
        assert "concise, direct engineering explanations" in ctx
    finally:
        deleted = json.loads(await forget_memory.ainvoke({"memory_id": mem_id}))
        assert deleted["deleted"] == mem_id


@pytest.mark.asyncio
async def test_chat_turn_enqueues_and_worker_extracts_memory(api_client: httpx.AsyncClient):
    base_settings = get_settings()
    mock_settings = Settings(
        database_url=base_settings.database_url,
        searxng_url=base_settings.searxng_url,
        llm_provider="mock",
        llm_model="mock-chat",
        embedding_provider="mock",
        embedding_model="mock-embed",
        embedding_dimensions=base_settings.embedding_dimensions,
    )

    conv_id = (await api_client.post("/api/conversations", json={})).json()["id"]
    extracted_mem_ids: list[uuid.UUID] = []
    job_ids: list[uuid.UUID] = []

    try:
        res = await api_client.post(
            f"/api/conversations/{conv_id}/messages",
            json={"content": "Hi! I prefer dark espresso roast every morning."},
        )
        assert res.status_code == 200
        events = parse_sse_events(res.text)
        assert events[-1]["event"] == "done"

        # Confirm background_jobs row was created for this conversation
        async with AsyncSessionLocal() as session:
            jobs = list(
                (
                    await session.execute(
                        select(BackgroundJob)
                        .where(BackgroundJob.job_type == "extract_memories")
                        .order_by(BackgroundJob.created_at.desc())
                        .limit(5)
                    )
                )
                .scalars()
                .all()
            )
            matching = [j for j in jobs if j.payload.get("conversation_id") == conv_id]
            assert len(matching) == 1
            job = matching[0]
            job_ids.append(job.id)
            # Ensure our test processes this job deterministically with mock_settings
            job.status = "pending"
            await session.commit()

        # Process pending queue via worker helper using mock LLM + mock embeddings
        processed_any = False
        for _ in range(20):
            if not await process_next_background_job(settings=mock_settings):
                break
            processed_any = True
        assert processed_any is True

        # Verify job finished and memory was stored
        async with AsyncSessionLocal() as session:
            job = await session.get(BackgroundJob, job_ids[0])
            assert job is not None
            assert job.status == "done"

            mems = list(
                (
                    await session.execute(
                        select(Memory).where(
                            Memory.source_conversation_id == uuid.UUID(conv_id)
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(mems) >= 1
            assert any("dark espresso roast" in m.content.lower() for m in mems)
            extracted_mem_ids = [m.id for m in mems]
    finally:
        await api_client.delete(f"/api/conversations/{conv_id}")
        async with AsyncSessionLocal() as session:
            for mid in extracted_mem_ids:
                m = await session.get(Memory, mid)
                if m is not None:
                    await session.delete(m)
            for jid in job_ids:
                j = await session.get(BackgroundJob, jid)
                if j is not None:
                    await session.delete(j)
            await session.commit()
