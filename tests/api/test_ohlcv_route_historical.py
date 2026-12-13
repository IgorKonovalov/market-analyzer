"""Plan 0031 phase 1 — route-level integration test (the deterministic e2e gate).

The bug Plan 0031 fixed was a fetcher collapsing the requested ``[start, end]``
window to a now-relative range, so a window ending in the past returned only a
handful of now-clustered bars. The adapter/provider unit tests prove each layer
in isolation; this test proves the whole chain threads the real absolute window
end-to-end:

    GET /ohlcv -> get_ohlcv -> _coverage_gaps -> BinanceKlinesAdapter.fetch_ohlcv
               -> /api/v3/klines

It builds the real FastAPI app via ``create_app`` wired with a real
``DefaultMarketDataProvider`` over an empty in-memory ``BarRepository`` and a
real ``BinanceKlinesAdapter`` whose only seam is the HTTP transport (the Yahoo
adapter this suite originally drove was removed in Plan 0118). The transport
records the window it was asked for and serves synthetic daily klines spanning
a window that ends ~1 year ago. Deterministic and offline — no real network.
"""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from market_analyser.api.app import create_app
from market_analyser.data._http import HttpResponse
from market_analyser.data.adapters.binance_klines import (
    BinanceKlinesAdapter,
    BinanceSpotHttpClient,
)
from market_analyser.data.default_provider import DefaultMarketDataProvider
from market_analyser.persistence.engine import (
    apply_migrations,
    make_engine,
    make_session_factory,
)
from market_analyser.persistence.repository import BarRepository

SECRET = "test-secret"
_AUTH = {"Authorization": f"Bearer {SECRET}"}
_SYMBOL = "BTCUSDT"

# A window whose `end` is well in the past: the exact shape Plan 0030's
# scroll-left backward paging requests, and the case the bug produced a
# ~11-bar now-anchored remnant for.
_WINDOW_START = datetime(2024, 6, 3, tzinfo=UTC)
_WINDOW_END = datetime(2025, 6, 3, tzinfo=UTC)
_DAY_MS = 86_400_000


@pytest.fixture
def repo() -> Iterator[BarRepository]:
    engine = make_engine(":memory:")
    apply_migrations(engine)
    yield BarRepository(make_session_factory(engine))
    engine.dispose()


def _daily_kline(ts: datetime) -> list[Any]:
    """One daily kline in the documented 12-element wire shape."""
    open_ms = int(ts.timestamp() * 1000)
    return [
        open_ms,
        "100.0",
        "102.0",
        "99.0",
        "101.0",
        "1000000.0",
        open_ms + _DAY_MS - 1,
        "0",
        0,
        "0",
        "0",
        "0",
    ]


def _window_klines(start: datetime, end: datetime) -> list[list[Any]]:
    """One synthetic daily kline per calendar day across the full ``[start, end]``
    window."""
    days = (end.date() - start.date()).days + 1
    return [_daily_kline(start + timedelta(days=i)) for i in range(days)]


class _KlinesTransport:
    """Serves `/api/v3/klines` from a fixed list filtered to `[startTime,
    endTime]` (an empty page ends the adapter's pagination walk), recording
    every request's query."""

    def __init__(self, klines: list[list[Any]]) -> None:
        self._klines = klines
        self.requests: list[dict[str, str]] = []

    def __call__(
        self, method: str, url: str, body: Any, headers: Any, *, proxy: Any
    ) -> HttpResponse:
        assert "klines" in url, f"unexpected non-klines request: {url}"
        raw = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        query = {k: v[0] for k, v in raw.items()}
        self.requests.append(query)
        start_ms, end_ms = int(query["startTime"]), int(query["endTime"])
        payload = [k for k in self._klines if start_ms <= int(k[0]) <= end_ms]
        return HttpResponse(
            status_code=200, headers={}, body=json.dumps(payload).encode(), elapsed_seconds=0.0
        )


class _StaticTransport:
    """Answers every request with one fixed response."""

    def __init__(self, status_code: int, headers: dict[str, str] | None = None) -> None:
        self._status = status_code
        self._headers = headers or {}

    def __call__(
        self, method: str, url: str, body: Any, headers: Any, *, proxy: Any
    ) -> HttpResponse:
        return HttpResponse(
            status_code=self._status, headers=self._headers, body=b"", elapsed_seconds=0.0
        )


