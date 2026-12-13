"""Plan 0081 phase 2 — N-source routing, per-source timeframe seam, provenance.

Phase-2 done-when claims pinned here:
(a) `BTC-USD`/`ETH-USD` route to Coinbase; `BTCUSDT` still routes to Binance;
    `AAPL`/`SPY` and a -USD pair absent from the product set are unknown
    symbols (no fallback source since Plan 0118) — asserted via spy transports;
(b) precedence Binance -> Coinbase, asserted with a symbol placed in both
    exchange fixture sets (it routes to Binance);
(c) `4h`/`1w`/`1mo` for a Coinbase symbol derive from the Coinbase `1h`/`1d`
    base, trailing and deterministic (byte-stable re-run);
(d) provenance: with a legacy Yahoo-sourced `BTC-USD` row pre-seeded and
    Coinbase routed, `get_ohlcv` returns no Yahoo bars — the source-scoped cache
    read is the guard against the provenance switch leaking mixed bars.

All offline: membership comes from pre-written cache files, and the fake
transports never reach the network.
"""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from market_analyser.data._http import HttpResponse
from market_analyser.data.adapters.binance_klines import BinanceKlinesAdapter, BinanceSpotHttpClient
from market_analyser.data.adapters.coinbase import CoinbaseAdapter, CoinbaseHttpClient
from market_analyser.data.default_provider import DefaultMarketDataProvider
from market_analyser.data.errors import UnknownSymbolError
from market_analyser.data.resample import resample_ohlcv as _real_resample
from market_analyser.data.sources import SYMBOL_LIST_MAX_AGE
from market_analyser.data.types import Bar
from market_analyser.persistence.engine import apply_migrations, make_engine, make_session_factory
from market_analyser.persistence.repository import BarRepository

_BASE = datetime(2024, 1, 1, tzinfo=UTC)
_STEP_15M = 900
_SERVER_TIME_MS = int(datetime(2026, 6, 10, tzinfo=UTC).timestamp()) * 1000
# The `fetched_at` every pre-written symbol-cache file carries, and an injected wall
# clock one day later: the cached set is younger than `SYMBOL_LIST_MAX_AGE`, so
# membership is file-only (Plan 0118 phase 5 refetches older sets).
_CACHE_FETCHED_AT = datetime(2026, 6, 10, tzinfo=UTC)
_FRESH_NOW = _CACHE_FETCHED_AT + timedelta(days=1)


# --- fakes: Coinbase transport ---------------------------------------------------


def _cb_candle(ts_sec: int, i: int) -> list[Any]:
    """A `[time, low, high, open, close, volume]` candle with the OHLC invariants."""
    return [ts_sec, 99.0 + i, 101.5 + i, 100.0 + i, 100.5 + i, 10.0 + i]


def _cb_series(anchor: datetime, step: int, count: int) -> list[list[Any]]:
    base = int(anchor.timestamp())
    return [_cb_candle(base + k * step, k) for k in range(count)]


class _FakeCoinbaseTransport:
    """Serves `/candles` (per-granularity fixture, windowed + newest-first +
    300-capped), `/ticker`, and `/products`. Records candle requests."""

    def __init__(
        self,
        *,
        products: list[dict[str, Any]] | None = None,
        candles_by_gran: dict[int, list[list[Any]]] | None = None,
    ) -> None:
        self._products = products if products is not None else []
        self._candles_by_gran = candles_by_gran if candles_by_gran is not None else {}
        self.candles_requests: list[dict[str, str]] = []
        self.products_requests = 0

    def __call__(
        self, method: str, url: str, body: Any, headers: Any, *, proxy: Any
    ) -> HttpResponse:
        split = urllib.parse.urlsplit(url)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(split.query).items()}
        resp_headers: dict[str, str] = {}
        if "/candles" in split.path:
            self.candles_requests.append(query)
            gran = int(query["granularity"])
            start_sec = int(datetime.fromisoformat(query["start"]).timestamp())
            end_sec = int(datetime.fromisoformat(query["end"]).timestamp())
            page = [
                c for c in self._candles_by_gran.get(gran, []) if start_sec <= int(c[0]) <= end_sec
            ]
            page.sort(key=lambda c: c[0], reverse=True)
            payload: Any = page[:300]
        else:  # /products
            self.products_requests += 1
            payload = self._products
            resp_headers["Date"] = "Mon, 01 Jan 2024 00:00:00 GMT"
        return HttpResponse(
            status_code=200,
            headers=resp_headers,
            body=json.dumps(payload).encode(),
            elapsed_seconds=0.0,
        )


