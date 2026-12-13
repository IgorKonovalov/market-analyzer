"""Binance USDⓈ-M leverage brackets: the maintenance-margin tier table per symbol.

`GET /fapi/v1/leverageBracket` is a USER_DATA endpoint, so the request is signed
(HMAC-SHA256 over the query string, `X-MBX-APIKEY` header). It is fetched only when
the read-only key pair resolves; without it the caller uses the bundled table and
labels the liquidation an estimate. The key pair is injected as a callable so a key
saved in Settings takes effect without a restart; the data layer never reads the
environment itself.

The table changes rarely, and the signed query carries a timestamp, so the HTTP
client's params-keyed cache cannot serve it: this adapter keeps its own per-symbol
cache with a one-day TTL.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from market_analyser.data._http import ResilientHttpClient, ResilientHttpError
from market_analyser.data.adapters.binance_derivatives import BinanceFuturesHttpClient
from market_analyser.data.types import MarginTier

_URL = "https://fapi.binance.com/fapi/v1/leverageBracket"
_SOURCE = "binance-leverage-brackets"
_TTL_SECONDS = 86_400.0
# Binance rejects a signed request whose timestamp is older than recvWindow ms.
_RECV_WINDOW_MS = 10_000

Credentials = tuple[str, str]


class TierTableError(Exception):
    """A tier table could not be fetched or broke shape; the caller falls back to
    the bundled table."""


class BinanceLeverageBracketsAdapter:
    def __init__(
        self,
        credentials: Callable[[], Credentials | None],
        http_client: ResilientHttpClient | None = None,
        *,
        wall_clock_ms: Callable[[], int] = lambda: int(time.time() * 1000),
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._credentials = credentials
        self._http = http_client or BinanceFuturesHttpClient(
            source_name=_SOURCE, cache_ttl_seconds=0.0, max_retries=2
        )
        self._wall_clock_ms = wall_clock_ms
        self._monotonic = monotonic
        self._cache: dict[str, tuple[float, tuple[MarginTier, ...]]] = {}

    def available(self) -> bool:
        return self._credentials() is not None

    def tiers(self, symbol: str) -> tuple[MarginTier, ...] | None:
        """The tier table for a USDⓈ-M symbol (`BTCUSDT`), or `None` when no read
        key is configured. Raises `TierTableError` on a failed or malformed fetch."""

        creds = self._credentials()
        if creds is None:
            return None
        hit = self._cache.get(symbol)
        now = self._monotonic()
        if hit is not None and now - hit[0] < _TTL_SECONDS:
            return hit[1]
        api_key, api_secret = creds
        query = urlencode(
            {
                "symbol": symbol,
                "recvWindow": _RECV_WINDOW_MS,
                "timestamp": self._wall_clock_ms(),
            }
        )
        signature = hmac.new(api_secret.encode(), query.encode(), hashlib.sha256).hexdigest()
        try:
            response = self._http.get(
                f"{_URL}?{query}&signature={signature}",
                headers={"X-MBX-APIKEY": api_key},
                expect_json=True,
            )
            payload = response.json()
        except (ResilientHttpError, ValueError) as err:
            raise TierTableError(f"binance leverage brackets for {symbol}: {err}") from err
        tiers = _parse(payload, symbol)
        self._cache[symbol] = (now, tiers)
        return tiers


def _parse(payload: Any, symbol: str) -> tuple[MarginTier, ...]:
    # With `symbol` set the endpoint has answered both a one-element list and a bare
    # object over time; accept either.
    entry: Any = payload
    if isinstance(payload, list):
        entry = next(
            (e for e in payload if isinstance(e, dict) and e.get("symbol") == symbol), None
        )
    if not isinstance(entry, dict) or not isinstance(entry.get("brackets"), list):
        raise TierTableError(f"binance leverage brackets for {symbol}: unexpected shape")
    tiers: list[MarginTier] = []
    try:
        for b in sorted(entry["brackets"], key=lambda b: float(b["notionalFloor"])):
            tiers.append(
                MarginTier(
                    notional_floor=float(b["notionalFloor"]),
                    mmr=float(b["maintMarginRatio"]),
                    maintenance_amount=float(b["cum"]),
                )
            )
    except (KeyError, TypeError, ValueError) as err:
        raise TierTableError(f"binance leverage brackets for {symbol}: {err}") from err
    if not tiers or tiers[0].notional_floor != 0.0:
        raise TierTableError(f"binance leverage brackets for {symbol}: no floor-0 tier")
    return tuple(tiers)
