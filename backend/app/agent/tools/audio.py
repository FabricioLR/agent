import base64
import io
import json
import re
import uuid
import wave
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool

from app.config import get_settings
from app.db.models import Artifact, Conversation
from app.db.session import AsyncSessionLocal

DEFAULT_SAMPLE_RATE = 24000
DEFAULT_CHANNELS = 1
DEFAULT_SAMPLE_WIDTH = 2  # 16-bit signed linear PCM

RATE_RE = re.compile(r"rate=(\d+)", re.IGNORECASE)

PREBUILT_VOICES = (
    "Zephyr",
    "Puck",
    "Charon",
    "Kore",
    "Fenrir",
    "Leda",
    "Orus",
    "Aoede",
    "Callirrhoe",
    "Autonoe",
    "Enceladus",
    "Iapetus",
    "Umbriel",
    "Algieba",
    "Despina",
    "Erinome",
    "Algenib",
    "Rasalgethi",
    "Laomedeia",
    "Achernar",
    "Alnilam",
    "Schedar",
    "Gacrux",
    "Pulcherrima",
    "Achird",
    "Zubenelgenubi",
    "Vindemiatrix",
    "Sadachbia",
    "Sadaltager",
    "Sulafat",
)


def _slugify_filename(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].strip("-") or "generated-audio"


def _parse_sample_rate(mime_type: str | None) -> int:
    if not mime_type:
        return DEFAULT_SAMPLE_RATE
    match = RATE_RE.search(mime_type)
    if not match:
        return DEFAULT_SAMPLE_RATE
    try:
        rate = int(match.group(1))
        return rate if 8000 <= rate <= 96000 else DEFAULT_SAMPLE_RATE
    except ValueError:
        return DEFAULT_SAMPLE_RATE


