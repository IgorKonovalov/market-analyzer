"""Plan 0058 phase 2 — exchangeInfo membership + provider dispatch.

Phase-2 done-when claims pinned here (the Yahoo fallback is gone since Plan
0118; a non-member now fails fast):
(a) `BTCUSDT` routes to the Binance adapter — asserted via a spy transport;
(b) a symbol outside the Binance universe (`AAPL`, `BTC-USD`, a made-up
    ticker) fails with the unknown-symbol taxonomy (`UnknownSymbolError`, the
    404 path) without touching the klines endpoint;
(c) a 1h request older than 730 days **succeeds** for `BTCUSDT` — Binance
    history is uncapped;
(d) `4h` for `BTCUSDT` is served native (a spy asserts no resample call and
    the wire carries `interval=4h`).

Plus the membership-cache contract on the adapter itself: a cache file younger
than `SYMBOL_LIST_MAX_AGE` (7 days, Plan 0118 phase 5) is used as-is with no
network; an older one is refetched on first use, and a failed refetch keeps the
stale set (stale-but-present beats absent); an absent file
triggers one lazy fetch-and-persist; a failed lazy fetch memoizes an empty set
for the process (every symbol is then unknown — loud, never wedged) until an
explicit `refresh_symbols()`; a corrupt file is treated as absent.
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
from market_analyser.data.adapters.binance_klines import (
    BinanceKlinesAdapter,
    BinanceKlinesError,
    BinanceSpotHttpClient,
)
from market_analyser.data.default_provider import DefaultMarketDataProvider
from market_analyser.data.errors import (
    GeoRestrictedError,
    UnknownSymbolError,
)
from market_analyser.data.resample import resample_ohlcv as _real_resample
from market_analyser.data.sources import SYMBOL_LIST_MAX_AGE
from market_analyser.data.timeframes import source_resampled_from

# 2024-01-01T00:00:00Z — hour-aligned fixture anchor.
_BASE = datetime(2024, 1, 1, tzinfo=UTC)
# Upstream's own clock for the exchangeInfo fixture (serverTime, epoch ms).
_SERVER_TIME_MS = int(datetime(2026, 6, 10, tzinfo=UTC).timestamp()) * 1000
# The `fetched_at` every pre-written cache file carries, and an injected wall clock
# one day later: the cached set is fresh, so membership is file-only.
_CACHE_FETCHED_AT = datetime(2026, 6, 10, tzinfo=UTC)
_FRESH_NOW = _CACHE_FETCHED_AT + timedelta(days=1)


def _exchange_info_body(symbols: list[str]) -> dict[str, Any]:
    """The documented /api/v3/exchangeInfo shape, at fixture scale."""
    return {
        "timezone": "UTC",
        "serverTime": _SERVER_TIME_MS,
        "rateLimits": [],
        "exchangeFilters": [],
        "symbols": [{"symbol": s, "status": "TRADING"} for s in symbols],
    }


def _kline(anchor: datetime, hour_index: int) -> list[Any]:
    """One hourly kline array in the documented 12-element wire shape."""
    open_ms = int(anchor.timestamp() * 1000) + hour_index * 3_600_000
    return [
        open_ms,
        "100.00000000",
        "101.50000000",
        "99.00000000",
        "100.50000000",
        "10.00000000",
        open_ms + 3_599_999,
        "2434.19055334",
        308,
        "1756.87402397",
        "28.46694368",
        "0",
    ]


class _FakeBinanceTransport:
    """Transport seam serving both spot endpoints: `/api/v3/exchangeInfo`
    returns the configured symbol universe; `/api/v3/klines` serves the
    configured klines filtered to `[startTime, endTime]` by open time (single
    page — the pagination walk itself is pinned by the phase-1 specs)."""

    def __init__(
        self,
        *,
        symbols: list[str] | None = None,
        klines: list[list[Any]] | None = None,
    ) -> None:
        self._symbols = symbols if symbols is not None else []
        self._klines = klines if klines is not None else []
        self.exchange_info_requests = 0
        self.klines_requests: list[dict[str, str]] = []

    def __call__(
        self, method: str, url: str, body: Any, headers: Any, *, proxy: Any
    ) -> HttpResponse:
        raw_query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        query = {k: v[0] for k, v in raw_query.items()}
        if "exchangeInfo" in url:
            self.exchange_info_requests += 1
            payload: Any = _exchange_info_body(self._symbols)
        else:
            self.klines_requests.append(query)
            start_ms = int(query["startTime"])
            end_ms = int(query["endTime"])
            payload = [k for k in self._klines if start_ms <= int(k[0]) <= end_ms]
        return HttpResponse(
            status_code=200,
            headers={},
            body=json.dumps(payload).encode("utf-8"),
            elapsed_seconds=0.0,
        )


def _static_response(status_code: int, body: bytes) -> Any:
    """A transport fake that always returns one response, counting attempts."""

    class _Static:
        def __init__(self) -> None:
            self.attempts = 0

        def __call__(
            self, method: str, url: str, req_body: Any, req_headers: Any, *, proxy: Any
        ) -> HttpResponse:
            self.attempts += 1
            return HttpResponse(status_code=status_code, headers={}, body=body, elapsed_seconds=0.0)

    return _Static()


def _binance_adapter(
    monkeypatch: pytest.MonkeyPatch,
    *,
    transport: Any,
    cache_path: Path | None = None,
    wall_clock: Callable[[], datetime] = lambda: _FRESH_NOW,
) -> BinanceKlinesAdapter:
    client = BinanceSpotHttpClient(source_name="binance-test", cache_ttl_seconds=0.0, max_retries=0)
    monkeypatch.setattr(client, "_perform_request", transport)
    return BinanceKlinesAdapter(
        http_client=client, symbol_cache_path=cache_path, wall_clock=wall_clock
    )


def _write_cache(path: Path, symbols: list[str]) -> None:
    path.write_text(
        json.dumps(
            {
                "source": "binance",
                "symbols": sorted(symbols),
                "fetched_at": _CACHE_FETCHED_AT.isoformat(),
            },
        ),
        encoding="utf-8",
    )


def _provider(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    binance_symbols: list[str] | None = None,
    binance_klines: list[list[Any]] | None = None,
) -> tuple[DefaultMarketDataProvider, _FakeBinanceTransport]:
    """A repo-less provider over a spied Binance transport. The Binance
    symbol set comes from a pre-written cache file, so membership checks are
    file-only — the transport records any (unexpected) exchangeInfo call."""
    cache = tmp_path / "binance_exchange_info.json"
    _write_cache(cache, binance_symbols if binance_symbols is not None else ["BTCUSDT", "ETHUSDT"])
    transport = _FakeBinanceTransport(klines=binance_klines if binance_klines is not None else [])
    binance = _binance_adapter(monkeypatch, transport=transport, cache_path=cache)
    provider = DefaultMarketDataProvider(binance=binance)
    return provider, transport


# --- (a) membership routing: BTCUSDT → Binance --------------------------------------


def test_btcusdt_routes_to_binance(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    provider, transport = _provider(
        monkeypatch, tmp_path, binance_klines=[_kline(_BASE, i) for i in range(3)]
    )

    bars = provider.get_ohlcv("BTCUSDT", "1h", _BASE, _BASE + timedelta(hours=3))

    assert len(bars) == 3
    assert all(b.source == "binance" for b in bars)
    assert all(b.symbol == "BTCUSDT" for b in bars)
    assert all(req["symbol"] == "BTCUSDT" for req in transport.klines_requests)


# --- (b) a symbol outside every universe: unknown-symbol taxonomy -----------------


@pytest.mark.parametrize("symbol", ["AAPL", "BTC-USD", "ZZZZNOTREAL"])
def test_non_member_fails_with_unknown_symbol(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, symbol: str
) -> None:
    """No fallback source remains: a non-member is a typed `UnknownSymbolError`
    (the /ohlcv 404 path) raised before any klines request."""
    provider, transport = _provider(monkeypatch, tmp_path)

    with pytest.raises(UnknownSymbolError) as excinfo:
        provider.get_ohlcv(symbol, "1d", _BASE, _BASE + timedelta(days=5))

    assert excinfo.value.symbol == symbol
    assert transport.klines_requests == []  # Binance klines never consulted
    assert transport.exchange_info_requests == 0  # the cache file answered membership


def test_unwired_provider_knows_no_symbol() -> None:
    """A provider with no exchange adapter wired raises `UnknownSymbolError` for
    every symbol — BTCUSDT included."""
    provider = DefaultMarketDataProvider()

    with pytest.raises(UnknownSymbolError):
        provider.get_ohlcv("BTCUSDT", "1d", _BASE, _BASE + timedelta(days=5))


# --- (c) Binance history is uncapped: >730d 1h succeeds -----------------------------


def test_1h_window_beyond_730_days_succeeds_for_btcusdt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    old_start = _BASE - timedelta(days=800)
    provider, transport = _provider(
        monkeypatch, tmp_path, binance_klines=[_kline(old_start, i) for i in range(4)]
    )

    bars = provider.get_ohlcv("BTCUSDT", "1h", old_start, _BASE)

    assert len(bars) == 4  # served, not clamped — Binance history is uncapped
    assert all(b.source == "binance" for b in bars)
    # The absolute window went to the wire verbatim (no cap narrowing).
    assert transport.klines_requests[0]["startTime"] == str(int(old_start.timestamp() * 1000))


def test_binance_serves_every_timeframe_natively() -> None:
    """The registry seam itself: Binance is fully native — no timeframe derives
    from a resampled base."""
    for tf in ("15m", "1h", "4h", "1d", "1w", "1mo"):
        assert source_resampled_from(tf, "binance") is None


# --- (d) 4h: native for Binance members ----------------------------------------------


def test_4h_for_btcusdt_is_served_native_without_resample(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    four_hourly = [_kline(_BASE, 4 * i) for i in range(3)]  # 4h-spaced open times
    provider, transport = _provider(monkeypatch, tmp_path, binance_klines=four_hourly)
    resample_calls: list[str] = []

    def resample_spy(bars: list[Any], target: str) -> list[Any]:
        resample_calls.append(target)
        return _real_resample(bars, target=target)

    monkeypatch.setattr("market_analyser.data.default_provider.resample_ohlcv", resample_spy)

    bars = provider.get_ohlcv("BTCUSDT", "4h", _BASE, _BASE + timedelta(hours=12))

    assert resample_calls == []  # no resample call — 4h is native on Binance
    assert [b.timeframe for b in bars] == ["4h", "4h", "4h"]
    assert all(req["interval"] == "4h" for req in transport.klines_requests)


# --- membership cache: stale-but-present beats absent -----------------------------


def test_present_cache_file_is_used_without_any_network(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache = tmp_path / "binance_exchange_info.json"
    _write_cache(cache, ["BTCUSDT"])
    transport = _static_response(500, b"")  # any request would be a failure
    adapter = _binance_adapter(monkeypatch, transport=transport, cache_path=cache)

    assert adapter.is_known_symbol("BTCUSDT")
    assert adapter.is_known_symbol(" btcusdt ")  # normalized like fetch_ohlcv
    assert not adapter.is_known_symbol("BTC-USD")  # never aliased (ADR-0052)
    assert not adapter.is_known_symbol("AAPL")
    assert transport.attempts == 0  # younger than SYMBOL_LIST_MAX_AGE: no refresh


def test_cache_older_than_max_age_is_refetched_on_first_use(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache = tmp_path / "binance_exchange_info.json"
    _write_cache(cache, ["OLDUSDT"])
    transport = _FakeBinanceTransport(symbols=["BTCUSDT"])
    adapter = _binance_adapter(
        monkeypatch,
        transport=transport,
        cache_path=cache,
        wall_clock=lambda: _CACHE_FETCHED_AT + SYMBOL_LIST_MAX_AGE,
    )

    assert adapter.is_known_symbol("BTCUSDT")
    assert not adapter.is_known_symbol("OLDUSDT")
    assert transport.exchange_info_requests == 1  # one refetch, then the process memo
    assert json.loads(cache.read_text(encoding="utf-8"))["symbols"] == ["BTCUSDT"]


def test_failed_refetch_of_an_old_cache_keeps_the_stale_set(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache = tmp_path / "binance_exchange_info.json"
    _write_cache(cache, ["BTCUSDT"])
    transport = _static_response(500, b"")
    adapter = _binance_adapter(
        monkeypatch,
        transport=transport,
        cache_path=cache,
        wall_clock=lambda: _CACHE_FETCHED_AT + timedelta(days=30),
    )

    assert adapter.is_known_symbol("BTCUSDT")  # stale-but-present beats absent
    assert adapter.is_known_symbol("BTCUSDT")
    assert transport.attempts == 1  # the refetch was tried once, then memoized


def test_absent_cache_lazily_fetches_and_persists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache = tmp_path / "binance_exchange_info.json"
    transport = _FakeBinanceTransport(symbols=["ETHUSDT", "BTCUSDT"])
    adapter = _binance_adapter(monkeypatch, transport=transport, cache_path=cache)

    assert adapter.is_known_symbol("BTCUSDT")
    assert transport.exchange_info_requests == 1

    # Persisted: deterministic content (sorted symbols, upstream's serverTime).
    on_disk = json.loads(cache.read_text(encoding="utf-8"))
    assert on_disk["source"] == "binance"
    assert on_disk["symbols"] == ["BTCUSDT", "ETHUSDT"]
    assert (
        on_disk["fetched_at"] == datetime.fromtimestamp(_SERVER_TIME_MS / 1000, tz=UTC).isoformat()
    )

    # A second adapter (fresh process at fixture scale) answers from the file.
    transport2 = _static_response(500, b"")
    adapter2 = _binance_adapter(monkeypatch, transport=transport2, cache_path=cache)
    assert adapter2.is_known_symbol("ETHUSDT")
    assert transport2.attempts == 0


def test_failed_lazy_fetch_memoizes_empty_set_for_the_process(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An unreachable exchangeInfo degrades to unknown-for-everything (loud 404s
    for Binance-only symbols — the same failure shape as the plan's accepted
    stale-set misroute), and the dead upstream is probed once, not per call."""
    transport = _static_response(500, b"")
    adapter = _binance_adapter(
        monkeypatch, transport=transport, cache_path=tmp_path / "absent.json"
    )

    assert not adapter.is_known_symbol("BTCUSDT")
    assert not adapter.is_known_symbol("ETHUSDT")
    assert transport.attempts == 1  # memoized: one probe per process

    # The provider built on top fails BTCUSDT loudly as an unknown symbol.
    provider = DefaultMarketDataProvider(binance=adapter)
    with pytest.raises(UnknownSymbolError):
        provider.get_ohlcv("BTCUSDT", "1d", _BASE, _BASE + timedelta(days=5))
    assert transport.attempts == 1  # still memoized: no re-probe from the provider


