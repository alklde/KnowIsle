"""agent flows

Revision ID: 0006_agent_flows
Revises: 0005_memories
Create Date: 2026-12-04
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_agent_flows"
down_revision = "0005_memories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("flow_id", sa.String(36), nullable=True))
    op.create_table(
        "agent_flows",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("nodes", sa.JSON(), nullable=False),
        sa.Column("edges", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_agent_flows_workspace_id", "agent_flows", ["workspace_id"])
    op.create_index("ix_agent_flows_created_by", "agent_flows", ["created_by"])


def downgrade() -> None:
    op.drop_index("ix_agent_flows_created_by", table_name="agent_flows")
    op.drop_index("ix_agent_flows_workspace_id", table_name="agent_flows")
    op.drop_table("agent_flows")
    op.drop_column("agent_runs", "flow_id")
