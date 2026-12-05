"""embed widget

Revision ID: 0007_embed_widget
Revises: 0006_agent_flows
Create Date: 2026-12-04
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_embed_widget"
down_revision = "0006_agent_flows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.add_column(
            sa.Column("embed_enabled", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(
            sa.Column("embed_key_hash", sa.String(128), nullable=False, server_default="")
        )
        batch.add_column(
            sa.Column("embed_key_hint", sa.String(16), nullable=False, server_default="")
        )


def downgrade() -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.drop_column("embed_key_hint")
        batch.drop_column("embed_key_hash")
        batch.drop_column("embed_enabled")
