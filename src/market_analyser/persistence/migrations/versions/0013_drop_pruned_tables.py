"""Drop the tables of the pruned pillars — Plan 0118 phase 1 (ADR-0109).

DeFi (`defi_tx`, `defi_position_watches`, `defi_position_alerts`), the advisor
track record (`advice_ledger`), backtests (`backtest_runs`), the event-calendar
listings baseline (`listing_snapshots`) and the DeFi price snapshots
(`price_snapshots`). Also deletes stored `strategy_signal` watches, whose kind no
longer exists; their alerts go with them through the `ON DELETE CASCADE` foreign
key, deleted explicitly here because SQLite enforces it only with
`PRAGMA foreign_keys=ON`.

Irreversible: `downgrade` raises, because the dropped rows cannot be restored.

Revision ID: 0013_drop_pruned_tables
Revises: 0012_listing_snapshots
Create Date: 2026-12-13
"""

from __future__ import annotations

from alembic import op

revision: str = "0013_drop_pruned_tables"
down_revision: str | None = "0012_listing_snapshots"
branch_labels: str | None = None
depends_on: str | None = None

_DROPPED_TABLES = (
    "defi_position_alerts",
    "defi_position_watches",
    "defi_tx",
    "advice_ledger",
    "backtest_runs",
    "listing_snapshots",
    "price_snapshots",
)


def upgrade() -> None:
    op.execute(
        "DELETE FROM alerts WHERE watch_id IN "
        "(SELECT id FROM watches WHERE kind = 'strategy_signal')"
    )
    op.execute("DELETE FROM watches WHERE kind = 'strategy_signal'")
    for table in _DROPPED_TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")


def downgrade() -> None:
    raise NotImplementedError("0013 drops pruned tables and their rows; not reversible")
