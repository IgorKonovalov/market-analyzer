"""Plan 0118 phase 4: the `position_risk` MCP tool.

Done-when claims pinned here: `position_risk` for a stored BTC long returns warm
(memoised bars) in under a second; the call publishes `chart.annotations` with a
`long_position` box carrying stop, target, invalidation and liquidation (the chart
side of "the chart shows entry/stop/targets/liquidation"); `publish=false`
publishes nothing; a failed tier fetch falls back to the bundled table with a note.

No network: a stub provider serves the BTCUSDT 1d fixture (and its 1w resample),
the tier sources are absent or fed by a fake HTTP client, the DB is in-memory.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import anyio
import pytest
from mcp.server.fastmcp import FastMCP
from sqlalchemy.orm import Session, sessionmaker

from market_analyser.advisor.liquidation import bundled_tiers, isolated_liquidation_price
from market_analyser.advisor.models import PositionInput
from market_analyser.advisor.risk import assess_position
from market_analyser.api.mcp_tools.position_risk import (
    BarsMemo,
    PositionRiskInput,
    TierSources,
    position_risk_response,
    register_position_risk,
)
from market_analyser.data._http import ResilientHttpClient, ResilientHttpError
from market_analyser.data.adapters.bybit_risk_limits import BybitRiskLimitsAdapter
from market_analyser.data.metric_series import MetricPoint
from market_analyser.data.provider import MarketDataProvider
from market_analyser.data.resample import resample_ohlcv
from market_analyser.data.types import Bar
from market_analyser.events import EventBus
from market_analyser.events.bus import Envelope
from market_analyser.persistence.engine import apply_migrations, make_engine, make_session_factory
from market_analyser.persistence.repositories.metric_points import MetricPointsRepository
from market_analyser.persistence.repositories.positions import (
    AccountSettingsRepository,
    PositionsRepository,
)

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "btcusdt_1d.json"
OPENED_AT = datetime(2026, 3, 1, tzinfo=UTC)
NOW = datetime(2026, 6, 13, 12, tzinfo=UTC)
DAILY = [Bar(**row) for row in json.loads(FIXTURE.read_text())]
WEEKLY = resample_ohlcv(DAILY, "1w")


class _StubProvider:
    """Serves the fixture for 1d and its resample for 1w; counts reads."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def get_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        as_of: datetime | None = None,
    ) -> Sequence[Bar]:
        self.calls.append((symbol, timeframe))
        return {"1d": DAILY, "1w": WEEKLY}.get(timeframe, [])


class _FailingHttp:
    def get(self, url: str, **kwargs: Any) -> Any:
        raise ResilientHttpError(
            source_name="bybit-risk-limits", last_response=None, last_exception=None, attempts=1
        )


@pytest.fixture
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = make_engine(":memory:")
    apply_migrations(engine)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def positions(session_factory: sessionmaker[Session]) -> PositionsRepository:
    return PositionsRepository(session_factory)


@pytest.fixture
def account(session_factory: sessionmaker[Session]) -> AccountSettingsRepository:
    return AccountSettingsRepository(session_factory)


@pytest.fixture
def metrics(session_factory: sessionmaker[Session]) -> MetricPointsRepository:
    return MetricPointsRepository(session_factory)


def _long(**overrides: Any) -> PositionInput:
    fields: dict[str, Any] = {
        "symbol": "BTCUSDT",
        "venue": "binance_usdm",
        "side": "long",
        "entry": 72_000.0,
        "size": 0.1,
        "leverage": 10.0,
        "timeframe": "1d",
        "targets": [80_000.0, 85_000.0],
        "thesis": "range reclaim",
        "opened_at": OPENED_AT,
    }
    fields.update(overrides)
    return PositionInput.model_validate(fields)


def _drain(sub: Any) -> list[Envelope]:
    items: list[Envelope] = []
    while True:
        try:
            items.append(sub.queue.get_nowait())
        except asyncio.QueueEmpty:
            return items


def _server(
    provider: _StubProvider,
    bus: EventBus,
    positions: PositionsRepository,
    account: AccountSettingsRepository,
    *,
    tier_sources: TierSources | None = None,
) -> FastMCP:
    server = FastMCP(name="test", stateless_http=True, json_response=True)
    register_position_risk(
        server,
        provider=cast(MarketDataProvider, provider),
        event_bus=bus,
        positions_repository=positions,
        account_repository=account,
        metric_points_repository=None,
        tier_sources=tier_sources or TierSources(),
    )
    return server


def _call(server: FastMCP, params: dict[str, Any]) -> dict[str, Any]:
    result = anyio.run(server.call_tool, "position_risk", {"params": params})
    _content, structured = cast("tuple[Any, dict[str, Any]]", result)
    return structured


