"""Add memories (with pgvector) and background_jobs tables.

Revision ID: 0004_memories_and_jobs
Revises: 0003_notes_tasks_reminders
Create Date: 2026-12-16
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op
from app.config import get_settings

revision: str = "0004_memories_and_jobs"
down_revision: str | None = "0003_notes_tasks_reminders"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    dims = get_settings().embedding_dimensions

    op.create_table(
        "memories",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("category", sa.String(length=48), nullable=False, server_default="fact"),
        sa.Column("key", sa.String(length=120), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("importance", sa.SmallInteger(), nullable=False, server_default="3"),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="auto"),
        sa.Column(
            "source_conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("embedding", Vector(dims), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("ix_memories_category", "memories", ["category"])
    op.create_index("ix_memories_key", "memories", ["key"])
    op.create_index("ix_memories_source", "memories", ["source"])
    op.create_index("ix_memories_updated_at", "memories", ["updated_at"])

    if dims <= 2000:
        op.execute(
            "CREATE INDEX ix_memories_embedding_hnsw "
            "ON memories USING hnsw (embedding vector_cosine_ops)"
        )

    op.create_table(
        "background_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("job_type", sa.String(length=64), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column(
            "run_after",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_background_jobs_job_type", "background_jobs", ["job_type"])
    op.create_index("ix_background_jobs_status", "background_jobs", ["status"])
    op.create_index("ix_background_jobs_run_after", "background_jobs", ["run_after"])


def downgrade() -> None:
    op.drop_index("ix_background_jobs_run_after", table_name="background_jobs")
    op.drop_index("ix_background_jobs_status", table_name="background_jobs")
    op.drop_index("ix_background_jobs_job_type", table_name="background_jobs")
    op.drop_table("background_jobs")

    op.execute("DROP INDEX IF EXISTS ix_memories_embedding_hnsw")
    op.drop_index("ix_memories_updated_at", table_name="memories")
    op.drop_index("ix_memories_source", table_name="memories")
    op.drop_index("ix_memories_key", table_name="memories")
    op.drop_index("ix_memories_category", table_name="memories")
    op.drop_table("memories")
