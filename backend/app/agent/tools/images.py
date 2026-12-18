import base64
import json
import re
import uuid
from pathlib import Path
from typing import Any

import httpx
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool

from app.config import get_settings
from app.db.models import Artifact, Conversation
from app.db.session import AsyncSessionLocal

IMAGE_TIMEOUT_SECONDS = 120.0

MIME_TO_EXT: dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}


def _slugify_filename(prompt: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", prompt.lower()).strip("-")
    return (slug[:max_len].strip("-") or "generated-image")


async def _request_puter_image(
    *,
    prompt: str,
    quality: str | None,
    aspect_ratio: str | None,
) -> dict[str, Any]:
    settings = get_settings()
    endpoint = f"{settings.puter_service_url.rstrip('/')}/txt2img"
    payload: dict[str, Any] = {"prompt": prompt}
    if settings.puter_image_model:
        payload["model"] = settings.puter_image_model
    if quality and quality.strip():
        payload["quality"] = quality.strip()
    if aspect_ratio and aspect_ratio.strip():
        payload["aspect_ratio"] = aspect_ratio.strip()

    async with httpx.AsyncClient(timeout=IMAGE_TIMEOUT_SECONDS) as client:
        resp = await client.post(endpoint, json=payload)
        data = resp.json()
        if resp.status_code >= 400:
            raise RuntimeError(data.get("error") or f"Puter service HTTP {resp.status_code}")
        return data


@tool
async def generate_image(
    prompt: str,
    quality: str | None = None,
    aspect_ratio: str | None = None,
    config: RunnableConfig = None,  # type: ignore[assignment]
) -> str:
    """Generate an image from a text prompt using Puter.js and save it locally as an artifact.

    Returns JSON with `url`, `download_url`, `local_path`, and `markdown`.
    Include the returned `markdown` image link in your reply so the user sees the image inline.
    """
    cleaned_prompt = prompt.strip()
    if not cleaned_prompt:
        return json.dumps({"error": "Image prompt cannot be empty."})

    try:
        result = await _request_puter_image(
            prompt=cleaned_prompt,
            quality=quality,
            aspect_ratio=aspect_ratio,
        )
    except Exception as exc:
        return json.dumps({"error": f"Image generation failed: {exc}"})

    b64_data = result.get("data_base64")
    if not isinstance(b64_data, str) or not b64_data:
        return json.dumps({"error": "Puter service did not return image bytes."})

    try:
        image_bytes = base64.b64decode(b64_data)
    except Exception as exc:
        return json.dumps({"error": f"Invalid base64 image data: {exc}"})

    mime_type = str(result.get("mime_type") or "image/png").split(";")[0].strip().lower()
    ext = MIME_TO_EXT.get(mime_type, "png")
    used_model = str(result.get("model") or get_settings().puter_image_model)

    # Resolve conversation_id from LangGraph RunnableConfig thread_id
    conv_uuid: uuid.UUID | None = None
    raw_thread_id = (config or {}).get("configurable", {}).get("thread_id")
    if raw_thread_id:
        try:
            conv_uuid = uuid.UUID(str(raw_thread_id))
        except ValueError:
            conv_uuid = None

    artifact_id = uuid.uuid4()
    folder = str(conv_uuid) if conv_uuid is not None else "general"
    slug = _slugify_filename(cleaned_prompt)
    download_filename = f"{slug}-{str(artifact_id)[:8]}.{ext}"
    relative_path = f"{folder}/{artifact_id}.{ext}"

    settings = get_settings()
    target_path = (Path(settings.artifacts_dir) / relative_path).resolve()
    root_path = Path(settings.artifacts_dir).resolve()
    if root_path not in target_path.parents:
        return json.dumps({"error": "Invalid artifact storage path."})

    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_bytes(image_bytes)

    async with AsyncSessionLocal() as session:
        valid_conv_id: uuid.UUID | None = None
        if conv_uuid is not None:
            conv = await session.get(Conversation, conv_uuid)
            if conv is not None:
                valid_conv_id = conv.id

        artifact = Artifact(
            id=artifact_id,
            conversation_id=valid_conv_id,
            kind="image",
            filename=download_filename,
            relative_path=relative_path,
            mime_type=mime_type,
            size_bytes=len(image_bytes),
            prompt=cleaned_prompt,
            model=used_model,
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
            "size_bytes": len(image_bytes),
            "model": used_model,
            "prompt": cleaned_prompt,
            "url": url,
            "download_url": download_url,
            "markdown": f"![{cleaned_prompt[:80]}]({url})",
        }
    )


IMAGE_TOOLS: list[BaseTool] = [generate_image]
