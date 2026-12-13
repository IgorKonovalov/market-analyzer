"""Plan 0001 phase 3: migration up-and-down round-trip test.

A broken migration locks users out of their data (per ADR-0006). Every
migration must reverse cleanly — this is the test that catches "I forgot to
implement `downgrade()`". The one deliberate exception is 0013 (Plan 0118): it
drops the pruned pillars' tables and its `downgrade` raises. So the head-relative
round trips stop at 0013, and the pre-prune steps are round-tripped below
`_PRE_PRUNE_HEAD`, the last revision before it.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, inspect

from market_analyser.data.types import Bar
from market_analyser.persistence.engine import (
    MIGRATIONS_PACKAGE,
    make_engine,
    make_session_factory,
)
from market_analyser.persistence.repository import BarRepository

# The last revision before the irreversible 0013 prune; pre-prune downgrades are
# round-tripped against this ceiling instead of `head`.
_PRE_PRUNE_HEAD = "0012_listing_snapshots"
_PRUNE_REVISION = "0013_drop_pruned_tables"


def _alembic_config(engine: Engine) -> AlembicConfig:
    config = AlembicConfig()
    config.set_main_option("script_location", MIGRATIONS_PACKAGE)
    config.set_main_option("sqlalchemy.url", str(engine.url))
    return config


def test_migration_upgrades_and_downgrades_cleanly() -> None:
    """The pre-prune chain round-trips to `base`; 0013 and later are pinned below."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, _PRE_PRUNE_HEAD)
        inspector = inspect(engine)
        assert "bars" in inspector.get_table_names()

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "base")
        inspector = inspect(engine)
        assert "bars" not in inspector.get_table_names()
    finally:
        engine.dispose()


def test_head_schema_is_the_pruned_table_set() -> None:
    """Plan 0118: head carries the surviving tables plus `positions` /
    `account_settings` (0014); 0013 dropped every pruned pillar's table."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        assert set(inspect(engine).get_table_names()) == {
            "alembic_version",
            "bars",
            "annotations",
            "metric_points",
            "watches",
            "alerts",
            "positions",
            "account_settings",
        }
    finally:
        engine.dispose()


def test_post_prune_migrations_are_reversible_down_to_the_prune() -> None:
    """`upgrade head -> downgrade 0013 -> upgrade head` removes and restores what
    0014 (`positions`, `account_settings`) and 0015 (`watches.state`) add, and
    leaves the schema identical to the first upgrade."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)

        def snapshot() -> dict[str, set[str]]:
            insp = inspect(engine)
            return {t: {c["name"] for c in insp.get_columns(t)} for t in insp.get_table_names()}

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        head_first = snapshot()
        assert "state" in head_first["watches"]

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, _PRUNE_REVISION)
        expected_after_down = {t: set(cols) for t, cols in head_first.items()}
        expected_after_down["watches"] = expected_after_down["watches"] - {"state"}
        del expected_after_down["positions"]
        del expected_after_down["account_settings"]
        assert snapshot() == expected_after_down

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        assert snapshot() == head_first
    finally:
        engine.dispose()


def test_prune_migration_refuses_to_downgrade() -> None:
    """0013 drops the pruned tables and their rows; its `downgrade` raises rather
    than recreate empty tables."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, _PRUNE_REVISION)

        with (
            pytest.raises(NotImplementedError, match="not reversible"),
            engine.begin() as connection,
        ):
            config.attributes["connection"] = connection
            command.downgrade(config, _PRE_PRUNE_HEAD)
    finally:
        engine.dispose()


def test_bars_table_has_expected_columns_after_upgrade() -> None:
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        inspector = inspect(engine)
        columns = {c["name"] for c in inspector.get_columns("bars")}
        assert columns == {
            "symbol",
            "timeframe",
            "event_ts",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "source",
            "ingested_at",
        }
    finally:
        engine.dispose()


def test_upgrade_from_bars_only_to_head_adds_annotations_without_disturbing_bars() -> None:
    """A DB that already has `bars` (Plan 0001 phase 3 schema) upgrades cleanly
    to head (Plan 0006 phase 2) — annotations land, bars survive."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0001_bars_table")
        inspector = inspect(engine)
        assert "bars" in inspector.get_table_names()
        assert "annotations" not in inspector.get_table_names()

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        inspector = inspect(engine)
        assert "bars" in inspector.get_table_names()
        assert "annotations" in inspector.get_table_names()
    finally:
        engine.dispose()