def _coinbase_adapter(
    monkeypatch: pytest.MonkeyPatch,
    *,
    transport: Any,
    cache_path: Path | None,
    wall_clock: Callable[[], datetime] = lambda: _FRESH_NOW,
) -> CoinbaseAdapter:
    client = CoinbaseHttpClient(source_name="coinbase-test", cache_ttl_seconds=0.0, max_retries=0)
    monkeypatch.setattr(client, "_perform_request", transport)
    return CoinbaseAdapter(http_client=client, symbol_cache_path=cache_path, wall_clock=wall_clock)


def _write_coinbase_cache(path: Path, symbols: list[str]) -> None:
    path.write_text(
        json.dumps(
            {
                "source": "coinbase",
                "symbols": sorted(symbols),
                "fetched_at": _CACHE_FETCHED_AT.isoformat(),
            },
        ),
        encoding="utf-8",
    )


# --- fakes: Binance transport ----------------------------------------------------


def _binance_kline(anchor: datetime, hour_index: int) -> list[Any]:
    open_ms = int(anchor.timestamp() * 1000) + hour_index * 3_600_000
    return [
        open_ms,
        "100.0",
        "101.5",
        "99.0",
        "100.5",
        "10.0",
        open_ms + 3_599_999,
        "0",
        1,
        "0",
        "0",
        "0",
    ]


class _FakeBinanceTransport:
    def __init__(
        self, *, symbols: list[str] | None = None, klines: list[list[Any]] | None = None
    ) -> None:
        self._symbols = symbols if symbols is not None else []
        self._klines = klines if klines is not None else []
        self.klines_requests: list[dict[str, str]] = []

    def __call__(
        self, method: str, url: str, body: Any, headers: Any, *, proxy: Any
    ) -> HttpResponse:
        query = {
            k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()
        }
        if "exchangeInfo" in url:
            payload: Any = {
                "timezone": "UTC",
                "serverTime": _SERVER_TIME_MS,
                "symbols": [{"symbol": s, "status": "TRADING"} for s in self._symbols],
            }
        else:
            self.klines_requests.append(query)
            start_ms, end_ms = int(query["startTime"]), int(query["endTime"])
            payload = [k for k in self._klines if start_ms <= int(k[0]) <= end_ms]
        return HttpResponse(
            status_code=200, headers={}, body=json.dumps(payload).encode(), elapsed_seconds=0.0
        )


def _binance_adapter(
    monkeypatch: pytest.MonkeyPatch, *, transport: Any, cache_path: Path
) -> BinanceKlinesAdapter:
    client = BinanceSpotHttpClient(source_name="binance-test", cache_ttl_seconds=0.0, max_retries=0)
    monkeypatch.setattr(client, "_perform_request", transport)
    return BinanceKlinesAdapter(
        http_client=client, symbol_cache_path=cache_path, wall_clock=lambda: _FRESH_NOW
    )


def _write_binance_cache(path: Path, symbols: list[str]) -> None:
    path.write_text(
        json.dumps(
            {
                "source": "binance",
                "symbols": sorted(symbols),
                "fetched_at": _CACHE_FETCHED_AT.isoformat(),
            }
        ),
        encoding="utf-8",
    )


# --- (a) membership routing across the exchange sources ---------------------------