class TestResponseBody:
    def test_stored_position_equals_pure_assessment(
        self, positions: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        stored = positions.upsert(_long(), now=NOW)
        risk, used = position_risk_response(
            PositionRiskInput(position_id=stored.id),
            provider=cast(MarketDataProvider, _StubProvider()),
            positions_repository=positions,
            account_repository=account,
            metric_points_repository=None,
            tier_sources=TierSources(),
            now=NOW,
        )
        expected = assess_position(
            stored,
            position_id=stored.id,
            opened_at=OPENED_AT,
            bars=DAILY,
            htf_bars=WEEKLY,
            htf_timeframe="1w",
            account=account.get(),
            tiers=bundled_tiers("binance_usdm", "BTCUSDT"),
            tier_source="bundled",
            funding=None,
        )
        assert used == stored
        assert risk == expected
        assert risk.position_id == stored.id
        assert risk.htf_timeframe == "1w"

    def test_unknown_id_raises(
        self, positions: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        with pytest.raises(ValueError, match="no position with id 42"):
            position_risk_response(
                PositionRiskInput(position_id=42),
                provider=cast(MarketDataProvider, _StubProvider()),
                positions_repository=positions,
                account_repository=account,
                metric_points_repository=None,
                tier_sources=TierSources(),
                now=NOW,
            )

    def test_needs_exactly_one_source(self) -> None:
        with pytest.raises(ValueError, match="exactly one of position_id or position"):
            PositionRiskInput()
        with pytest.raises(ValueError, match="exactly one of position_id or position"):
            PositionRiskInput(position_id=1, position=_long())

    def test_tier_fetch_failure_falls_back_to_bundled(
        self, positions: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        bybit = BybitRiskLimitsAdapter(http_client=cast(ResilientHttpClient, _FailingHttp()))
        risk, _ = position_risk_response(
            PositionRiskInput(position=_long(venue="bybit_uta")),
            provider=cast(MarketDataProvider, _StubProvider()),
            positions_repository=positions,
            account_repository=account,
            metric_points_repository=None,
            tier_sources=TierSources(bybit=bybit),
            now=NOW,
        )
        [note] = risk.notes
        assert note.startswith("tier table fetch failed (bybit risk limits for BTCUSDT:")
        assert note.endswith("); bundled table used")
        assert (risk.liquidation.tier_source, risk.liquidation.basis) == ("bundled", "estimate")
        # Bybit bundled tier 0 (mmr 0.005): IM 720, MM 36, LP = 72,000 - 684 / 0.1.
        assert risk.liquidation.price == pytest.approx(65_160.0, rel=1e-12)

    def test_binance_without_read_key_notes_the_estimate(
        self, positions: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        from market_analyser.data.adapters.binance_leverage_brackets import (
            BinanceLeverageBracketsAdapter,
        )

        risk, _ = position_risk_response(
            PositionRiskInput(position=_long()),
            provider=cast(MarketDataProvider, _StubProvider()),
            positions_repository=positions,
            account_repository=account,
            metric_points_repository=None,
            tier_sources=TierSources(binance=BinanceLeverageBracketsAdapter(lambda: None)),
            now=NOW,
        )
        assert risk.notes == ["no Binance read key: bundled tier table, liquidation is an estimate"]
        assert risk.liquidation.basis == "estimate"

    def test_funding_from_the_metric_store(
        self,
        positions: PositionsRepository,
        account: AccountSettingsRepository,
        metrics: MetricPointsRepository,
    ) -> None:
        latest = int(datetime(2026, 6, 13, 8, tzinfo=UTC).timestamp())
        series = "binance.funding_rate.BTCUSDT"
        metrics.upsert_points(
            [
                MetricPoint(series_id=series, ts=latest - 8 * 3600, value=0.0002),
                MetricPoint(series_id=series, ts=latest, value=0.0001),
            ]
        )
        risk, _ = position_risk_response(
            PositionRiskInput(position=_long()),
            provider=cast(MarketDataProvider, _StubProvider()),
            positions_repository=positions,
            account_repository=account,
            metric_points_repository=metrics,
            tier_sources=TierSources(),
            now=NOW,
        )
        funding = risk.funding
        assert funding is not None
        assert funding.series_id == series
        assert funding.rate == 0.0001
        assert funding.interval_hours == 8.0
        assert funding.as_of == datetime(2026, 6, 13, 8, tzinfo=UTC)
        assert funding.cost_per_day == pytest.approx(0.0003 * 7_200.0, rel=1e-12)
        assert funding.note is None


class TestRegisteredTool:
    def test_publishes_long_position_box(
        self, positions: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        stored = positions.upsert(_long(), now=NOW)
        bus = EventBus()
        sub = bus.subscribe()
        server = _server(_StubProvider(), bus, positions, account)

        body = _call(server, {"position_id": stored.id})

        assert body["chart_annotations_published"] is True
        risk = body["risk"]
        [envelope] = _drain(sub)
        assert envelope.type == "chart.annotations"
        assert envelope.payload["symbol"] == "BTCUSDT"
        [drawing] = envelope.payload["drawings"]
        assert drawing["kind"] == "long_position"
        assert drawing["id"] == f"position-{stored.id}"
        assert drawing["provenance"] == "agent"
        assert [(p["ts"], p["price"]) for p in drawing["points"]] == [
            ("2026-03-01T00:00:00Z", 72_000.0)
        ]
        assert drawing["stop"] == risk["stop"]
        assert drawing["target"] == 80_000.0
        assert drawing["targets"] == [85_000.0]
        assert drawing["invalidation"] == risk["invalidation"] == 70_983.0
        liquidation = isolated_liquidation_price(
            venue="binance_usdm",
            side="long",
            entry=72_000.0,
            size=0.1,
            leverage=10.0,
            tiers=bundled_tiers("binance_usdm", "BTCUSDT"),
        )
        assert drawing["liquidation"] == risk["liquidation"]["price"] == liquidation
        assert drawing["rationale"] == "range reclaim"
        assert drawing["basis"] == f"position_risk {stored.id}"

    def test_inline_what_if(
        self, positions: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        bus = EventBus()
        sub = bus.subscribe()
        server = _server(_StubProvider(), bus, positions, account)
        what_if = _long(side="short", entry=68_000.0, targets=[60_000.0]).model_dump(mode="json")

        body = _call(server, {"position": what_if})

        assert body["risk"]["position_id"] is None
        assert body["risk"]["side"] == "short"
        assert positions.list(status=None) == []  # a what-if is not stored
        [envelope] = _drain(sub)
        [drawing] = envelope.payload["drawings"]
        assert drawing["kind"] == "short_position"
        assert drawing["id"] == "position-what-if"
        assert drawing["target"] == 60_000.0

    def test_publish_false_publishes_nothing(
        self, positions: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        stored = positions.upsert(_long(), now=NOW)
        bus = EventBus()
        sub = bus.subscribe()
        server = _server(_StubProvider(), bus, positions, account)

        body = _call(server, {"position_id": stored.id, "publish": False})

        assert body["chart_annotations_published"] is False
        assert body["risk"]["position_id"] == stored.id
        assert _drain(sub) == []

    def test_no_stop_draws_hlines(
        self, positions: PositionsRepository, account: AccountSettingsRepository
    ) -> None:
        # A long at 60,000 has no level below it: no stop, so no box.
        bus = EventBus()
        sub = bus.subscribe()
        server = _server(_StubProvider(), bus, positions, account)
        what_if = _long(entry=60_000.0, targets=[66_000.0]).model_dump(mode="json")

        _call(server, {"position": what_if})

        [envelope] = _drain(sub)
        drawings = envelope.payload["drawings"]
        assert [d["kind"] for d in drawings] == ["hline"] * 3
        assert [d["id"] for d in drawings] == [
            "position-what-if-entry",
            "position-what-if-liquidation",
            "position-what-if-target-0",
        ]


def test_warm_call_under_one_second(
    positions: PositionsRepository, account: AccountSettingsRepository
) -> None:
    stored = positions.upsert(_long(), now=NOW)
    provider = _StubProvider()
    memo = BarsMemo()

    def run() -> None:
        position_risk_response(
            PositionRiskInput(position_id=stored.id, publish=False),
            provider=cast(MarketDataProvider, provider),
            positions_repository=positions,
            account_repository=account,
            metric_points_repository=None,
            tier_sources=TierSources(),
            now=NOW,
            bars_memo=memo,
        )

    run()
    started = time.perf_counter()
    run()
    elapsed = time.perf_counter() - started

    assert sorted(provider.calls) == [("BTCUSDT", "1d"), ("BTCUSDT", "1w")]  # warm: memo hit
    assert elapsed < 1.0


def test_bars_memo_expires_after_ttl() -> None:
    clock = [0.0]
    provider = _StubProvider()
    memo = BarsMemo(ttl_seconds=60.0, monotonic=lambda: clock[0])
    p = cast(MarketDataProvider, provider)
    memo.read(p, "BTCUSDT", "1d", NOW)
    clock[0] = 59.9
    assert memo.read(p, "BTCUSDT", "1d", NOW) == DAILY
    assert len(provider.calls) == 1
    clock[0] = 60.0
    memo.read(p, "BTCUSDT", "1d", NOW)
    assert len(provider.calls) == 2
