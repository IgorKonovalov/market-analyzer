"""Plan 0118 phase 5: `evidence_tier` on the context payloads.

Tiers (research notes 4): funding / open interest 1, MVRV 2, prediction-market
odds 3, Fear & Greed / BTC dominance / total market cap 4. Every registered
metric series carries one, and each context payload surfaces it: the derivatives
snapshot (1), the BTC cycle snapshot (a per-input map, since it mixes tiers),
`crypto_fear_greed` (4), `get_metric_series` (per series) and both Polymarket
tools (3, on success and on error).
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import anyio
import pytest
from mcp.server.fastmcp import FastMCP
from sqlalchemy.orm import Session, sessionmaker

from market_analyser.api.mcp_tools.crypto_fear_greed import register_crypto_fear_greed
from market_analyser.api.mcp_tools.cycle_snapshot import _build_snapshot as build_cycle_snapshot
from market_analyser.api.mcp_tools.derivatives_snapshot import (
    _build_snapshot as build_derivatives_snapshot,
)
from market_analyser.api.mcp_tools.metric_series import _get_metric_series_response
from market_analyser.api.mcp_tools.prediction_markets import register_prediction_market_tools
from market_analyser.data.errors import UpstreamUnavailableError
from market_analyser.data.metric_series import (
    SERIES_REGISTRY,
    MetricPoint,
    evidence_tier,
    registered_series,
)
from market_analyser.data.types import Bar, MarketSentimentSample, Quote, SymbolInfo
from market_analyser.persistence.engine import (
    apply_migrations,
    make_engine,
    make_session_factory,
)
from market_analyser.persistence.repositories.metric_points import MetricPointsRepository

_NOW = datetime(2026, 12, 13, tzinfo=UTC)

_EXPECTED_TIERS = {
    "binance.funding_rate.BTCUSDT": 1,
    "binance.funding_rate.ETHUSDT": 1,
    "binance.open_interest.BTCUSDT": 1,
    "binance.open_interest.ETHUSDT": 1,
    "coinmetrics.btc.mvrv": 2,
    "fng.value": 4,
    "coingecko.btc_dominance": 4,
    "coingecko.total_mcap_usd": 4,
}


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = make_engine(tmp_path / "metrics.sqlite")
    apply_migrations(engine)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def store(session_factory: sessionmaker[Session]) -> MetricPointsRepository:
    return MetricPointsRepository(session_factory)


class _StubProvider:
    """No bars; a fixed Fear & Greed sample."""

    def get_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        as_of: datetime | None = None,
    ) -> Sequence[Bar]:
        return []

    def get_quote(self, symbol: str, as_of: datetime | None = None) -> Quote:
        raise NotImplementedError

    def search_symbols(self, query: str, as_of: datetime | None = None) -> Sequence[SymbolInfo]:
        raise NotImplementedError

    def get_market_sentiment(
        self,
        market: Literal["crypto"],
        window: str = "current",
        as_of: datetime | None = None,
    ) -> MarketSentimentSample:
        return MarketSentimentSample(
            market="crypto",
            value=55,
            classification="Greed",
            published_at=_NOW,
            source="alternative.me-fng",
        )


def _structured(server: FastMCP, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The tool's structured (JSON) result, called in-process."""
    result: Any = anyio.run(server.call_tool, tool, arguments)
    structured: dict[str, Any] = result[1]
    return structured


def test_every_registered_series_has_its_tier() -> None:
    assert {sid: SERIES_REGISTRY[sid].evidence_tier for sid in registered_series()} == (
        _EXPECTED_TIERS
    )
    assert {sid: evidence_tier(sid) for sid in registered_series()} == _EXPECTED_TIERS


def test_derivatives_snapshot_is_tier_one(store: MetricPointsRepository) -> None:
    snapshot = build_derivatives_snapshot(store, "BTCUSDT", _NOW)

    assert snapshot.evidence_tier == 1
    assert snapshot.model_dump(mode="json")["evidence_tier"] == 1


def test_cycle_snapshot_carries_a_tier_per_input(store: MetricPointsRepository) -> None:
    snapshot = build_cycle_snapshot(_StubProvider(), store, _NOW)

    assert snapshot.evidence_tiers == {"mvrv": 2, "fng": 4, "btc_dominance": 4}


@pytest.mark.parametrize(
    ("series_id", "tier"),
    sorted(_EXPECTED_TIERS.items()),
)
def test_get_metric_series_carries_the_series_tier(
    store: MetricPointsRepository, series_id: str, tier: int
) -> None:
    store.upsert_points([MetricPoint(series_id=series_id, ts=1_700_000_000, value=1.0)])

    response = _get_metric_series_response(
        store=store, series_id=series_id, start=0, end=None, offset=0, max_points=None
    )

    assert response.evidence_tier == tier
    assert response.returned == 1


def test_crypto_fear_greed_is_tier_four() -> None:
    server = FastMCP(name="test", stateless_http=True, json_response=True)
    register_crypto_fear_greed(server, provider=_StubProvider())

    structured = _structured(server, "crypto_fear_greed", {"params": {}})

    assert structured["evidence_tier"] == 4
    assert structured["value"] == 55


class _PredictionSource:
    def __init__(self, *, fail: bool) -> None:
        self._fail = fail

    def search_markets(self, query: str, *, limit: int = 20) -> Sequence[Any]:
        if self._fail:
            raise UpstreamUnavailableError("polymarket down")
        return []

    def fetch_market(self, market_id: str) -> Any:
        raise UpstreamUnavailableError("polymarket down")


@pytest.mark.parametrize("fail", [False, True], ids=["ok", "error"])
def test_prediction_market_payloads_are_tier_three(fail: bool) -> None:
    server = FastMCP(name="test", stateless_http=True, json_response=True)
    register_prediction_market_tools(
        server,
        prediction_market_sources={"polymarket": _PredictionSource(fail=fail)},
    )

    search = _structured(server, "search_prediction_markets", {"params": {"query": "bitcoin"}})
    odds = _structured(server, "prediction_market_odds", {"params": {"market_id": "1"}})

    assert search["evidence_tier"] == 3
    assert search["error"] == ("upstream_unavailable" if fail else None)
    assert odds["evidence_tier"] == 3
    assert odds["error"] == "upstream_unavailable"
