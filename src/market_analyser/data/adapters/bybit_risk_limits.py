"""Bybit UTA linear risk limits: the maintenance-margin tier table per symbol.

`GET /v5/market/risk-limit` is public. Each row carries the tier's upper bound
(`riskLimitValue`), its maintenance-margin rate and, on newer responses, the
`mmDeduction` that keeps the maintenance margin continuous; the floor of a tier is
the previous tier's cap. When `mmDeduction` is blank it is derived the same way
Bybit defines it: `amount[n] = amount[n-1] + floor[n] * (mmr[n] - mmr[n-1])`.
Cached per symbol for a day.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from market_analyser.data._http import ResilientHttpClient, ResilientHttpError
from market_analyser.data.adapters.binance_leverage_brackets import TierTableError
from market_analyser.data.types import MarginTier

_URL = "https://api.bybit.com/v5/market/risk-limit"
_SOURCE = "bybit-risk-limits"
_TTL_SECONDS = 86_400.0


class BybitRiskLimitsAdapter:
    def __init__(
        self,
        http_client: ResilientHttpClient | None = None,
        *,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http_client or ResilientHttpClient(
            source_name=_SOURCE, cache_ttl_seconds=0.0, max_retries=2
        )
        self._monotonic = monotonic
        self._cache: dict[str, tuple[float, tuple[MarginTier, ...]]] = {}

    def tiers(self, symbol: str) -> tuple[MarginTier, ...]:
        """The tier table for a linear symbol (`BTCUSDT`). Raises `TierTableError`
        on a failed or malformed fetch."""

        hit = self._cache.get(symbol)
        now = self._monotonic()
        if hit is not None and now - hit[0] < _TTL_SECONDS:
            return hit[1]
        try:
            payload = self._http.get(
                _URL, params={"category": "linear", "symbol": symbol}, expect_json=True
            ).json()
        except (ResilientHttpError, ValueError) as err:
            raise TierTableError(f"bybit risk limits for {symbol}: {err}") from err
        tiers = _parse(payload, symbol)
        self._cache[symbol] = (now, tiers)
        return tiers


def _parse(payload: Any, symbol: str) -> tuple[MarginTier, ...]:
    if not isinstance(payload, dict) or payload.get("retCode") != 0:
        raise TierTableError(f"bybit risk limits for {symbol}: non-zero retCode")
    rows = (payload.get("result") or {}).get("list")
    if not isinstance(rows, list) or not rows:
        raise TierTableError(f"bybit risk limits for {symbol}: empty list")
    tiers: list[MarginTier] = []
    try:
        ordered = sorted(
            (r for r in rows if r.get("symbol") == symbol),
            key=lambda r: float(r["riskLimitValue"]),
        )
        floor = 0.0
        amount = 0.0
        prev_mmr: float | None = None
        for r in ordered:
            mmr = float(r["maintenanceMargin"])
            if prev_mmr is not None:
                amount += floor * (mmr - prev_mmr)
            deduction = r.get("mmDeduction")
            stated = float(deduction) if deduction not in (None, "") else amount
            tiers.append(MarginTier(notional_floor=floor, mmr=mmr, maintenance_amount=stated))
            floor = float(r["riskLimitValue"])
            prev_mmr = mmr
    except (KeyError, TypeError, ValueError, AttributeError) as err:
        raise TierTableError(f"bybit risk limits for {symbol}: {err}") from err
    if not tiers:
        raise TierTableError(f"bybit risk limits for {symbol}: no rows for the symbol")
    return tuple(tiers)