def test_annotations_table_has_expected_columns_and_index_after_upgrade() -> None:
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        inspector = inspect(engine)
        columns = {c["name"] for c in inspector.get_columns("annotations")}
        assert columns == {
            "id",
            "symbol",
            "timeframe",
            "event_ts",
            "kind",
            "label",
            "agent_id",
            "created_at",
        }
        index_names = {idx["name"] for idx in inspector.get_indexes("annotations")}
        assert "ix_annotations_symbol_timeframe_event_ts" in index_names
    finally:
        engine.dispose()


def test_metric_points_table_has_expected_columns_and_pk_after_upgrade() -> None:
    """Plan 0055 phase 1: `metric_points` lands at head with the ADR-0051 shape —
    (series_id, ts, value) and a composite (series_id, ts) primary key."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        inspector = inspect(engine)
        assert "metric_points" in inspector.get_table_names()
        columns = {c["name"] for c in inspector.get_columns("metric_points")}
        assert columns == {"series_id", "ts", "value"}
        pk = inspector.get_pk_constraint("metric_points")
        assert pk["constrained_columns"] == ["series_id", "ts"]
    finally:
        engine.dispose()


def test_watches_and_alerts_tables_have_expected_columns_after_upgrade() -> None:
    """Plan 0060 phase 1: `watches` + `alerts` land at head with the ADR-0055
    shape — including `last_state` (the persisted edge-detector memory) and the
    two alert-history indexes."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        inspector = inspect(engine)
        assert "watches" in inspector.get_table_names()
        assert "alerts" in inspector.get_table_names()
        watch_columns = {c["name"] for c in inspector.get_columns("watches")}
        assert watch_columns == {
            "id",
            "symbol",
            "timeframe",
            "kind",
            "params",
            "interval_seconds",
            "enabled",
            "last_state",
            "created_at",
            "note",  # Plan 0110 phase 1 (0010_watch_note)
            "state",  # Plan 0118 phase 7 (0015_watch_state)
        }
        alert_columns = {c["name"] for c in inspector.get_columns("alerts")}
        assert alert_columns == {"id", "watch_id", "fired_at", "payload"}
        index_names = {idx["name"] for idx in inspector.get_indexes("alerts")}
        assert {"ix_alerts_watch_id", "ix_alerts_fired_at"} <= index_names
    finally:
        engine.dispose()


def test_watches_alerts_migration_is_reversible_single_step() -> None:
    """`upgrade 0012 -> downgrade 0004 -> upgrade 0012` removes and restores
    `watches`/`alerts` without disturbing the rest of the schema. (The target
    is the revision *below* 0005, not `-1`: Plan 0035 moved the chain's head
    past 0005, so a head-relative step no longer lands on this migration. The
    ceiling is the pre-prune head: 0013 cannot be stepped down through.)"""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)

        def snapshot() -> dict[str, set[str]]:
            insp = inspect(engine)
            return {
                table: {c["name"] for c in insp.get_columns(table)}
                for table in insp.get_table_names()
            }

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, _PRE_PRUNE_HEAD)
        head_first = snapshot()
        assert "watches" in head_first
        assert "alerts" in head_first

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0004_metric_points")
        after_down = snapshot()
        assert "watches" not in after_down
        assert "alerts" not in after_down
        assert "metric_points" in after_down  # other tables survive

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, _PRE_PRUNE_HEAD)
        head_second = snapshot()
        assert head_first == head_second
    finally:
        engine.dispose()


def _seed_bar(symbol: str, source: str, *, day: int = 5) -> Bar:
    return Bar(
        symbol=symbol,
        timeframe="1d",
        event_ts=datetime(2026, 1, day, tzinfo=UTC),
        open=100.0,
        high=102.0,
        low=99.0,
        close=101.0,
        volume=1_000.0,
        source=source,
    )


