import logging
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi import Path as PathParam
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import error_responses
from app.config import Settings, get_settings
from app.db.models import Artifact
from app.db.session import get_db

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/artifacts", tags=["artifacts"])

ArtifactIdPath = Annotated[
    uuid.UUID,
    PathParam(description="Unique UUID of the artifact."),
]

BINARY_FILE_RESPONSES = {
    "image/*": {"schema": {"type": "string", "format": "binary"}},
    "audio/*": {"schema": {"type": "string", "format": "binary"}},
    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
}


class ArtifactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID = Field(description="Unique UUID of the artifact.")
    conversation_id: uuid.UUID | None = Field(
        description=(
            "UUID of the conversation that generated this artifact, if associated with one."
        ),
    )
    kind: str = Field(
        description="Artifact media category (e.g., `image`, `audio`).",
        examples=["image"],
    )
    filename: str = Field(
        description="Original or generated filename used for downloads.",
        examples=["sunset.png"],
    )
    relative_path: str = Field(
        description="Path of the artifact relative to the configured `ARTIFACTS_DIR` root.",
        examples=["550e8400-e29b-41d4-a716-446655440000/sunset.png"],
    )
    mime_type: str = Field(
        description="MIME type served in the `Content-Type` header.",
        examples=["image/png"],
    )
    size_bytes: int = Field(
        description="File size in bytes.",
        examples=[245120],
    )
    prompt: str | None = Field(
        description="Prompt or text input used to generate the artifact, if applicable.",
        examples=["A minimalist mountain landscape at sunrise"],
    )
    model: str | None = Field(
        description="Model identifier used to produce the artifact.",
        examples=["gpt-image-1-mini"],
    )
    url: str = Field(
        description="Relative API URL to render the artifact inline.",
        examples=["/api/artifacts/550e8400-e29b-41d4-a716-446655440000"],
    )
    download_url: str = Field(
        description="Relative API URL to download the artifact as an attachment.",
        examples=["/api/artifacts/550e8400-e29b-41d4-a716-446655440000/download"],
    )
    created_at: datetime = Field(description="UTC timestamp when the artifact was created.")


def _to_out(artifact: Artifact) -> ArtifactOut:
    return ArtifactOut(
        id=artifact.id,
        conversation_id=artifact.conversation_id,
        kind=artifact.kind,
        filename=artifact.filename,
        relative_path=artifact.relative_path,
        mime_type=artifact.mime_type,
        size_bytes=artifact.size_bytes,
        prompt=artifact.prompt,
        model=artifact.model,
        url=f"/api/artifacts/{artifact.id}",
        download_url=f"/api/artifacts/{artifact.id}/download",
        created_at=artifact.created_at,
    )


def resolve_artifact_path(artifacts_dir: str, relative_path: str) -> Path:
    root = Path(artifacts_dir).resolve()
    target = (root / relative_path).resolve()
    if root != target and root not in target.parents:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid artifact path")
    return target


def cleanup_conversation_artifacts(artifacts_dir: str, conversation_id: uuid.UUID) -> None:
    root = Path(artifacts_dir).resolve()
    conv_dir = (root / str(conversation_id)).resolve()
    if root in conv_dir.parents and conv_dir.exists() and conv_dir.is_dir():
        try:
            shutil.rmtree(conv_dir)
        except OSError as exc:
            logger.warning("Failed to remove artifacts dir %s: %s", conv_dir, exc)


@router.get(
    "",
    response_model=list[ArtifactOut],
    summary="List artifacts",
    description=(
        "Returns generated artifact metadata ordered newest first, optionally filtered "
        "by conversation."
    ),
)
async def list_artifacts(
    conversation_id: uuid.UUID | None = Query(
        default=None,
        description="Filter artifacts belonging to a specific conversation UUID.",
    ),
    limit: int = Query(
        default=50,
        ge=1,
        le=200,
        description="Maximum number of artifacts to return (1–200).",
    ),
    db: AsyncSession = Depends(get_db),
) -> list[ArtifactOut]:
    stmt = select(Artifact)
    if conversation_id is not None:
        stmt = stmt.where(Artifact.conversation_id == conversation_id)
    stmt = stmt.order_by(Artifact.created_at.desc()).limit(limit)
    rows = list((await db.execute(stmt)).scalars().all())
    return [_to_out(row) for row in rows]


@router.get(
    "/{artifact_id}",
    response_class=FileResponse,
    summary="Serve artifact inline",
    description=(
        "Streams the raw binary content of an artifact with its stored MIME type and "
        "`Cache-Control: public, max-age=31536000, immutable` for inline rendering in the browser."
    ),
    responses={
        200: {
            "description": "Raw artifact file bytes served inline.",
            "content": BINARY_FILE_RESPONSES,
        },
        **error_responses(
            bad_request="Invalid artifact path",
            not_found="Artifact not found or file missing on disk",
        ),
    },
)
async def get_artifact_file(
    artifact_id: ArtifactIdPath,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    artifact = await db.get(Artifact, artifact_id)
    if artifact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")

    path = resolve_artifact_path(settings.artifacts_dir, artifact.relative_path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Artifact file missing on disk"
        )

    return FileResponse(
        path=path,
        media_type=artifact.mime_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get(
    "/{artifact_id}/download",
    response_class=FileResponse,
    summary="Download artifact as attachment",
    description=(
        "Streams the raw binary content of an artifact with a `Content-Disposition: attachment` "
        "header using the artifact's filename."
    ),
    responses={
        200: {
            "description": "Raw artifact file bytes served as a downloadable attachment.",
            "content": BINARY_FILE_RESPONSES,
        },
        **error_responses(
            bad_request="Invalid artifact path",
            not_found="Artifact not found or file missing on disk",
        ),
    },
)
async def download_artifact_file(
    artifact_id: ArtifactIdPath,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    artifact = await db.get(Artifact, artifact_id)
    if artifact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")

    path = resolve_artifact_path(settings.artifacts_dir, artifact.relative_path)
    if not path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Artifact file missing on disk"
        )

    return FileResponse(
        path=path,
        media_type=artifact.mime_type,
        filename=artifact.filename,
    )


@router.delete(
    "/{artifact_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an artifact",
    description="Deletes the artifact database record and removes its file from disk if present.",
    responses=error_responses(
        bad_request="Invalid artifact path",
        not_found="Artifact not found",
    ),
)
async def delete_artifact(
    artifact_id: ArtifactIdPath,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> None:
    artifact = await db.get(Artifact, artifact_id)
    if artifact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")

    path = resolve_artifact_path(settings.artifacts_dir, artifact.relative_path)
    await db.delete(artifact)
    await db.commit()

    if path.is_file():
        try:
            path.unlink()
        except OSError as exc:
            logger.warning("Failed to delete artifact file %s: %s", path, exc)
