"""Plan 0118 phase 5: `get_ohlcv` labels Coinbase-synthesised bars.

Coinbase serves 15m/1h/1d natively and the provider resamples 4h (from 1h) and
1w/1mo (from 1d) on read; Binance serves every timeframe natively. The tool's
`source_resampled` is true only for a page of Coinbase 4h/1w/1mo bars. The
resampled bars here come from `resample_ohlcv` itself, so the label is read off
bars the real derive-on-read path would produce.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest

from market_analyser.api.backfill_response import GetOhlcvResponse
from market_analyser.api.mcp_tools.get_ohlcv import _get_ohlcv_response
from market_analyser.data.resample import resample_ohlcv
from market_analyser.data.types import Bar

_T0 = datetime(2026, 1, 5, tzinfo=UTC)  # a Monday, so 1w buckets start on it
_STEP = {"15m": timedelta(minutes=15), "1h": timedelta(hours=1), "1d": timedelta(days=1)}


def _native(source: str, timeframe: str, n: int) -> list[Bar]:
    return [
        Bar(
            symbol="BTC-USD" if source == "coinbase" else "BTCUSDT",
            timeframe=timeframe,
            event_ts=_T0 + _STEP[timeframe] * i,
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.0,
            volume=1.0,
            source=source,
        )
        for i in range(n)
    ]


class _ListProvider:
    """A coverage-less provider (no coordinator path) returning fixed bars."""

    def __init__(self, bars: Sequence[Bar]) -> None:
        self._bars = list(bars)

    def get_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        as_of: datetime | None = None,
    ) -> Sequence[Bar]:
        return list(self._bars)


def _call(bars: Sequence[Bar], timeframe: str) -> GetOhlcvResponse:
    return asyncio.run(
        _get_ohlcv_response(
            provider=_ListProvider(bars),  # type: ignore[arg-type]
            coordinator=None,
            symbol="BTC-USD",
            timeframe=timeframe,
            start=_T0,
            end=_T0 + timedelta(days=120),
            backfill_async=False,
        )
    )


@pytest.mark.parametrize(
    ("timeframe", "base", "base_count"),
    [("4h", "1h", 48), ("1w", "1d", 28), ("1mo", "1d", 90)],
)
def test_coinbase_resampled_timeframes_are_labelled(
    timeframe: str, base: str, base_count: int
) -> None:
    bars = resample_ohlcv(_native("coinbase", base, base_count), target=timeframe)
    assert {b.source for b in bars} == {"coinbase"}

    response = _call(bars, timeframe)

    assert response.source_resampled is True
    assert response.returned == len(bars)


@pytest.mark.parametrize("timeframe", ["15m", "1h", "1d"])
def test_coinbase_native_timeframes_are_not_labelled(timeframe: str) -> None:
    response = _call(_native("coinbase", timeframe, 10), timeframe)

    assert response.source_resampled is False


@pytest.mark.parametrize(
    ("timeframe", "base"),
    [("15m", "15m"), ("1h", "1h"), ("1d", "1d"), ("4h", "1h"), ("1w", "1d"), ("1mo", "1d")],
)
def test_binance_bars_are_never_labelled(timeframe: str, base: str) -> None:
    """Binance serves every timeframe natively: even a 4h/1w/1mo page is its own."""
    native = _native("binance", base, 60)
    bars = native if timeframe == base else resample_ohlcv(native, target=timeframe)

    response = _call(bars, timeframe)

    assert response.source_resampled is False


def test_empty_page_is_not_labelled() -> None:
    response = _call([], "4h")

    assert response.source_resampled is False
    assert response.returned == 0
