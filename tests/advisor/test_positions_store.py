"""Plan 0118 phase 3: positions store round-trip and the `positions` MCP tool.

Done-when "round-trip test": a position upserted through the repository (over
the real migrations, 0014 included) reads back field for field; list order is
open first, then `opened_at` descending; close records status, time and exit;
an update keeps the lifecycle fields. The tool's `upsert` returns notional, the
implied liquidation and the consistency warnings.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any, cast

import anyio
import pytest
from mcp.server.fastmcp import FastMCP
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from market_analyser.advisor.models import (
    AccountSettings,
    CloseOnly,
    PositionInput,
    ReportedFigures,
    StructureMinusAtr,
)
from market_analyser.api.mcp_tools.positions import (
    PositionsInput,
    positions_response,
    register_positions,
)
from market_analyser.persistence.engine import apply_migrations, make_engine, make_session_factory
from market_analyser.persistence.repositories.positions import (
    AccountSettingsRepository,
    PositionNotFoundError,
    PositionsRepository,
)

T0 = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
T1 = datetime(2026, 6, 2, 12, 0, tzinfo=UTC)
T2 = datetime(2026, 6, 3, 12, 0, tzinfo=UTC)


@pytest.fixture
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = make_engine(":memory:")
    apply_migrations(engine)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def repo(session_factory: sessionmaker[Session]) -> PositionsRepository:
    return PositionsRepository(session_factory)


@pytest.fixture
def account(session_factory: sessionmaker[Session]) -> AccountSettingsRepository:
    return AccountSettingsRepository(session_factory)


def _input(**overrides: Any) -> PositionInput:
    fields: dict[str, Any] = {
        "symbol": "BTCUSDT",
        "venue": "binance_usdm",
        "side": "long",
        "entry": 60_000.0,
        "size": 0.05,
        "leverage": 10.0,
    }
    fields.update(overrides)
    return PositionInput.model_validate(fields)


class TestRepository:
    def test_round_trip_every_field(self, repo: PositionsRepository) -> None:
        given = _input(
            margin_mode="isolated",
            timeframe="1d",
            account_equity=10_000.0,
            risk_pct=1.5,
            invalidation=58_000.0,
            stop=57_500.0,
            stop_rule=CloseOnly(),
            targets=[64_000.0, 70_000.0],
            thesis="reclaim of the range low",
            opened_at=T0,
            source="screenshot",
            reported=ReportedFigures(notional=3_000.0, margin=300.0, liquidation=54_216.87),
        )
        stored = repo.upsert(given, now=T1)

        assert stored.id == 1
        assert stored.status == "open"
        assert stored.closed_at is None
        assert stored.exit_price is None
        assert stored.opened_at == T0
        assert stored.updated_at == T1
        read = repo.get(stored.id)
        assert read == stored
        assert read is not None
        assert read.model_dump(
            exclude={"id", "status", "closed_at", "exit_price", "updated_at"}
        ) == (given.model_dump(exclude={"id"}))

    def test_defaults_round_trip(self, repo: PositionsRepository) -> None:
        stored = repo.upsert(_input(), now=T1)
        assert stored.opened_at == T1  # no opened_at: the write time
        assert stored.stop_rule == StructureMinusAtr(k=1.0)
        assert stored.targets == []
        assert stored.reported is None
        assert stored.timeframe == "4h"
        assert repo.get(stored.id) == stored

    def test_get_unknown_is_none(self, repo: PositionsRepository) -> None:
        assert repo.get(99) is None

    def test_list_order_open_first_then_opened_at_desc(self, repo: PositionsRepository) -> None:
        a = repo.upsert(_input(opened_at=T1), now=T2)
        b = repo.upsert(_input(opened_at=T2), now=T2)
        c = repo.upsert(_input(opened_at=T0), now=T2)
        d = repo.upsert(_input(opened_at=T0), now=T2)  # same opened_at as c: id desc
        repo.close(b.id, now=T2, exit_price=None)

        assert [p.id for p in repo.list(status=None)] == [a.id, d.id, c.id, b.id]
        assert [p.id for p in repo.list()] == [a.id, d.id, c.id]
        assert [p.id for p in repo.list(status="closed")] == [b.id]

    def test_close(self, repo: PositionsRepository) -> None:
        stored = repo.upsert(_input(opened_at=T0), now=T0)
        closed = repo.close(stored.id, now=T2, exit_price=63_000.0)
        assert closed.status == "closed"
        assert closed.closed_at == T2
        assert closed.exit_price == 63_000.0
        assert closed.updated_at == T2
        assert repo.get(stored.id) == closed

    def test_close_rejects_unknown_id_and_bad_exit(self, repo: PositionsRepository) -> None:
        with pytest.raises(PositionNotFoundError, match="no position with id 7"):
            repo.close(7, now=T1, exit_price=None)
        stored = repo.upsert(_input(), now=T0)
        with pytest.raises(ValueError, match="exit_price must be > 0"):
            repo.close(stored.id, now=T1, exit_price=0.0)

    def test_update_keeps_status_and_opened_at(self, repo: PositionsRepository) -> None:
        stored = repo.upsert(_input(opened_at=T0), now=T0)
        repo.close(stored.id, now=T1, exit_price=62_000.0)

        updated = repo.upsert(_input(id=stored.id, entry=61_000.0, stop=59_000.0), now=T2)

        assert updated.id == stored.id
        assert updated.entry == 61_000.0
        assert updated.stop == 59_000.0
        assert updated.status == "closed"
        assert updated.closed_at == T1
        assert updated.exit_price == 62_000.0
        assert updated.opened_at == T0  # input had none: the stored one is kept
        assert updated.updated_at == T2
        assert len(repo.list(status=None)) == 1

    def test_update_with_opened_at_replaces_it(self, repo: PositionsRepository) -> None:
        stored = repo.upsert(_input(opened_at=T0), now=T0)
        assert repo.upsert(_input(id=stored.id, opened_at=T1), now=T2).opened_at == T1

    def test_update_unknown_id_raises(self, repo: PositionsRepository) -> None:
        with pytest.raises(PositionNotFoundError, match="no position with id 5"):
            repo.upsert(_input(id=5), now=T0)
        assert repo.list(status=None) == []

    def test_naive_now_rejected(self, repo: PositionsRepository) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            repo.upsert(_input(), now=datetime(2026, 1, 1))


class TestAccountSettings:
    def test_default_is_empty(self, account: AccountSettingsRepository) -> None:
        assert account.get() == AccountSettings()

    def test_set_then_get(self, account: AccountSettingsRepository) -> None:
        written = account.set(AccountSettings(account_equity=25_000.0, risk_pct=0.5), now=T1)
        expected = AccountSettings(account_equity=25_000.0, risk_pct=0.5, updated_at=T1)
        assert written == expected
        assert account.get() == expected

    def test_set_replaces_both_fields(self, account: AccountSettingsRepository) -> None:
        account.set(AccountSettings(account_equity=25_000.0, risk_pct=0.5), now=T1)
        account.set(AccountSettings(account_equity=30_000.0), now=T2)
        assert account.get() == AccountSettings(account_equity=30_000.0, updated_at=T2)


def _call(
    repo: PositionsRepository, account: AccountSettingsRepository, **params: Any
) -> dict[str, Any]:
    return positions_response(
        PositionsInput.model_validate(params),
        positions_repository=repo,
        account_repository=account,
        now=T1,
    )


class TestPositionsTool:
    def test_upsert_response(
        self, repo: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        body = _call(
            repo,
            account,
            action="upsert",
            position={
                "symbol": "BTCUSDT",
                "venue": "binance_usdm",
                "side": "long",
                "entry": 60_000.0,
                "size": 0.05,
                "leverage": 10.0,
                "source": "screenshot",
                "reported": {"notional": 3_300.0, "margin": 300.0},
            },
        )
        assert body["position"]["id"] == 1
        assert body["position"]["opened_at"] == "2026-06-02T12:00:00Z"
        assert body["position"]["source"] == "screenshot"
        assert body["notional"] == 3_000.0
        # LP = (300 - 3,000) / (0.05 x 0.004 - 0.05), bundled BTCUSDT tier 0.
        assert body["implied_liquidation"] == pytest.approx(2_700.0 / 0.0498, rel=1e-12)
        assert body["implied_liquidation_basis"] == "estimate (bundled tier table)"
        [warning] = body["consistency_warnings"]
        assert warning["field"] == "notional"
        assert warning["reported"] == 3_300.0
        assert warning["computed"] == 3_000.0

    def test_upsert_cross_has_no_implied_liquidation(
        self, repo: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        body = _call(
            repo,
            account,
            action="upsert",
            position={
                "symbol": "BTCUSDT",
                "venue": "binance_usdm",
                "side": "short",
                "entry": 60_000.0,
                "size": 0.05,
                "leverage": 5.0,
                "margin_mode": "cross",
            },
        )
        assert body["implied_liquidation"] is None
        assert body["implied_liquidation_basis"] is None
        assert body["consistency_warnings"] == []

    def test_list_get_close(
        self, repo: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        first = repo.upsert(_input(opened_at=T0), now=T0)
        second = repo.upsert(_input(opened_at=T1), now=T1)

        listed = _call(repo, account, action="list")
        assert [p["id"] for p in listed["positions"]] == [second.id, first.id]

        got = _call(repo, account, action="get", position_id=first.id)
        assert got == {"position": first.model_dump(mode="json")}

        closed = _call(repo, account, action="close", position_id=first.id, exit_price=65_000.0)
        assert closed["position"]["status"] == "closed"
        assert closed["position"]["exit_price"] == 65_000.0
        assert closed["position"]["closed_at"] == "2026-06-02T12:00:00Z"

        assert [p["id"] for p in _call(repo, account, action="list")["positions"]] == [second.id]
        assert [
            p["id"] for p in _call(repo, account, action="list", status="closed")["positions"]
        ] == [first.id]
        assert [
            p["id"] for p in _call(repo, account, action="list", status="all")["positions"]
        ] == [
            second.id,
            first.id,
        ]

    def test_get_unknown_raises(
        self, repo: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        with pytest.raises(PositionNotFoundError, match="no position with id 3"):
            _call(repo, account, action="get", position_id=3)

    def test_account_actions(
        self, repo: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        empty = {"account_equity": None, "risk_pct": None, "updated_at": None}
        assert _call(repo, account, action="get_account") == {"account": empty}
        written = _call(repo, account, action="set_account", account_equity=12_000.0, risk_pct=1.0)
        expected = {
            "account_equity": 12_000.0,
            "risk_pct": 1.0,
            "updated_at": "2026-06-02T12:00:00Z",
        }
        assert written == {"account": expected}
        assert _call(repo, account, action="get_account") == {"account": expected}

    @pytest.mark.parametrize(
        ("params", "message"),
        [
            ({"action": "upsert"}, "action='upsert' needs `position`"),
            ({"action": "get"}, "action='get' needs `position_id`"),
            ({"action": "close"}, "action='close' needs `position_id`"),
            ({"action": "delete"}, "action"),
        ],
    )
    def test_boundary_rejects(self, params: dict[str, Any], message: str) -> None:
        with pytest.raises(ValidationError, match=message):
            PositionsInput.model_validate(params)

    def test_registered_tool_upserts(
        self, repo: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        server = FastMCP(name="test", stateless_http=True, json_response=True)
        register_positions(server, positions_repository=repo, account_repository=account)
        arguments = {
            "params": {
                "action": "upsert",
                "position": {
                    "symbol": "ETHUSDT",
                    "venue": "bybit_uta",
                    "side": "short",
                    "entry": 3_000.0,
                    "size": 2.0,
                    "leverage": 5.0,
                },
            }
        }
        result = anyio.run(server.call_tool, "positions", arguments)
        _content, structured = cast("tuple[Any, dict[str, Any]]", result)
        assert structured["notional"] == 6_000.0
        # Bybit short, bundled ETHUSDT tier 0 (mmr 0.005): IM 1,200, MM 30,
        # LP = 3,000 + (1,200 - 30) / 2 = 3,585.
        assert structured["implied_liquidation"] == pytest.approx(3_585.0, rel=1e-12)
        stored = repo.get(structured["position"]["id"])
        assert stored is not None
        assert stored.symbol == "ETHUSDT"
        assert stored.venue == "bybit_uta"
