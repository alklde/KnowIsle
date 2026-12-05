"""add workspace retrieval tuning

Revision ID: 0004_workspace_retrieval_tuning
Revises: 0003_workspace_agent_settings
Create Date: 2026-12-04

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_workspace_retrieval_tuning"
down_revision = "0003_workspace_agent_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.add_column(
            sa.Column(
                "hybrid_dense_weight",
                sa.Float(),
                nullable=False,
                server_default="0.7",
            )
        )
        batch.add_column(
            sa.Column(
                "hybrid_keyword_weight",
                sa.Float(),
                nullable=False,
                server_default="0.3",
            )
        )
        batch.add_column(
            sa.Column(
                "rerank_candidates", sa.Integer(), nullable=False, server_default="20"
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.drop_column("rerank_candidates")
        batch.drop_column("hybrid_keyword_weight")
        batch.drop_column("hybrid_dense_weight")
