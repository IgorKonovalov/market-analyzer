"""`MarketDataProvider` Protocol — the only data-layer contract downstream code imports.

Per ADR-0007, every method takes an `as_of: datetime | None` argument. Live-mode
callers pass `None`; a fixed `as_of` makes the cache the sole source of truth, the
anti-lookahead seam declared at this level.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from market_analyser.data.types import Bar, MarketSentimentSample, Quote, SymbolInfo


@runtime_checkable
class MarketDataProvider(Protocol):
    """Stable downstream contract for market data. See ADR-0007."""

    def get_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        as_of: datetime | None = None,
    ) -> Sequence[Bar]: ...

    def get_quote(
        self,
        symbol: str,
        as_of: datetime | None = None,
    ) -> Quote: ...

    def search_symbols(
        self,
        query: str,
        as_of: datetime | None = None,
    ) -> Sequence[SymbolInfo]: ...

    def get_market_sentiment(
        self,
        market: Literal["crypto"],
        window: str = "current",
        as_of: datetime | None = None,
    ) -> MarketSentimentSample: ...
