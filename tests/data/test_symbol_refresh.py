"""Plan 0118 phase 5: the 7-day symbol-list refresh (Binance and Coinbase).

The membership set that routes OHLCV persists in a JSON cache file. With an
injected `wall_clock`: a set younger than `SYMBOL_LIST_MAX_AGE` answers without
the network; an older one is refetched and the file rewritten; an older one whose
refetch fails is kept (with a warning); no cache and a failing upstream is an
empty set. The transport seam is monkeypatched, so nothing leaves the process.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from market_analyser.data._http import HttpResponse, ResilientHttpClient
from market_analyser.data.adapters.binance_klines import (
    BinanceKlinesAdapter,
    BinanceSpotHttpClient,
)
from market_analyser.data.adapters.coinbase import CoinbaseAdapter, CoinbaseHttpClient
from market_analyser.data.sources import SYMBOL_LIST_MAX_AGE

_CACHED_AT = datetime(2026, 12, 1, tzinfo=UTC)
_SERVER_NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


class _Transport:
    """Counts requests; answers each with `respond()`."""

    def __init__(self, respond: Callable[[], HttpResponse]) -> None:
        self._respond = respond
        self.urls: list[str] = []

    def __call__(
        self, method: str, url: str, body: Any, headers: Any, *, proxy: Any
    ) -> HttpResponse:
        self.urls.append(url)
        return self._respond()


def _response(payload: Any, *, headers: dict[str, str] | None = None) -> HttpResponse:
    return HttpResponse(
        status_code=200,
        headers=headers or {},
        body=json.dumps(payload).encode("utf-8"),
        elapsed_seconds=0.0,
    )


def _unavailable() -> HttpResponse:
    return HttpResponse(status_code=503, headers={}, body=b"", elapsed_seconds=0.0)


@dataclass(frozen=True)
class _Venue:
    name: str
    cache_file: str
    fresh_symbols: list[str]
    build: Callable[[ResilientHttpClient, Path, Callable[[], datetime]], Any]
    client: Callable[[], ResilientHttpClient]
    ok: Callable[[], HttpResponse]
    module: str
    stale_warning: str


def _binance_ok() -> HttpResponse:
    return _response(
        {
            "serverTime": int(_SERVER_NOW.timestamp() * 1000),
            "symbols": [{"symbol": "SOLUSDT"}, {"symbol": "BTCUSDT"}],
        }
    )


def _coinbase_ok() -> HttpResponse:
    return _response(
        [{"id": "SOL-USD"}, {"id": "BTC-USD"}],
        headers={"Date": "Sun, 13 Dec 2026 12:00:00 GMT"},
    )


_VENUES = [
    _Venue(
        name="binance",
        cache_file="binance_exchange_info.json",
        fresh_symbols=["BTCUSDT", "SOLUSDT"],
        build=lambda client, path, clock: BinanceKlinesAdapter(
            http_client=client, symbol_cache_path=path, wall_clock=clock
        ),
        client=lambda: BinanceSpotHttpClient(
            source_name="binance-test", cache_ttl_seconds=0.0, max_retries=0
        ),
        ok=_binance_ok,
        module="binance_klines",
        stale_warning=(
            "binance: exchangeInfo refresh failed (UpstreamUnavailableError); "
            "using the cached set from 2026-12-01"
        ),
    ),
    _Venue(
        name="coinbase",
        cache_file="coinbase_products.json",
        fresh_symbols=["BTC-USD", "SOL-USD"],
        build=lambda client, path, clock: CoinbaseAdapter(
            http_client=client, symbol_cache_path=path, wall_clock=clock
        ),
        client=lambda: CoinbaseHttpClient(
            source_name="coinbase-test", cache_ttl_seconds=0.0, max_retries=0
        ),
        ok=_coinbase_ok,
        module="coinbase",
        stale_warning=(
            "coinbase: /products refresh failed (UpstreamUnavailableError); "
            "using the cached set from 2026-12-01"
        ),
    ),
]


def _stale_symbols(venue: _Venue) -> list[str]:
    return ["ETHUSDT"] if venue.name == "binance" else ["ETH-USD"]


def _write_cache(path: Path, venue: _Venue) -> None:
    path.write_text(
        json.dumps(
            {
                "source": venue.name,
                "symbols": _stale_symbols(venue),
                "fetched_at": _CACHED_AT.isoformat(),
            }
        ),
        encoding="utf-8",
    )


def _adapter(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    venue: _Venue,
    *,
    now: datetime,
    respond: Callable[[], HttpResponse],
    cached: bool = True,
) -> tuple[Any, _Transport, Path]:
    path = tmp_path / venue.cache_file
    if cached:
        _write_cache(path, venue)
    client = venue.client()
    transport = _Transport(respond)
    monkeypatch.setattr(client, "_perform_request", transport)
    return venue.build(client, path, lambda: now), transport, path


def test_max_age_is_seven_days() -> None:
    assert timedelta(days=7) == SYMBOL_LIST_MAX_AGE


@pytest.mark.parametrize("venue", _VENUES, ids=lambda v: v.name)
def test_set_younger_than_seven_days_answers_without_network(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, venue: _Venue
) -> None:
    now = _CACHED_AT + SYMBOL_LIST_MAX_AGE - timedelta(seconds=1)
    adapter, transport, _ = _adapter(monkeypatch, tmp_path, venue, now=now, respond=venue.ok)

    assert adapter.known_symbols() == frozenset(_stale_symbols(venue))
    assert transport.urls == []


@pytest.mark.parametrize("venue", _VENUES, ids=lambda v: v.name)
def test_set_older_than_seven_days_is_refetched_and_rewritten(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, venue: _Venue
) -> None:
    now = _CACHED_AT + SYMBOL_LIST_MAX_AGE
    adapter, transport, path = _adapter(monkeypatch, tmp_path, venue, now=now, respond=venue.ok)

    assert adapter.known_symbols() == frozenset(venue.fresh_symbols)
    assert len(transport.urls) == 1
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "source": venue.name,
        "symbols": venue.fresh_symbols,
        "fetched_at": _SERVER_NOW.isoformat(),
    }
    # Memoized for the process: a second read does not refetch.
    assert adapter.known_symbols() == frozenset(venue.fresh_symbols)
    assert len(transport.urls) == 1


@pytest.mark.parametrize("venue", _VENUES, ids=lambda v: v.name)
def test_stale_set_is_kept_when_the_refetch_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    venue: _Venue,
    caplog: pytest.LogCaptureFixture,
) -> None:
    now = _CACHED_AT + timedelta(days=30)
    adapter, transport, path = _adapter(monkeypatch, tmp_path, venue, now=now, respond=_unavailable)
    before = path.read_text(encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        symbols = adapter.known_symbols()

    assert symbols == frozenset(_stale_symbols(venue))
    assert len(transport.urls) == 1
    assert path.read_text(encoding="utf-8") == before
    adapter_warnings = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING
        and r.name == f"market_analyser.data.adapters.{venue.module}"
    ]
    assert adapter_warnings == [venue.stale_warning]


@pytest.mark.parametrize("venue", _VENUES, ids=lambda v: v.name)
def test_no_cache_and_failing_upstream_is_an_empty_set(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, venue: _Venue
) -> None:
    adapter, transport, path = _adapter(
        monkeypatch, tmp_path, venue, now=_SERVER_NOW, respond=_unavailable, cached=False
    )

    assert adapter.known_symbols() == frozenset()
    assert len(transport.urls) == 1
    assert not path.exists()
    # The empty set is memoized: no re-probe of a dead upstream per call.
    assert adapter.known_symbols() == frozenset()
    assert len(transport.urls) == 1