def pcm_to_wav(
    pcm_bytes: bytes,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = DEFAULT_CHANNELS,
    sample_width: int = DEFAULT_SAMPLE_WIDTH,
) -> tuple[bytes, float]:
    """Wrap raw linear PCM bytes into a standard browser-playable WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(sample_width)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_bytes)
    frame_bytes = channels * sample_width
    duration = round(len(pcm_bytes) / (sample_rate * frame_bytes), 2) if frame_bytes else 0.0
    return buf.getvalue(), duration


def normalize_audio_payload(
    raw_bytes: bytes,
    raw_mime_type: str | None,
) -> tuple[bytes, str, str, float | None]:
    """Return (file_bytes, mime_type, file_ext, duration_seconds)."""
    mime = (raw_mime_type or "").lower()

    if raw_bytes.startswith(b"RIFF") and b"WAVE" in raw_bytes[:16]:
        duration: float | None = None
        try:
            with wave.open(io.BytesIO(raw_bytes), "rb") as wav_in:
                rate = wav_in.getframerate()
                if rate:
                    duration = round(wav_in.getnframes() / rate, 2)
        except wave.Error:
            duration = None
        return raw_bytes, "audio/wav", "wav", duration

    if (
        raw_bytes.startswith(b"ID3")
        or mime.startswith("audio/mpeg")
        or mime.startswith("audio/mp3")
    ):
        return raw_bytes, "audio/mpeg", "mp3", None

    if raw_bytes.startswith(b"OggS") or mime.startswith("audio/ogg"):
        return raw_bytes, "audio/ogg", "ogg", None

    # Default for Gemini TTS: 24kHz 16-bit mono linear PCM (audio/L16;codec=pcm;rate=24000)
    sample_rate = _parse_sample_rate(raw_mime_type)
    wav_bytes, duration = pcm_to_wav(raw_bytes, sample_rate=sample_rate)
    return wav_bytes, "audio/wav", "wav", duration


async def _synthesize_genai_audio(
    *,
    text: str,
    voice: str,
    style: str | None,
    model: str,
    api_key: str,
) -> tuple[bytes, str | None]:
    contents = [
        {
            "role": "user",
            "parts": [
                {
                    "text": text,
                    **(
                        {"speech_metadata": {"style": style.strip()}}
                        if style and style.strip()
                        else {}
                    ),
                }
            ],
        }
    ]
    client = genai.Client(
        api_key=api_key,
        vertexai=True
    )
    gen_config = types.GenerateContentConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
            )
        ),
    )

    response = await client.aio.models.generate_content(
        model=model,
        contents=contents,
        config=gen_config,
    )

    candidates: list[Any] = getattr(response, "candidates", None) or []
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            inline_data = getattr(part, "inline_data", None)
            if inline_data is None:
                continue
            data = getattr(inline_data, "data", None)
            mime_type = getattr(inline_data, "mime_type", None)
            if isinstance(data, bytes) and data:
                return data, mime_type
            if isinstance(data, str) and data:
                return base64.b64decode(data), mime_type

    raise RuntimeError("Google GenAI did not return audio data in its response.")


@tool
async def text_to_audio(
    text: str,
    voice: str | None = None,
    style: str | None = None,
    model: str | None = None,
    config: RunnableConfig = None,  # type: ignore[assignment]
) -> str:
    """Convert text to spoken audio using the Google GenAI TTS API and save it locally as WAV.

    Args:
        text: The text to speak aloud.
        voice: Optional prebuilt Gemini voice name (e.g. Kore, Puck, Charon, Fenrir, Aoede, Zephyr).
        style: Optional natural-language delivery instruction (e.g. 'cheerfully', 'calm narrator').
        model: Optional GenAI TTS model override (defaults to GENAI_TTS_MODEL).

    Returns JSON with `url`, `download_url`, `local_path`, `voice`, and `duration_seconds`.
    The web UI automatically renders an inline audio player for this tool output.
    """
    cleaned_text = text.strip()
    if not cleaned_text:
        return json.dumps({"error": "Text for speech synthesis cannot be empty."})

    settings = get_settings()
    api_key = (settings.google_api_key or settings.gemini_api_key or "").strip()
    if not api_key:
        return json.dumps(
            {
                "error": (
                    "GOOGLE_API_KEY (or GEMINI_API_KEY) is not set. "
                    "Add it to .env to use Google GenAI text-to-audio."
                )
            }
        )

    used_model = (model or settings.genai_tts_model or "gemini-2.5-flash-preview-tts").strip()
    used_voice = (voice or settings.genai_tts_voice or "Kore").strip()

    try:
        raw_audio, raw_mime = await _synthesize_genai_audio(
            text=cleaned_text,
            voice=used_voice,
            style=style,
            model=used_model,
            api_key=api_key,
        )
    except Exception as exc:
        return json.dumps({"error": f"Text-to-audio generation failed: {exc}"})

    audio_bytes, mime_type, ext, duration_seconds = normalize_audio_payload(raw_audio, raw_mime)

    conv_uuid: uuid.UUID | None = None
    raw_thread_id = (config or {}).get("configurable", {}).get("thread_id")
    if raw_thread_id:
        try:
            conv_uuid = uuid.UUID(str(raw_thread_id))
        except ValueError:
            conv_uuid = None

    artifact_id = uuid.uuid4()
    folder = str(conv_uuid) if conv_uuid is not None else "general"
    slug = _slugify_filename(cleaned_text)
    download_filename = f"{slug}-{str(artifact_id)[:8]}.{ext}"
    relative_path = f"{folder}/{artifact_id}.{ext}"

    target_path = (Path(settings.artifacts_dir) / relative_path).resolve()
    root_path = Path(settings.artifacts_dir).resolve()
    if root_path not in target_path.parents:
        return json.dumps({"error": "Invalid artifact storage path."})

    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_bytes(audio_bytes)

    async with AsyncSessionLocal() as session:
        valid_conv_id: uuid.UUID | None = None
        if conv_uuid is not None:
            conv = await session.get(Conversation, conv_uuid)
            if conv is not None:
                valid_conv_id = conv.id

        artifact = Artifact(
            id=artifact_id,
            conversation_id=valid_conv_id,
            kind="audio",
            filename=download_filename,
            relative_path=relative_path,
            mime_type=mime_type,
            size_bytes=len(audio_bytes),
            prompt=cleaned_text,
            model=f"{used_model} ({used_voice})",
        )
        session.add(artifact)
        await session.commit()

    url = f"/api/artifacts/{artifact_id}"
    download_url = f"/api/artifacts/{artifact_id}/download"
    return json.dumps(
        {
            "artifact_id": str(artifact_id),
            "conversation_id": str(conv_uuid) if conv_uuid else None,
            "filename": download_filename,
            "local_path": f"artifacts/{relative_path}",
            "mime_type": mime_type,
            "size_bytes": len(audio_bytes),
            "duration_seconds": duration_seconds,
            "voice": used_voice,
            "model": used_model,
            "text": cleaned_text,
            "url": url,
            "download_url": download_url,
        }
    )


AUDIO_TOOLS: list[BaseTool] = [text_to_audio]