def test_purge_migration_deletes_only_orphaned_yahoo_crypto_bars() -> None:
    """Plan 0081 phase 2: upgrading through 0009 deletes the Yahoo-sourced crypto
    -USD rows (now Coinbase-routed) and leaves everything else — Yahoo equities,
    Binance pairs, and already-Coinbase-sourced -USD rows — intact."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)
        # Stop just before the purge, seed the bars, then run the purge.
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0008_advice_ledger")

        repo = BarRepository(make_session_factory(engine))
        repo.upsert_bars(
            [
                _seed_bar("BTC-USD", "yahoo"),  # orphaned crypto -USD -> purged
                _seed_bar("ETH-USD", "yahoo"),  # orphaned crypto -USD -> purged
                _seed_bar("AAPL", "yahoo"),  # equity, no -USD -> kept
                _seed_bar("SPY", "yahoo"),  # index ETF, no -USD -> kept
                _seed_bar("BTCUSDT", "binance"),  # Binance pair -> kept
                _seed_bar("SOL-USD", "coinbase", day=6),  # already Coinbase -> kept
            ]
        )

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

        window_start = datetime(2026, 1, 1, tzinfo=UTC)
        window_end = datetime(2026, 2, 1, tzinfo=UTC)

        def sources(symbol: str) -> list[str]:
            return [b.source for b in repo.get_bars(symbol, "1d", window_start, window_end)]

        # Purged: the orphaned Yahoo crypto -USD rows are gone.
        assert sources("BTC-USD") == []
        assert sources("ETH-USD") == []
        # Kept: equities/indices (no -USD), Binance, and Coinbase -USD survive.
        assert sources("AAPL") == ["yahoo"]
        assert sources("SPY") == ["yahoo"]
        assert sources("BTCUSDT") == ["binance"]
        assert sources("SOL-USD") == ["coinbase"]  # source='coinbase' not matched by the purge
    finally:
        engine.dispose()


def test_purge_migration_downgrade_leaves_schema_identical() -> None:
    """0009 is a one-way DATA purge, not a schema change — its `downgrade` is a
    documented no-op. Descending from the pre-prune head (0012; 0013 cannot be
    stepped down through) to 0008 also passes through 0012 (which
    drops the Plan 0113 `listing_snapshots` table), 0011 (which drops the two Plan
    0099 position-watch tables), and 0010 (which drops `watches.note`), so the
    expected post-downgrade schema is head minus those; the 0009 step itself must
    change nothing."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)

        def snapshot() -> dict[str, set[str]]:
            insp = inspect(engine)
            return {t: {c["name"] for c in insp.get_columns(t)} for t in insp.get_table_names()}

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, _PRE_PRUNE_HEAD)
        head_first = snapshot()

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0008_advice_ledger")
        expected_after_down = {t: set(cols) for t, cols in head_first.items()}
        expected_after_down["watches"] = expected_after_down["watches"] - {"note"}
        del expected_after_down["defi_position_watches"]
        del expected_after_down["defi_position_alerts"]
        del expected_after_down["listing_snapshots"]
        # Only 0012's/0011's tables and 0010's column gone; 0009 was a no-op.
        assert snapshot() == expected_after_down

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, _PRE_PRUNE_HEAD)
        assert snapshot() == head_first
    finally:
        engine.dispose()


def test_watch_note_migration_is_reversible_single_step() -> None:
    """`upgrade 0012 -> downgrade 0009 -> upgrade 0012` drops and restores only
    `watches.note` (Plan 0110 phase 1) — the rest of the schema is untouched. The
    ceiling is the pre-prune head: 0013 cannot be stepped down through."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)

        def watch_columns() -> set[str]:
            return {c["name"] for c in inspect(engine).get_columns("watches")}

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, _PRE_PRUNE_HEAD)
        at_head = watch_columns()
        assert "note" in at_head

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0009_purge_orphaned_yahoo_crypto_bars")
        assert watch_columns() == at_head - {"note"}

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, _PRE_PRUNE_HEAD)
        assert watch_columns() == at_head
    finally:
        engine.dispose()


def test_metric_points_migration_is_reversible_single_step() -> None:
    """`upgrade 0012 -> downgrade below 0004 -> upgrade 0012` removes and
    restores `metric_points` without disturbing the rest of the schema (the
    ceiling is the pre-prune head: 0013 cannot be stepped down through). The
    downgrade targets the explicit pre-metric_points revision because Plan 0060
    extended the chain past 0004, so `-1` no longer lands there (the same
    adjustment the backtest_runs test needed when Plan 0055 extended the
    chain)."""
    engine = make_engine(":memory:")
    try:
        config = _alembic_config(engine)

        def snapshot() -> dict[str, set[str]]:
            insp = inspect(engine)
            return {
                table: {c["name"] for c in insp.get_columns(table)}
                for table in insp.get_table_names()
            }

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, _PRE_PRUNE_HEAD)
        head_first = snapshot()
        assert "metric_points" in head_first

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.downgrade(config, "0003_create_backtest_runs")
        after_down = snapshot()
        assert "metric_points" not in after_down
        assert "backtest_runs" in after_down  # other tables survive

        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, _PRE_PRUNE_HEAD)
        head_second = snapshot()
        assert head_first == head_second
    finally:
        engine.dispose()
