"""`DefaultMarketDataProvider` — the production implementation of the Protocol.

`get_ohlcv` reads from the `BarRepository`, computes the gaps between the cached
coverage and the requested `[start, end]` window, and asks the routed adapter only
for those gaps before returning the merged result. Routing is by membership:
Binance, then Coinbase, else a typed `UnknownSymbolError` (ADR-0052, ADR-0076).

With `as_of` set, the cache is the sole source of truth: any gap in coverage is a
hard error, never a silent remote fetch. This is the anti-lookahead seam declared
in ADR-0007.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Literal

from market_analyser.data.adapters.binance_klines import BinanceKlinesAdapter
from market_analyser.data.adapters.coinbase import CoinbaseAdapter
from market_analyser.data.adapters.crypto_fear_greed import CryptoFearGreedAdapter
from market_analyser.data.errors import (
    UnknownSymbolError,
    UpstreamDataError,
    failure_reason,
)
from market_analyser.data.resample import resample_ohlcv
from market_analyser.data.sources import MarketSentimentSource, OhlcvSource
from market_analyser.data.timeframes import (
    OhlcvSourceName,
    bar_duration,
    source_resampled_from,
)
from market_analyser.data.types import (
    BackfillResult,
    Bar,
    Coverage,
    MarketSentimentSample,
    Quote,
    SymbolInfo,
)
from market_analyser.persistence.repository import BarRepository

# A between-bars gap counts as a real hole (worth a fetch) only when it spans
# more than this many bars of the timeframe's own cadence; below it the gap is a
# legitimate closure (weekend, holiday, overnight) and is skipped. Edge gaps below
# this width are still fetched but widened to at least this span so each fetch
# justifies a round-trip. Scaling by the registry bar
# duration (Plan 0025) makes the threshold cadence-correct: 10 daily bars = 10
# days preserves the Plan 0004 baseline for 1d, while 10 fifteen-minute bars =
# 2.5h lets an intraday hole surface that a flat 10-day floor would have masked.
_GAP_THRESHOLD_BARS = 10

# Timeframes at or above this bar duration (monthly and coarser) have NO
# within-cadence market closures — every period reliably has exactly one bar — so
# the x10 closure tolerance does not apply. 28 days is below the shortest month
# (so it captures `1mo`) and above the longest sub-monthly cadence (`1w` = 7d), so
# only month-scale timeframes take the tight branch.
_MONTH_SCALE = timedelta(days=28)


def _min_fetch_span(timeframe: str) -> timedelta:
    """The fetch/gap-detection threshold for `timeframe`, derived from its registry
    bar duration.

    Sub-monthly timeframes scale by `_GAP_THRESHOLD_BARS` to tolerate within-
    cadence closures (weekends, holidays, overnight). Month-scale timeframes have
    no such closures, so the x10 tolerance (310d for `1mo`) would mask a genuinely
    missing month; they instead use a tight `1.5 * bar_duration` (~46.5d for
    `1mo`), which reads `bar_duration` as the max adjacent spacing (ADR-0047): a
    28-31d month-to-month step stays below it (no false February gap), while a
    ~59d two-month hole exceeds it and is flagged as missing."""
    dur = bar_duration(timeframe)
    if dur >= _MONTH_SCALE:
        return dur + dur // 2
    return dur * _GAP_THRESHOLD_BARS


class DefaultMarketDataProvider:
    """Dispatches across per-source adapters with optional cache. See ADR-0007."""

    def __init__(
        self,
        *,
        crypto_fng: CryptoFearGreedAdapter | None = None,
        binance: BinanceKlinesAdapter | None = None,
        coinbase: CoinbaseAdapter | None = None,
        bar_repository: BarRepository | None = None,
    ) -> None:
        # The exchange adapters are deliberately NOT default-constructed: their
        # membership check may lazily fetch the symbol set over the network, so only
        # the composition root (api/app.py) wires them and offline tests inject fakes.
        self._binance = binance
        self._coinbase = coinbase
        self._crypto_fng = crypto_fng if crypto_fng is not None else CryptoFearGreedAdapter()
        self._repo = bar_repository
        self._market_sentiment_sources: dict[str, MarketSentimentSource] = {
            "crypto": self._crypto_fng,
        }

    def _ohlcv_route(self, symbol: str) -> tuple[OhlcvSourceName, OhlcvSource]:
        """Membership routing, precedence **Binance -> Coinbase** (ADR-0052,
        ADR-0076): a symbol goes to Binance iff it is in the cached `exchangeInfo`
        set, else to Coinbase iff it is in the cached `/products` set, else a typed
        `UnknownSymbolError`. No prefixes, no format heuristics. A symbol resolves to
        one source for its whole life, so cached bars stay single-provenance."""
        if self._binance is not None and self._binance.is_known_symbol(symbol):
            return "binance", self._binance
        if self._coinbase is not None and self._coinbase.is_known_symbol(symbol):
            return "coinbase", self._coinbase
        raise UnknownSymbolError(
            f"{symbol!r} is listed on neither Binance nor Coinbase", symbol=symbol
        )

    def get_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
        as_of: datetime | None = None,
    ) -> Sequence[Bar]:
        source, adapter = self._ohlcv_route(symbol)

        # Source-derived timeframe (Coinbase 4h/1w/1mo): fetch the native base
        # through the normal cache/gap/as_of path, then resample on read (ADR-0028);
        # the base call inherits the `as_of` guard and the resample is trailing.
        base = source_resampled_from(timeframe, source)
        if base is not None:
            base_bars = self.get_ohlcv(symbol, base, start, end, as_of)
            return resample_ohlcv(list(base_bars), target=timeframe)

        # No cache wired: live-only (phase-2 fallback for tests that don't need persistence).
        if self._repo is None:
            if as_of is not None:
                raise ValueError(
                    "as_of requires a configured BarRepository — no remote fetch when as_of is set",
                )
            return adapter.fetch_ohlcv(symbol, timeframe, start, end, now=_now())

        if as_of is not None:
            cached = self._repo.get_bars(symbol, timeframe, start, end, as_of=as_of, source=source)
            gaps = _coverage_gaps(cached, start, end, _min_fetch_span(timeframe))
            if gaps:
                raise ValueError(
                    f"as_of={as_of.isoformat()}: cached coverage incomplete for "
                    f"[{start.isoformat()}, {end.isoformat()}] — "
                    f"refusing remote fetch (anti-lookahead)",
                )
            return _merge_gaps(cached, [], start, end)

        cached = self._repo.get_bars(symbol, timeframe, start, end, source=source)
        gaps = _coverage_gaps(cached, start, end, _min_fetch_span(timeframe))
        if not gaps:
            return cached
        fetched_batches: list[Sequence[Bar]] = []
        for gap_start, gap_end in gaps:
            fetched = adapter.fetch_ohlcv(symbol, timeframe, gap_start, gap_end, now=_now())
            if not fetched:
                continue
            self._repo.upsert_bars(list(fetched))
            fetched_batches.append(fetched)
        return _merge_gaps(cached, fetched_batches, start, end)

    def coverage(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
    ) -> Coverage:
        """Cache-only read: the bars currently cached for ``[start, end]`` plus the
        gaps still needed to cover it — WITHOUT any upstream fetch. Backfill
        scheduling (Plan 0013) calls this to decide whether a fetch is needed and
        which windows to fetch; it reuses the same `_coverage_gaps` math as
        `get_ohlcv` but never reaches the adapter. With no cache wired, the whole
        window is one gap (and nothing is cached).

        For a source-derived timeframe (Coinbase 4h/1w/1mo) coverage is reported
        against its native base: the derived timeframe is never cached, so its cache
        state IS the base's, and a backfill fills the base the read resamples."""
        source, _ = self._ohlcv_route(symbol)
        base = source_resampled_from(timeframe, source)
        if base is not None:
            return self.coverage(symbol, base, start, end)
        if self._repo is None:
            return Coverage(cached=[], gaps=[(start, end)] if start < end else [])
        cached = list(self._repo.get_bars(symbol, timeframe, start, end, source=source))
        return Coverage(
            cached=cached,
            gaps=_coverage_gaps(cached, start, end, _min_fetch_span(timeframe)),
        )

    def get_ohlcv_with_status(
        self,
        symbol: str,
        timeframe: str,
        start: datetime,
        end: datetime,
    ) -> BackfillResult:
        """Like `get_ohlcv` but surfaces partial failures instead of failing loud.

        Same gap math and per-gap fetch+upsert as `get_ohlcv`, except a typed
        `UpstreamDataError` on a SUBSET of gaps is collected rather than raised:
        the merged bars fetched so far are returned with `partial_reason` set. If
        EVERY gap fails the typed error is re-raised (total failure stays loud).
        Live-mode only — backfill never runs under `as_of` (ADR-0007), so this
        method has no `as_of` parameter. The plain `get_ohlcv` keeps raising on
        any gap failure for the HTTP route + backtests that want loud failure."""
        source, adapter = self._ohlcv_route(symbol)

        # Source-derived timeframe: run the partial-surfacing fetch against the
        # native base, then resample, carrying partial_reason/message through.
        base = source_resampled_from(timeframe, source)
        if base is not None:
            base_result = self.get_ohlcv_with_status(symbol, base, start, end)
            return BackfillResult(
                bars=resample_ohlcv(list(base_result.bars), target=timeframe),
                partial_reason=base_result.partial_reason,
                message=base_result.message,
            )

        if self._repo is None:
            bars = adapter.fetch_ohlcv(symbol, timeframe, start, end, now=_now())
            return BackfillResult(bars=list(bars), partial_reason=None, message=None)

        cached = self._repo.get_bars(symbol, timeframe, start, end, source=source)
        gaps = _coverage_gaps(cached, start, end, _min_fetch_span(timeframe))
        if not gaps:
            return BackfillResult(bars=list(cached), partial_reason=None, message=None)

        fetched_batches: list[Sequence[Bar]] = []
        failures: list[UpstreamDataError] = []
        for gap_start, gap_end in gaps:
            try:
                fetched = adapter.fetch_ohlcv(symbol, timeframe, gap_start, gap_end, now=_now())
            except UpstreamDataError as err:
                failures.append(err)
                continue
            if not fetched:
                continue
            self._repo.upsert_bars(list(fetched))
            fetched_batches.append(fetched)

        result_bars = _merge_gaps(cached, fetched_batches, start, end)
        if failures and len(failures) == len(gaps):
            # Every gap failed — nothing was fetched. Stay loud.
            raise failures[0]
        if failures:
            first = failures[0]
            return BackfillResult(
                bars=result_bars,
                partial_reason=failure_reason(first),
                message=str(first),
            )
        return BackfillResult(bars=result_bars, partial_reason=None, message=None)

    def get_quote(
        self,
        symbol: str,
        as_of: datetime | None = None,
    ) -> Quote:
        # A live quote has no replayable history to honour `as_of` against
        # (historical price replay is `get_ohlcv`'s job; ADR-0019).
        if as_of is not None:
            raise ValueError(
                "as_of is not supported for live quotes — a quote is wall-clock-"
                "sensitive; use get_ohlcv for historical price (Plan 0019)",
            )
        if self._binance is not None and self._binance.is_known_symbol(symbol):
            return self._binance.get_quote(symbol)
        if self._coinbase is not None and self._coinbase.is_known_symbol(symbol):
            return self._coinbase.get_quote(symbol)
        raise UnknownSymbolError(
            f"{symbol!r} is listed on neither Binance nor Coinbase", symbol=symbol
        )

    def search_symbols(
        self,
        query: str,
        as_of: datetime | None = None,
    ) -> Sequence[SymbolInfo]:
        # A live lookup over the exchanges' cached symbol sets; nothing replayable to
        # honour `as_of` against (ADR-0026). Every hit is fetchable by get_ohlcv and
        # labelled with the source it routes to: Binance first, then Coinbase-only
        # symbols, deduplicated (ADR-0052 / ADR-0076).
        if as_of is not None:
            raise ValueError("as_of is not supported for symbol search — search is a live lookup")
        results: list[SymbolInfo] = []
        seen: set[str] = set()
        for source in (self._binance, self._coinbase):
            if source is None:
                continue
            for info in source.search(query):
                if info.symbol not in seen:
                    results.append(info)
                    seen.add(info.symbol)
        return results

    def get_market_sentiment(
        self,
        market: Literal["crypto"],
        window: str = "current",
        as_of: datetime | None = None,
    ) -> MarketSentimentSample:
        # F&G is wall-clock-current: nothing replayable to honour `as_of` against.
        if as_of is not None:
            raise ValueError(
                "as_of is not supported for market sentiment — the Fear & Greed "
                "index is wall-clock-sensitive (Plan 0011 / ADR-0019)",
            )
        adapter = self._market_sentiment_sources.get(market)
        if adapter is None:
            raise NotImplementedError(
                f"market {market!r} F&G not implemented; see Plan 0011 followups",
            )
        return adapter.fetch_current()


