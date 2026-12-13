"""Per-capability data-source contracts — the producer-side mirror of ADR-0007.

The *consumer* side of the data layer has a single stable Protocol
(`MarketDataProvider`, `provider.py`); this module is its *producer* counterpart.
Each adapter implements one or more of these narrow, `@runtime_checkable`
Protocols, so a new source has a shape to conform to — the type checker enforces
the contract before runtime — instead of inventing its own method name (ADR-0031).

`get_market_sentiment(market=...)` is typed against `MarketSentimentSource`: the
provider's selector registry holds that Protocol, so adding a market is one
registry entry, not a dispatch-body edit.

Adapters are stateful wired objects (they hold an
HTTP client, proxy config, TTLs), so there is deliberately no auto-discovery
package walk — registration stays explicit in the composition root. The seam this
module adds is the *typed contract*, not auto-wiring.

`OhlcvSource` covers only the raw gap fetch the provider delegates to; the
cache / gap / `as_of` anti-lookahead orchestration legitimately lives in the
provider (ADR-0007), so it is absent here.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Protocol, runtime_checkable

from market_analyser.data.metric_series import MetricPoint
from market_analyser.data.types import (
    Bar,
    MarketSentimentSample,
    PredictionMarket,
    Quote,
    SymbolInfo,
)

# How old a cached exchange symbol list (Binance exchangeInfo, Coinbase /products)
# may get before routing refetches it; a new listing then routes within a week.
SYMBOL_LIST_MAX_AGE = timedelta(days=7)


@runtime_checkable
class OhlcvSource(Protocol):
    """A source of raw OHLCV bars for a `[start, end]` window. No `as_of`: the
    provider owns the anti-lookahead orchestration and delegates only the fetch.

    `now` is the provider's recency reference (its `_now`/`as_of` seam), passed so
    the source classifies an empty upstream response by window recency rather than
    by reading the wall clock itself (ADR-0033): an empty *leading-edge* window is
    an unknown symbol, an empty *historical* window is a legitimate end-of-history.
    Defaulted so a caller without a reference keeps the conservative leading-edge
    reading; the provider always supplies it."""

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        *,
        now: datetime | None = None,
    ) -> Sequence[Bar]: ...


@runtime_checkable
class SymbolSearchSource(Protocol):
    """A source that resolves a free-text query to chartable symbols."""

    def search(self, query: str) -> Sequence[SymbolInfo]: ...


@runtime_checkable
class QuoteSource(Protocol):
    """A source of live single-symbol quotes."""

    def get_quote(self, symbol: str) -> Quote: ...


@runtime_checkable
class MarketSentimentSource(Protocol):
    """A whole-market sentiment source (e.g. crypto Fear & Greed), selected by
    the `market` key of `get_market_sentiment`. Members of the provider's
    market-sentiment registry."""

    def fetch_current(self) -> MarketSentimentSample: ...


@runtime_checkable
class PredictionMarketSource(Protocol):
    """A read-only source of prediction-market odds (Plan 0040 / ADR-0041): markets
    whose outcome prices ARE market-implied probabilities in `[0, 1]` — a new
    signal class distinct from OHLCV or NLP sentiment (a money-weighted probability
    of a discrete event). Read-only by charter: a conforming source holds no key,
    signs nothing, and moves no funds (ADR-0041; Polymarket *trading* is the
    deferred execution-pillar concern, not this).

    Members of the provider's prediction-market selector registry, keyed by source
    name ("polymarket"), built in the composition root (ADR-0031) — adding a second
    prediction-market source is then one registry entry.
    """

    def search_markets(self, query: str, *, limit: int = 20) -> Sequence[PredictionMarket]:
        """Resolve a free-text query to matching markets with their current odds.
        An empty/whitespace query returns `[]`; a zero-match query returns `[]`
        (not an error). `limit` bounds the result count."""
        ...

    def fetch_market(self, market_id: str) -> PredictionMarket:
        """Fetch one market's current outcomes + implied probabilities by id.
        Raises the typed error taxonomy on an unknown id or a shape-broken
        payload — never silently returns a fabricated probability."""
        ...


@runtime_checkable
class MetricSeriesSource(Protocol):
    """A source of historized scalar metric points for one or more registered
    series ids (ADR-0051). Sources that expose history implement a real backfill
    here; snapshot-only sources (e.g. CoinGecko dominance) accrue instead by
    appending the current value at poll time and need not implement this.

    `start` / `end` are UTC epoch seconds (the `MetricPoint.ts` currency),
    inclusive on both ends. The returned points are sorted by `ts` ascending and
    carry only registered series ids — the repository re-checks registration at
    its own boundary, but a conforming source never produces an orphan id."""

    def fetch_series(
        self,
        series_id: str,
        start: int | None = None,
        end: int | None = None,
    ) -> Sequence[MetricPoint]: ...