def _client_over_transport(
    repo: BarRepository,
    transport: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> TestClient:
    cache = tmp_path / "binance_exchange_info.json"
    cache.write_text(
        json.dumps(
            {"source": "binance", "symbols": [_SYMBOL], "fetched_at": "2026-06-10T00:00:00+00:00"}
        ),
        encoding="utf-8",
    )
    client = BinanceSpotHttpClient(source_name="binance", cache_ttl_seconds=0.0, max_retries=0)
    monkeypatch.setattr(client, "_perform_request", transport)
    binance = BinanceKlinesAdapter(http_client=client, symbol_cache_path=cache)
    provider = DefaultMarketDataProvider(binance=binance, bar_repository=repo)
    return TestClient(create_app(secret=SECRET, provider=provider))


def _get_ohlcv(
    client: TestClient,
    start: datetime,
    end: datetime,
    *,
    timeframe: str = "1d",
) -> Any:
    return client.get(
        "/ohlcv",
        params={
            "symbol": _SYMBOL,
            "timeframe": timeframe,
            "start": start.isoformat(),
            "end": end.isoformat(),
        },
        headers=_AUTH,
    )


def test_past_window_ohlcv_route_returns_full_window_and_threads_absolute_window(
    repo: BarRepository, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    klines = _window_klines(_WINDOW_START, _WINDOW_END)
    transport = _KlinesTransport(klines)
    client = _client_over_transport(repo, transport, monkeypatch, tmp_path)

    response = _get_ohlcv(client, _WINDOW_START, _WINDOW_END)

    assert response.status_code == 200, response.text
    payload = response.json()

    # (a) The response carries the FULL past window's bars — every in-window
    # kline, not a now-anchored remnant.
    assert len(payload) == len(klines)
    assert payload[0]["event_ts"].startswith("2024-06-03")
    assert payload[-1]["event_ts"].startswith("2025-06-03")
    assert all(bar["source"] == "binance" for bar in payload)

    # (b) The wire saw the ABSOLUTE [start, end] window — the regression guard.
    # An empty cache makes the whole window a single gap, so the first klines
    # request spans the requested window exactly (UTC epoch ms).
    first = transport.requests[0]
    assert first["startTime"] == str(int(_WINDOW_START.timestamp() * 1000))
    assert first["endTime"] == str(int(_WINDOW_END.timestamp() * 1000))


def test_past_window_ohlcv_route_persists_fetched_bars(
    repo: BarRepository, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A past-ending window backed by an empty cache drives a gap-fetch whose bars
    are upserted into the cache, so a second identical request is served from the
    cache with no further fetch (proving the gap-fetch actually landed)."""
    klines = _window_klines(_WINDOW_START, _WINDOW_END)
    transport = _KlinesTransport(klines)
    client = _client_over_transport(repo, transport, monkeypatch, tmp_path)

    first = _get_ohlcv(client, _WINDOW_START, _WINDOW_END)
    assert first.status_code == 200, first.text
    assert len(first.json()) == len(klines)
    requests_after_first = len(transport.requests)
    assert requests_after_first >= 1

    second = _get_ohlcv(client, _WINDOW_START, _WINDOW_END)
    assert second.status_code == 200, second.text
    assert len(second.json()) == len(klines)
    # The fetched bars were upserted: the dense daily cache covers the window with
    # no gap over the fetch threshold, so the second request makes no new fetch.
    assert len(transport.requests) == requests_after_first


# -- Plan 0031 phase 2 (finding M1): typed UpstreamDataError -> HTTP status -----
#
# Each test drives the REAL DefaultMarketDataProvider+BinanceKlinesAdapter chain
# via the transport seam — NOT a hand-injected typed error the real path never
# produces (the adapter classifies the HTTP failure into the typed taxonomy). It
# proves the route maps the kinds the real chain actually raises.


def test_upstream_unavailable_returns_502(
    repo: BarRepository, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A 5xx that exhausts the resilient client -> adapter classifies as
    # UpstreamUnavailableError -> 502 (not the 500 the unmapped taxonomy produced).
    client = _client_over_transport(repo, _StaticTransport(503), monkeypatch, tmp_path)
    response = _get_ohlcv(client, _WINDOW_START, _WINDOW_END)
    assert response.status_code == 502, response.text
    assert "binance" in response.json()["detail"]


def test_rate_limited_returns_429_with_retry_after(
    repo: BarRepository, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # HTTP 429 -> adapter RateLimitedError carrying Retry-After -> 429 + header.
    transport = _StaticTransport(429, {"Retry-After": "60"})
    client = _client_over_transport(repo, transport, monkeypatch, tmp_path)
    response = _get_ohlcv(client, _WINDOW_START, _WINDOW_END)
    assert response.status_code == 429, response.text
    assert response.headers["Retry-After"] == "60"


def test_unknown_symbol_at_leading_edge_returns_404(
    repo: BarRepository, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # An empty upstream response for a NOW-ending window is an unknown symbol
    # (ADR-0033 recency gate) -> 404. Freeze the provider's `_now` so the window
    # end sits exactly at the leading edge deterministically.
    frozen = datetime(2026, 6, 3, tzinfo=UTC)
    monkeypatch.setattr("market_analyser.data.default_provider._now", lambda: frozen)

    client = _client_over_transport(repo, _KlinesTransport([]), monkeypatch, tmp_path)
    response = _get_ohlcv(client, frozen - timedelta(days=30), frozen)
    assert response.status_code == 404, response.text


def test_empty_historical_window_returns_200_empty(
    repo: BarRepository, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # ADR-0033: an empty response for a strictly-HISTORICAL window is end-of-history,
    # not an unknown symbol -> 200 `[]`. This is the case Plan 0030's backward paging
    # hits at the start of a symbol's listing; the renderer reads `[]` as
    # `reachedStart` (no error chip). `_WINDOW_END` is ~1y in the past, so the real
    # `_now` makes the window historical without freezing the clock.
    client = _client_over_transport(repo, _KlinesTransport([]), monkeypatch, tmp_path)
    response = _get_ohlcv(client, _WINDOW_START, _WINDOW_END)
    assert response.status_code == 200, response.text
    assert response.json() == []
