import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.agent.tools.schedules import (
    create_schedule,
    delete_schedule,
    list_schedules,
    toggle_schedule,
)
from app.config import Settings, get_settings
from app.db.models import Notification, Reminder
from app.db.session import AsyncSessionLocal
from app.main import app
from app.services.events import EventBroadcaster, emit_event
from app.services.scheduler import compute_next_run, process_due_reminders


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


def test_compute_next_run_validation():
    base = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
    nxt = compute_next_run("0 8 * * *", "UTC", base_time=base)
    assert nxt == datetime(2026, 12, 17, 8, 0, tzinfo=UTC)

    with pytest.raises(ValueError):
        compute_next_run("not a cron", "UTC")

    with pytest.raises(ValueError):
        compute_next_run("0 8 * * *", "Invalid/Zone")


@pytest.mark.asyncio
async def test_schedules_crud_and_manual_run(api_client: httpx.AsyncClient):
    # Reject invalid cron
    bad_res = await api_client.post(
        "/api/schedules",
        json={"name": "Bad", "prompt": "hi", "cron_expr": "99 99 * * *"},
    )
    assert bad_res.status_code == 422

    create_res = await api_client.post(
        "/api/schedules",
        json={
            "name": "Daily Briefing Test",
            "prompt": "Give me a short morning briefing.",
            "cron_expr": "0 8 * * *",
            "timezone": "UTC",
            "enabled": True,
        },
    )
    assert create_res.status_code == 201
    job = create_res.json()
    job_id = job["id"]
    assert job["next_run_at"] is not None

    created_conv_id: str | None = None
    created_notif_ids: list[str] = []

    try:
        # Pause & re-enable
        paused = (
            await api_client.patch(f"/api/schedules/{job_id}", json={"enabled": False})
        ).json()
        assert paused["enabled"] is False
        assert paused["next_run_at"] is None

        enabled = (
            await api_client.patch(f"/api/schedules/{job_id}", json={"enabled": True})
        ).json()
        assert enabled["enabled"] is True
        assert enabled["next_run_at"] is not None

        # Trigger manual run
        run_res = await api_client.post(f"/api/schedules/{job_id}/run")
        assert run_res.status_code == 200
        run = run_res.json()
        assert run["status"] == "succeeded"
        assert run["conversation_id"] is not None
        assert "morning briefing" in (run["summary"] or "").lower()
        created_conv_id = run["conversation_id"]

        # Verify run history endpoint
        runs = (await api_client.get(f"/api/schedules/{job_id}/runs")).json()
        assert any(r["id"] == run["id"] for r in runs)

        # Verify linked conversation exists with both messages
        conv = (await api_client.get(f"/api/conversations/{created_conv_id}")).json()
        assert conv["source"] == "schedule"
        assert len(conv["messages"]) == 2

        # Verify notification was created with conversation link
        notifs = (await api_client.get("/api/notifications")).json()
        matching = [n for n in notifs if n["conversation_id"] == created_conv_id]
        assert len(matching) == 1
        assert matching[0]["kind"] == "schedule"
        created_notif_ids.append(matching[0]["id"])
    finally:
        await api_client.delete(f"/api/schedules/{job_id}")
        if created_conv_id:
            await api_client.delete(f"/api/conversations/{created_conv_id}")
        for nid in created_notif_ids:
            await api_client.delete(f"/api/notifications/{nid}")


@pytest.mark.asyncio
async def test_due_reminder_firing_and_notifications_api(api_client: httpx.AsyncClient):
    past_time = datetime.now(UTC) - timedelta(minutes=2)
    rem_res = await api_client.post(
        "/api/reminders",
        json={
            "title": "Drink water test",
            "message": "Stay hydrated!",
            "remind_at": past_time.isoformat(),
        },
    )
    assert rem_res.status_code == 201
    rem_id = rem_res.json()["id"]
    notif_id: str | None = None

    try:
        # Ensure reminder is fired (either by live worker or direct call)
        await process_due_reminders()

        async with AsyncSessionLocal() as session:
            rem = await session.get(Reminder, uuid.UUID(rem_id))
            assert rem is not None
            assert rem.status == "fired"
            assert rem.fired_at is not None

            notifs = list(
                (
                    await session.execute(
                        select(Notification)
                        .where(Notification.title == "Reminder: Drink water test")
                        .order_by(Notification.created_at.desc())
                        .limit(1)
                    )
                )
                .scalars()
                .all()
            )
            assert len(notifs) == 1
            notif_id = str(notifs[0].id)

        # Unread count & mark read API
        unread = (await api_client.get("/api/notifications/unread-count")).json()["unread_count"]
        assert unread >= 1

        read_res = await api_client.patch(f"/api/notifications/{notif_id}/read")
        assert read_res.status_code == 200
        assert read_res.json()["read_at"] is not None

        # Mark all read
        all_read = await api_client.post("/api/notifications/read-all")
        assert all_read.status_code == 200
        assert all_read.json()["unread_count"] == 0
    finally:
        await api_client.delete(f"/api/reminders/{rem_id}")
        if notif_id:
            await api_client.delete(f"/api/notifications/{notif_id}")


@pytest.mark.asyncio
async def test_schedule_agent_tools():
    created = json.loads(
        await create_schedule.ainvoke(
            {
                "name": "Tool Schedule",
                "prompt": "Check tasks.",
                "cron_expr": "0 9 * * 1-5",
                "timezone": "UTC",
            }
        )
    )["created"]
    sched_id = created["id"]
    try:
        listed = json.loads(await list_schedules.ainvoke({}))
        assert any(s["id"] == sched_id for s in listed["schedules"])

        toggled = json.loads(
            await toggle_schedule.ainvoke({"schedule_id": sched_id, "enabled": False})
        )["updated"]
        assert toggled["enabled"] is False
    finally:
        deleted = json.loads(await delete_schedule.ainvoke({"schedule_id": sched_id}))
        assert deleted["deleted"] == sched_id


@pytest.mark.asyncio
async def test_postgres_listen_notify_event_broadcaster():
    broadcaster = EventBroadcaster(database_url=get_settings().database_url)
    await broadcaster.start()
    queue = broadcaster.subscribe()
    try:
        # Give LISTEN connection a brief moment to register
        await asyncio.sleep(0.3)

        marker = str(uuid.uuid4())
        async with AsyncSessionLocal() as session:
            await emit_event(session, "notification", {"title": "Ping", "marker": marker})
            await session.commit()

        received = None
        for _ in range(5):
            msg = await asyncio.wait_for(queue.get(), timeout=3.0)
            if msg.get("data", {}).get("marker") == marker:
                received = msg
                break
        assert received is not None
        assert received["event"] == "notification"
        assert received["data"]["title"] == "Ping"
    finally:
        broadcaster.unsubscribe(queue)
        await broadcaster.stop()
