"""Plan 0001 phase 2 done-when: the MarketDataProvider Protocol surface.

These tests are the "forgotten stub" tripwire from ADR-0007: every Protocol
method is reachable and `get_ohlcv` works. Every method has its own
positive-coverage suite (`search_symbols` and `get_quote` in the Binance /
Coinbase routing and quote suites, `get_market_sentiment` in the crypto F&G
suite), so this module only pins protocol conformance and the `get_ohlcv`
happy path through the membership-routed exchange adapter.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from market_analyser.data.adapters.binance_klines import BinanceKlinesAdapter
from market_analyser.data.default_provider import DefaultMarketDataProvider
from market_analyser.data.provider import MarketDataProvider
from market_analyser.data.types import Bar


class _FakeBinance(BinanceKlinesAdapter):
    """Knows exactly one symbol and serves one canned daily bar for it; no wire."""

    def is_known_symbol(self, symbol: str) -> bool:
        return symbol == "BTCUSDT"

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        *,
        now: datetime | None = None,
    ) -> list[Bar]:
        return [
            Bar(
                symbol=symbol,
                timeframe=timeframe,
                event_ts=datetime(2026, 4, 15, tzinfo=UTC),
                open=100.0,
                high=102.0,
                low=99.0,
                close=101.0,
                volume=1_000_000.0,
                source="binance",
            ),
        ]


def test_default_provider_satisfies_protocol() -> None:
    provider = DefaultMarketDataProvider(binance=_FakeBinance())
    assert isinstance(provider, MarketDataProvider)


def test_get_ohlcv_is_implemented() -> None:
    provider = DefaultMarketDataProvider(binance=_FakeBinance())
    bars: Sequence[Bar] = provider.get_ohlcv(
        "BTCUSDT",
        "1d",
        datetime(2026, 4, 1, tzinfo=UTC),
        datetime(2026, 5, 1, tzinfo=UTC),
    )
    assert len(bars) == 1
    assert bars[0].symbol == "BTCUSDT"
    assert bars[0].source == "binance"
