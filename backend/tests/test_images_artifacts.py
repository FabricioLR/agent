import base64
import json
from pathlib import Path

import httpx
import pytest

from app.agent.tools.images import generate_image
from app.config import Settings, get_settings
from app.main import app

# Valid 1x1 transparent PNG
TINY_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


@pytest.fixture
async def api_client():
    base_settings = get_settings()
    mock_settings = Settings(
        database_url=base_settings.database_url,
        searxng_url=base_settings.searxng_url,
        puter_service_url=base_settings.puter_service_url,
        artifacts_dir=base_settings.artifacts_dir,
        llm_provider="mock",
        llm_model="mock-chat",
        embedding_provider="mock",
        embedding_dimensions=base_settings.embedding_dimensions,
    )
    app.dependency_overrides[get_settings] = lambda: mock_settings
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_generate_image_saves_local_artifact_and_cleans_up_on_delete(
    api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    async def fake_puter_request(**kwargs):
        return {
            "mime_type": "image/png",
            "size_bytes": len(TINY_PNG_BYTES),
            "model": kwargs.get("model") or "gpt-image-1-mini",
            "data_base64": base64.b64encode(TINY_PNG_BYTES).decode("ascii"),
        }

    monkeypatch.setattr("app.agent.tools.images._request_puter_image", fake_puter_request)

    conv_id = (await api_client.post("/api/conversations", json={"title": "Image Test"})).json()[
        "id"
    ]
    artifacts_root = Path(get_settings().artifacts_dir)

    try:
        raw = await generate_image.ainvoke(
            {"prompt": "A neon owl perched on a server rack"},
            config={"configurable": {"thread_id": conv_id}},
        )
        result = json.loads(raw)
        assert "error" not in result
        artifact_id = result["artifact_id"]
        assert result["conversation_id"] == conv_id
        assert result["url"] == f"/api/artifacts/{artifact_id}"
        assert result["download_url"] == f"/api/artifacts/{artifact_id}/download"
        assert result["markdown"].startswith("![A neon owl")

        # Verify file exists on local disk inside backend/artifacts/<conv_id>/
        saved_file = artifacts_root / conv_id / f"{artifact_id}.png"
        assert saved_file.is_file()
        assert saved_file.read_bytes() == TINY_PNG_BYTES

        # List artifacts by conversation_id
        list_res = await api_client.get("/api/artifacts", params={"conversation_id": conv_id})
        assert list_res.status_code == 200
        assert any(a["id"] == artifact_id for a in list_res.json())

        # Inline serve endpoint
        serve_res = await api_client.get(f"/api/artifacts/{artifact_id}")
        assert serve_res.status_code == 200
        assert serve_res.headers["content-type"].startswith("image/png")
        assert serve_res.content == TINY_PNG_BYTES

        # Attachment download endpoint
        dl_res = await api_client.get(f"/api/artifacts/{artifact_id}/download")
        assert dl_res.status_code == 200
        assert "attachment" in dl_res.headers.get("content-disposition", "")
        assert dl_res.content == TINY_PNG_BYTES
    finally:
        # Deleting conversation should cascade DB artifact AND remove local folder
        del_res = await api_client.delete(f"/api/conversations/{conv_id}")
        assert del_res.status_code == 204

    assert not (artifacts_root / conv_id).exists()


@pytest.mark.asyncio
async def test_generate_image_surfaces_puter_error(monkeypatch: pytest.MonkeyPatch):
    async def failing_puter(**_kwargs):
        raise RuntimeError("PUTER_AUTH_TOKEN is not set")

    monkeypatch.setattr("app.agent.tools.images._request_puter_image", failing_puter)

    raw = await generate_image.ainvoke({"prompt": "A red apple"})
    parsed = json.loads(raw)
    assert "error" in parsed
    assert "PUTER_AUTH_TOKEN" in parsed["error"]


@pytest.mark.asyncio
async def test_puter_container_health_reported_in_api_health(api_client: httpx.AsyncClient):
    res = await api_client.get("/api/health")
    assert res.status_code == 200
    services = res.json()["services"]
    assert "puter" in services
    assert services["puter"]["ok"] is True