def _now() -> datetime:
    """Wall-clock seam handed to the adapters' fetch calls; tests monkeypatch it."""
    return datetime.now(tz=UTC)


def _merge_gaps(
    cached: Sequence[Bar],
    fetched: Sequence[Sequence[Bar]],
    start: datetime,
    end: datetime,
) -> list[Bar]:
    """The anti-lookahead merge, in one place (Plan 0072 phase 3).

    Combine the cached bars with every fetched batch's bars, keyed by
    `event_ts` (a later fetched bar wins over an earlier one and over cached),
    keeping only fetched bars inside the requested `[start, end]` window, and
    return them sorted ascending by `event_ts`. Cached bars are already
    window-bounded by the repository query, so only fetched bars are filtered.

    This is the determinism-critical loop `get_ohlcv`, `get_ohlcv_with_status`,
    and the `as_of` read all share; extracting it keeps the merge-and-sort
    byte-identical across the three paths rather than copy-pasted."""
    merged: dict[datetime, Bar] = {bar.event_ts: bar for bar in cached}
    for batch in fetched:
        for bar in batch:
            if start <= bar.event_ts <= end:
                merged[bar.event_ts] = bar
    return sorted(merged.values(), key=lambda b: b.event_ts)


def _coverage_gaps(
    cached: Sequence[Bar],
    start: datetime,
    end: datetime,
    min_fetch_span: timedelta,
) -> list[tuple[datetime, datetime]]:
    """Return the fetch windows needed to combine with `cached` to cover [start, end].

    Head and tail gaps (uncached space at the edges of the requested window) are
    always returned. Gaps between consecutive cached bars are returned only when
    they exceed `min_fetch_span` — that filters out weekends, overnight breaks,
    and short holiday closures that the source legitimately has no bars for. The
    caller derives `min_fetch_span` from the timeframe's registry bar duration
    (`_min_fetch_span`), so the threshold is cadence-correct.

    Each returned window is widened to at least `min_fetch_span` (clamped to
    `[start, end]`) so the adapter does not generate one-bar round-trips.
    Windows that overlap after widening are merged.

    Inputs are expected to be sorted by `event_ts` (the repository guarantees this).
    """
    if start >= end:
        return []

    raw: list[tuple[datetime, datetime]] = []
    if not cached:
        raw.append((start, end))
    else:
        first_ts = cached[0].event_ts
        if first_ts > start:
            raw.append((start, first_ts))
        for prev, curr in pairwise(cached):
            if (curr.event_ts - prev.event_ts) >= min_fetch_span:
                raw.append((prev.event_ts, curr.event_ts))
        last_ts = cached[-1].event_ts
        if end > last_ts:
            raw.append((last_ts, end))

    widened: list[tuple[datetime, datetime]] = []
    for gap_start, gap_end in raw:
        span = gap_end - gap_start
        if span < min_fetch_span:
            extra = (min_fetch_span - span) / 2
            ws = max(start, gap_start - extra)
            we = min(end, gap_end + extra)
            widened.append((ws, we))
        else:
            widened.append((gap_start, gap_end))

    if not widened:
        return []
    widened.sort()
    merged: list[tuple[datetime, datetime]] = [widened[0]]
    for ws, we in widened[1:]:
        last_s, last_e = merged[-1]
        if ws <= last_e:
            merged[-1] = (last_s, max(last_e, we))
        else:
            merged.append((ws, we))
    return merged