def test_refresh_symbols_is_the_explicit_recovery_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache = tmp_path / "binance_exchange_info.json"
    _write_cache(cache, ["OLDUSDT"])
    transport = _FakeBinanceTransport(symbols=["BTCUSDT", "NEWUSDT"])
    adapter = _binance_adapter(monkeypatch, transport=transport, cache_path=cache)

    # The cached set (younger than SYMBOL_LIST_MAX_AGE) is in force until the
    # explicit refresh.
    assert adapter.is_known_symbol("OLDUSDT")
    assert not adapter.is_known_symbol("NEWUSDT")
    assert transport.exchange_info_requests == 0

    refreshed = adapter.refresh_symbols()

    assert refreshed == frozenset({"BTCUSDT", "NEWUSDT"})
    assert adapter.is_known_symbol("NEWUSDT")
    assert not adapter.is_known_symbol("OLDUSDT")
    assert json.loads(cache.read_text(encoding="utf-8"))["symbols"] == [
        "BTCUSDT",
        "NEWUSDT",
    ]


def test_corrupt_cache_file_is_treated_as_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cache = tmp_path / "binance_exchange_info.json"
    cache.write_text("{not json", encoding="utf-8")
    transport = _FakeBinanceTransport(symbols=["BTCUSDT"])
    adapter = _binance_adapter(monkeypatch, transport=transport, cache_path=cache)

    assert adapter.is_known_symbol("BTCUSDT")
    assert transport.exchange_info_requests == 1  # corrupt is not "present"


def test_refresh_451_raises_geo_restricted(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    transport = _static_response(451, b'{"code": 0, "msg": "restricted location"}')
    adapter = _binance_adapter(
        monkeypatch, transport=transport, cache_path=tmp_path / "absent.json"
    )

    with pytest.raises(GeoRestrictedError, match="451"):
        adapter.refresh_symbols()
    assert transport.attempts == 1  # permanent, never retried (ADR-0052)


@pytest.mark.parametrize(
    "payload",
    [
        {"serverTime": _SERVER_TIME_MS},  # symbols list missing
        {"symbols": [{"symbol": "BTCUSDT"}]},  # serverTime missing
        {"serverTime": _SERVER_TIME_MS, "symbols": [{"name": "BTCUSDT"}]},  # entry drift
    ],
)
def test_exchange_info_shape_drift_raises_typed_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, payload: dict[str, Any]
) -> None:
    transport = _static_response(200, json.dumps(payload).encode("utf-8"))
    adapter = _binance_adapter(
        monkeypatch, transport=transport, cache_path=tmp_path / "absent.json"
    )

    with pytest.raises(BinanceKlinesError, match="exchangeInfo"):
        adapter.refresh_symbols()
