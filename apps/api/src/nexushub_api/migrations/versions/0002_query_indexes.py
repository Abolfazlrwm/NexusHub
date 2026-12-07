"""Indexes for run history, run analytics and transcript replay.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06

- ``runs(created_at)``: global run listing order and ``/v1/stats?since=``
- ``runs(agent_id, created_at)``: per-agent run history pages
- ``runs(status)``: status filters and the per-status counts in stats
- ``messages(session_id, created_at, id)``: transcript replay and paging
  in their exact ``ORDER BY`` (the old single-column index forced a sort)

Index creation only — no table rewrite, no data change, fully reversible.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Alembic reads these module attributes; declaring them makes that explicit.
__all__ = ["branch_labels", "depends_on", "down_revision", "downgrade", "revision", "upgrade"]


def upgrade() -> None:
    op.create_index("ix_runs_created_at", "runs", ["created_at"], unique=False)
    op.create_index("ix_runs_agent_id_created_at", "runs", ["agent_id", "created_at"])
    op.create_index("ix_runs_status", "runs", ["status"], unique=False)
    op.create_index(
        "ix_messages_session_id_created_at_id", "messages", ["session_id", "created_at", "id"]
    )


def downgrade() -> None:
    op.drop_index("ix_messages_session_id_created_at_id", table_name="messages")
    op.drop_index("ix_runs_status", table_name="runs")
    op.drop_index("ix_runs_agent_id_created_at", table_name="runs")
    op.drop_index("ix_runs_created_at", table_name="runs")
