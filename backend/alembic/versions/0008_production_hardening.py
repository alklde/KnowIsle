"""production hardening: security, governance, sync, multimodal

Revision ID: 0008_production_hardening
Revises: 0007_embed_widget
Create Date: 2026-12-07
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008_production_hardening"
down_revision = "0007_embed_widget"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("token_version", sa.Integer(), nullable=False, server_default="0")
        )

    with op.batch_alter_table("api_keys") as batch:
        batch.add_column(
            sa.Column("scopes", sa.JSON(), nullable=False, server_default=sa.text("'[]'"))
        )
        batch.add_column(sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("workspaces") as batch:
        batch.add_column(
            sa.Column("max_documents", sa.Integer(), nullable=False, server_default="1000")
        )
        batch.add_column(
            sa.Column("max_storage_mb", sa.Integer(), nullable=False, server_default="10240")
        )
        batch.add_column(
            sa.Column("retention_days", sa.Integer(), nullable=False, server_default="0")
        )

    with op.batch_alter_table("documents") as batch:
        batch.add_column(
            sa.Column("source_config", sa.JSON(), nullable=False, server_default=sa.text("'{}'"))
        )
        batch.add_column(
            sa.Column("sync_enabled", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(
            sa.Column(
                "sync_interval_minutes", sa.Integer(), nullable=False, server_default="0"
            )
        )
        batch.add_column(sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_index("ix_documents_next_sync_at", ["next_sync_at"])

    with op.batch_alter_table("messages") as batch:
        batch.add_column(
            sa.Column("images", sa.JSON(), nullable=False, server_default=sa.text("'[]'"))
        )

    with op.batch_alter_table("jobs") as batch:
        batch.add_column(sa.Column("dedupe_key", sa.String(160), nullable=True))
        batch.add_column(
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3")
        )
        batch.add_column(sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_index("ix_jobs_dedupe_key", ["dedupe_key"], unique=True)

    op.create_table(
        "chat_uploads",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE")),
        sa.Column("filename", sa.String(512), nullable=False, server_default=""),
        sa.Column("mime", sa.String(128), nullable=False, server_default=""),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_uploads_user_id", "chat_uploads", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_chat_uploads_user_id", table_name="chat_uploads")
    op.drop_table("chat_uploads")

    with op.batch_alter_table("jobs") as batch:
        batch.drop_index("ix_jobs_dedupe_key")
        batch.drop_column("finished_at")
        batch.drop_column("next_retry_at")
        batch.drop_column("max_attempts")
        batch.drop_column("attempts")
        batch.drop_column("dedupe_key")

    with op.batch_alter_table("messages") as batch:
        batch.drop_column("images")

    with op.batch_alter_table("documents") as batch:
        batch.drop_index("ix_documents_next_sync_at")
        batch.drop_column("last_synced_at")
        batch.drop_column("next_sync_at")
        batch.drop_column("sync_interval_minutes")
        batch.drop_column("sync_enabled")
        batch.drop_column("source_config")

    with op.batch_alter_table("workspaces") as batch:
        batch.drop_column("retention_days")
        batch.drop_column("max_storage_mb")
        batch.drop_column("max_documents")

    with op.batch_alter_table("api_keys") as batch:
        batch.drop_column("expires_at")
        batch.drop_column("scopes")

    with op.batch_alter_table("users") as batch:
        batch.drop_column("token_version")