@pytest.mark.parametrize("symbol", ["BTC-USD", "ETH-USD"])
def test_coinbase_pairs_route_to_coinbase(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, symbol: str
) -> None:
    cb_cache = tmp_path / "coinbase_products.json"
    _write_coinbase_cache(cb_cache, ["BTC-USD", "ETH-USD", "SOL-USD"])
    candles = _cb_series(_BASE, _STEP_15M, 3)
    cb = _coinbase_adapter(
        monkeypatch,
        transport=_FakeCoinbaseTransport(candles_by_gran={_STEP_15M: candles}),
        cache_path=cb_cache,
    )
    bn_cache = tmp_path / "binance_exchange_info.json"
    _write_binance_cache(bn_cache, ["BTCUSDT"])
    bn = _binance_adapter(monkeypatch, transport=_FakeBinanceTransport(), cache_path=bn_cache)
    provider = DefaultMarketDataProvider(binance=bn, coinbase=cb)

    bars = provider.get_ohlcv(symbol, "15m", _BASE, _BASE + timedelta(minutes=45))

    assert len(bars) == 3
    assert all(b.source == "coinbase" for b in bars)
    assert all(b.symbol == symbol for b in bars)


def test_coinbase_product_cache_age_rule(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Plan 0118 phase 5: a product set younger than `SYMBOL_LIST_MAX_AGE` answers
    membership from the file; one at the max age is refetched on first use."""
    cache = tmp_path / "coinbase_products.json"
    _write_coinbase_cache(cache, ["OLD-USD"])
    fresh_transport = _FakeCoinbaseTransport(products=[{"id": "BTC-USD"}])
    fresh = _coinbase_adapter(monkeypatch, transport=fresh_transport, cache_path=cache)
    assert fresh.is_known_symbol("OLD-USD")
    assert fresh_transport.products_requests == 0

    old_transport = _FakeCoinbaseTransport(products=[{"id": "BTC-USD"}])
    old = _coinbase_adapter(
        monkeypatch,
        transport=old_transport,
        cache_path=cache,
        wall_clock=lambda: _CACHE_FETCHED_AT + SYMBOL_LIST_MAX_AGE,
    )
    assert old.is_known_symbol("BTC-USD")
    assert not old.is_known_symbol("OLD-USD")
    assert old_transport.products_requests == 1


def test_btcusdt_still_routes_to_binance(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cb_cache = tmp_path / "coinbase_products.json"
    _write_coinbase_cache(cb_cache, ["BTC-USD"])
    cb = _coinbase_adapter(monkeypatch, transport=_FakeCoinbaseTransport(), cache_path=cb_cache)
    bn_cache = tmp_path / "binance_exchange_info.json"
    _write_binance_cache(bn_cache, ["BTCUSDT"])
    bn = _binance_adapter(
        monkeypatch,
        transport=_FakeBinanceTransport(klines=[_binance_kline(_BASE, i) for i in range(3)]),
        cache_path=bn_cache,
    )
    provider = DefaultMarketDataProvider(binance=bn, coinbase=cb)

    bars = provider.get_ohlcv("BTCUSDT", "1h", _BASE, _BASE + timedelta(hours=3))

    assert len(bars) == 3
    assert all(b.source == "binance" for b in bars)


@pytest.mark.parametrize("symbol", ["AAPL", "SPY", "DOGE-USD"])
def test_symbols_in_neither_exchange_set_are_unknown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, symbol: str
) -> None:
    """Equities/indices and a crypto -USD pair Coinbase does NOT list (DOGE-USD
    is absent from the fixture product set) fail with `UnknownSymbolError`
    before either exchange is asked for bars."""
    cb_cache = tmp_path / "coinbase_products.json"
    _write_coinbase_cache(cb_cache, ["BTC-USD", "ETH-USD"])
    cb_transport = _FakeCoinbaseTransport()
    cb = _coinbase_adapter(monkeypatch, transport=cb_transport, cache_path=cb_cache)
    bn_cache = tmp_path / "binance_exchange_info.json"
    _write_binance_cache(bn_cache, ["BTCUSDT"])
    bn_transport = _FakeBinanceTransport()
    bn = _binance_adapter(monkeypatch, transport=bn_transport, cache_path=bn_cache)
    provider = DefaultMarketDataProvider(binance=bn, coinbase=cb)

    with pytest.raises(UnknownSymbolError) as excinfo:
        provider.get_ohlcv(symbol, "1d", _BASE, _BASE + timedelta(days=5))

    assert excinfo.value.symbol == symbol
    assert cb_transport.candles_requests == []
    assert bn_transport.klines_requests == []


# --- (b) precedence Binance -> Coinbase -------------------------------------------


def test_precedence_binance_wins_over_coinbase(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A symbol present in BOTH exchange sets routes to Binance (the precedence
    guard — no real symbol collides, but the order is asserted)."""
    collision = "XYZ"
    bn_cache = tmp_path / "binance_exchange_info.json"
    _write_binance_cache(bn_cache, [collision])
    bn = _binance_adapter(
        monkeypatch,
        transport=_FakeBinanceTransport(klines=[_binance_kline(_BASE, i) for i in range(2)]),
        cache_path=bn_cache,
    )
    cb_cache = tmp_path / "coinbase_products.json"
    _write_coinbase_cache(cb_cache, [collision])
    cb = _coinbase_adapter(
        monkeypatch,
        transport=_FakeCoinbaseTransport(candles_by_gran={3600: _cb_series(_BASE, 3600, 2)}),
        cache_path=cb_cache,
    )
    provider = DefaultMarketDataProvider(binance=bn, coinbase=cb)

    bars = provider.get_ohlcv(collision, "1h", _BASE, _BASE + timedelta(hours=2))

    assert all(b.source == "binance" for b in bars)  # Binance wins
    assert cb.is_known_symbol(collision)  # it IS in the Coinbase set too


# --- (c) derived timeframes come from the Coinbase base, deterministically -------


@pytest.mark.parametrize(
    ("timeframe", "base_gran", "step", "count"),
    [("4h", 3600, 3600, 48), ("1w", 86400, 86400, 40), ("1mo", 86400, 86400, 40)],
)
def test_coarse_timeframes_derive_from_coinbase_base(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    timeframe: str,
    base_gran: int,
    step: int,
    count: int,
) -> None:
    cb_cache = tmp_path / "coinbase_products.json"
    _write_coinbase_cache(cb_cache, ["BTC-USD"])
    series = _cb_series(_BASE, step, count)
    cb = _coinbase_adapter(
        monkeypatch,
        transport=_FakeCoinbaseTransport(candles_by_gran={base_gran: series}),
        cache_path=cb_cache,
    )
    provider = DefaultMarketDataProvider(coinbase=cb)

    resample_calls: list[str] = []

    def resample_spy(bars: list[Any], target: str) -> list[Any]:
        resample_calls.append(target)
        return _real_resample(bars, target=target)

    monkeypatch.setattr("market_analyser.data.default_provider.resample_ohlcv", resample_spy)

    end = _BASE + timedelta(seconds=step * (count - 1))
    bars = provider.get_ohlcv("BTC-USD", timeframe, _BASE, end)

    assert resample_calls == [timeframe]  # derived on read (ADR-0028)
    assert bars, "derivation produced bars"
    assert all(b.timeframe == timeframe for b in bars)
    assert all(b.source == "coinbase" for b in bars)  # base fetched from Coinbase

    # Deterministic: a byte-stable re-run (same inputs -> same output).
    rerun = provider.get_ohlcv("BTC-USD", timeframe, _BASE, end)
    assert [b.model_dump() for b in rerun] == [b.model_dump() for b in bars]


# --- (d) provenance-scoped cache read --------------------------------------------


def test_source_scoped_read_excludes_orphaned_yahoo_bars(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A legacy Yahoo-sourced BTC-USD row pre-seeded in the cache is never returned once
    BTC-USD routes to Coinbase — the source-scoped read is the guard against the
    provenance switch leaking mixed bars (ADR-0076). The Coinbase fetch fills the
    window with its own bars; the physically-present Yahoo rows stay behind the
    filter."""
    engine = make_engine(":memory:")
    apply_migrations(engine)
    repo = BarRepository(make_session_factory(engine))
    # Pre-seed two Yahoo-sourced BTC-USD 15m bars in the window.
    yahoo_ts = [_BASE, _BASE + timedelta(minutes=15)]
    repo.upsert_bars(
        [
            Bar(
                symbol="BTC-USD",
                timeframe="15m",
                event_ts=ts,
                open=100.0,
                high=102.0,
                low=99.0,
                close=101.0,
                volume=5.0,
                source="yahoo",
            )
            for ts in yahoo_ts
        ]
    )

    cb_cache = tmp_path / "coinbase_products.json"
    _write_coinbase_cache(cb_cache, ["BTC-USD"])
    # Coinbase serves candles at LATER timestamps (T2..T4), distinct from the
    # seeded Yahoo rows, so a leak would be visible as a Yahoo-sourced bar.
    cb_candles = _cb_series(_BASE + timedelta(minutes=30), _STEP_15M, 3)
    cb = _coinbase_adapter(
        monkeypatch,
        transport=_FakeCoinbaseTransport(candles_by_gran={_STEP_15M: cb_candles}),
        cache_path=cb_cache,
    )
    provider = DefaultMarketDataProvider(coinbase=cb, bar_repository=repo)

    end = _BASE + timedelta(minutes=60)
    bars = provider.get_ohlcv("BTC-USD", "15m", _BASE, end)

    # No Yahoo bars leak through; every returned bar is Coinbase-sourced.
    assert bars, "coinbase filled the window"
    assert all(b.source == "coinbase" for b in bars)
    assert all(b.event_ts not in yahoo_ts for b in bars)
    # The Yahoo rows are still physically present — an unscoped read sees them,
    # proving the exclusion was the source filter, not a delete.
    unscoped = repo.get_bars("BTC-USD", "15m", _BASE, end)
    assert any(b.source == "yahoo" for b in unscoped)

    engine.dispose()


# --- (e) search label reflects the routed source ---------------------------------


def test_search_labels_each_hit_with_its_routed_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A suggestion's source label must match where get_ohlcv routes it
    (ADR-0026 searchable==fetchable; ADR-0076). Binance hits come first; a
    symbol in both exchange sets takes Binance (precedence, deduplicated);
    Coinbase-only symbols append with the Coinbase label."""
    cb_cache = tmp_path / "coinbase_products.json"
    _write_coinbase_cache(cb_cache, ["BTC-USD", "BTC-USDC", "BTCX"])
    cb = _coinbase_adapter(monkeypatch, transport=_FakeCoinbaseTransport(), cache_path=cb_cache)
    bn_cache = tmp_path / "binance_exchange_info.json"
    _write_binance_cache(bn_cache, ["BTCUSDT", "BTCX"])
    bn = _binance_adapter(monkeypatch, transport=_FakeBinanceTransport(), cache_path=bn_cache)
    provider = DefaultMarketDataProvider(binance=bn, coinbase=cb)

    results = provider.search_symbols("BTC")
    by_symbol = {r.symbol: r for r in results}

    # Deduplicated: BTCX (in both sets) appears exactly once.
    assert [r.symbol for r in results].count("BTCX") == 1
    # In BOTH exchange sets -> Binance wins precedence (mirrors _ohlcv_route).
    assert by_symbol["BTCX"].exchange == "Binance"
    assert by_symbol["BTCUSDT"].exchange == "Binance"
    assert by_symbol["BTC-USD"].exchange == "Coinbase"
    assert by_symbol["BTC-USDC"].exchange == "Coinbase"
    # Binance hits precede Coinbase-only hits.
    exchanges = [r.exchange for r in results]
    assert exchanges == sorted(exchanges, key=lambda e: e != "Binance")
    # The label matches what OHLCV routing would pick, for each symbol.
    assert provider._ohlcv_route("BTC-USD")[0] == "coinbase"
    assert provider._ohlcv_route("BTCX")[0] == "binance"
