import io
import json
import wave
from pathlib import Path

import httpx
import pytest

from app.agent.tools.audio import normalize_audio_payload, pcm_to_wav, text_to_audio
from app.config import Settings, get_settings
from app.main import app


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


def test_pcm_to_wav_and_normalize_payload():
    # 0.5 seconds of silence at 24kHz, 16-bit mono (2 bytes/sample)
    raw_pcm = b"\x00\x00" * 12000
    wav_bytes, duration = pcm_to_wav(raw_pcm, sample_rate=24000)
    assert wav_bytes.startswith(b"RIFF")
    assert duration == 0.5

    with wave.open(io.BytesIO(wav_bytes), "rb") as w:
        assert w.getnchannels() == 1
        assert w.getsampwidth() == 2
        assert w.getframerate() == 24000
        assert w.getnframes() == 12000

    # Normalizing raw PCM wraps to WAV
    out_bytes, mime, ext, norm_dur = normalize_audio_payload(
        raw_pcm, "audio/L16;codec=pcm;rate=24000"
    )
    assert mime == "audio/wav"
    assert ext == "wav"
    assert norm_dur == 0.5
    assert out_bytes.startswith(b"RIFF")

    # Normalizing already-valid WAV passes through without double-wrapping
    passthru_bytes, mime2, ext2, dur2 = normalize_audio_payload(wav_bytes, "audio/wav")
    assert passthru_bytes == wav_bytes
    assert mime2 == "audio/wav"
    assert ext2 == "wav"
    assert dur2 == 0.5


@pytest.mark.asyncio
async def test_text_to_audio_saves_wav_artifact_and_cleans_up_on_delete(
    api_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
):
    base_settings = get_settings()
    tts_settings = Settings(
        database_url=base_settings.database_url,
        artifacts_dir=base_settings.artifacts_dir,
        google_api_key="test-google-key",
        genai_tts_model="gemini-2.5-flash-preview-tts",
        genai_tts_voice="Kore",
    )
    monkeypatch.setattr("app.agent.tools.audio.get_settings", lambda: tts_settings)

    raw_pcm = b"\x00\x00" * 24000  # 1.0s of 24kHz mono 16-bit PCM

    async def fake_synthesize(**kwargs):
        assert kwargs["voice"] == "Puck"
        assert kwargs["model"] == "gemini-2.5-flash-preview-tts"
        assert kwargs["api_key"] == "test-google-key"
        return raw_pcm, "audio/L16;codec=pcm;rate=24000"

    monkeypatch.setattr("app.agent.tools.audio._synthesize_genai_audio", fake_synthesize)

    conv_id = (await api_client.post("/api/conversations", json={"title": "Audio Test"})).json()[
        "id"
    ]
    artifacts_root = Path(base_settings.artifacts_dir)

    try:
        raw = await text_to_audio.ainvoke(
            {"text": "Hello from Gemini text to speech!", "voice": "Puck", "style": "cheerfully"},
            config={"configurable": {"thread_id": conv_id}},
        )
        result = json.loads(raw)
        assert "error" not in result
        artifact_id = result["artifact_id"]
        assert result["conversation_id"] == conv_id
        assert result["mime_type"] == "audio/wav"
        assert result["voice"] == "Puck"
        assert result["duration_seconds"] == 1.0
        assert result["url"] == f"/api/artifacts/{artifact_id}"
        assert result["download_url"] == f"/api/artifacts/{artifact_id}/download"

        # Verify WAV file exists locally under backend/artifacts/<conv_id>/
        saved_file = artifacts_root / conv_id / f"{artifact_id}.wav"
        assert saved_file.is_file()
        assert saved_file.read_bytes().startswith(b"RIFF")

        # Serve inline endpoint
        serve_res = await api_client.get(f"/api/artifacts/{artifact_id}")
        assert serve_res.status_code == 200
        assert serve_res.headers["content-type"].startswith("audio/wav")
        assert serve_res.content.startswith(b"RIFF")

        # Download attachment endpoint
        dl_res = await api_client.get(f"/api/artifacts/{artifact_id}/download")
        assert dl_res.status_code == 200
        assert "attachment" in dl_res.headers.get("content-disposition", "")
        assert ".wav" in dl_res.headers.get("content-disposition", "")
    finally:
        del_res = await api_client.delete(f"/api/conversations/{conv_id}")
        assert del_res.status_code == 204

    assert not (artifacts_root / conv_id).exists()


@pytest.mark.asyncio
async def test_text_to_audio_missing_api_key_returns_clear_error(
    monkeypatch: pytest.MonkeyPatch,
):
    no_key_settings = Settings(google_api_key=None, gemini_api_key=None)
    monkeypatch.setattr("app.agent.tools.audio.get_settings", lambda: no_key_settings)

    raw = await text_to_audio.ainvoke({"text": "Test speech"})
    parsed = json.loads(raw)
    assert "error" in parsed
    assert "GOOGLE_API_KEY" in parsed["error"]


@pytest.mark.asyncio
async def test_synthesize_genai_audio_uses_v1beta_api_version(monkeypatch: pytest.MonkeyPatch):
    from app.agent.tools.audio import _synthesize_genai_audio

    captured: dict[str, object] = {}

    class FakePart:
        def __init__(self):
            self.inline_data = type(
                "Inline", (), {"data": b"\x00\x00" * 100, "mime_type": "audio/L16;rate=24000"}
            )()

    class FakeResponse:
        candidates = [type("Cand", (), {"content": type("Cont", (), {"parts": [FakePart()]})()})()]

    class FakeModels:
        async def generate_content(self, *, model, contents, config):
            captured["model"] = model
            captured["contents"] = contents
            captured["config"] = config
            return FakeResponse()

    class FakeClient:
        def __init__(self, *, api_key, http_options):
            captured["api_key"] = api_key
            captured["api_version"] = http_options.api_version
            self.aio = type("Aio", (), {"models": FakeModels()})()

    monkeypatch.setattr("app.agent.tools.audio.genai.Client", FakeClient)

    data, mime = await _synthesize_genai_audio(
        text="Hello",
        voice="Kore",
        style="calmly",
        model="gemini-2.5-flash-preview-tts",
        api_key="test-key",
    )
    assert captured["api_version"] == "v1beta"
    assert captured["contents"] == "calmly: Hello"
    assert len(data) == 200
    assert mime == "audio/L16;rate=24000"
