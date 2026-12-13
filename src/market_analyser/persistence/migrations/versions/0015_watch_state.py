"""watches.state — Plan 0118 phase 7.

A JSON evaluator memory per watch for the alert kinds a single bool cannot hold
(level-cross band side and last fire, broken pivots, position and funding zones).
NULL until the first evaluation.

Revision ID: 0015_watch_state
Revises: 0014_positions
Create Date: 2026-12-13
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0015_watch_state"
down_revision: str | None = "0014_positions"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    with op.batch_alter_table("watches") as batch:
        batch.add_column(sa.Column("state", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("watches") as batch:
        batch.drop_column("state")
