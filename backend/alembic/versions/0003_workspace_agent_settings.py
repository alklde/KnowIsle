"""add workspace agent settings

Revision ID: 0003_workspace_agent_settings
Revises: 0002_agent_run_mode
Create Date: 2026-12-04

"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_workspace_agent_settings"
down_revision = "0002_agent_run_mode"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.add_column(
            sa.Column(
                "agent_supervisor_model", sa.String(length=128), nullable=False, server_default=""
            )
        )
        batch.add_column(
            sa.Column(
                "agent_worker_model", sa.String(length=128), nullable=False, server_default=""
            )
        )
        batch.add_column(
            sa.Column("agent_max_rounds", sa.Integer(), nullable=False, server_default="4")
        )
        batch.add_column(
            sa.Column("agent_max_steps", sa.Integer(), nullable=False, server_default="4")
        )
        batch.add_column(
            sa.Column(
                "agent_web_enabled", sa.Boolean(), nullable=False, server_default=sa.true()
            )
        )
        batch.add_column(
            sa.Column(
                "agent_review_enabled", sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.drop_column("agent_review_enabled")
        batch.drop_column("agent_web_enabled")
        batch.drop_column("agent_max_steps")
        batch.drop_column("agent_max_rounds")
        batch.drop_column("agent_worker_model")
        batch.drop_column("agent_supervisor_model")
