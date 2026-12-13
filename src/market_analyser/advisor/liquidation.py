"""Isolated-margin liquidation price for Binance USDⓈ-M and Bybit UTA (Plan 0118).

Both venues tier the maintenance-margin rate (MMR) by position notional. A tier is
`(notional_floor, mmr, maintenance_amount)`; the maintenance amount (Binance
"cum", Bybit "mm deduction") makes the MMR step continuous across tiers, so it is
derived here from the floors and rates rather than tabulated:

    amount[0] = 0
    amount[n] = amount[n-1] + floor[n] * (mmr[n] - mmr[n-1])

Formulas, one-way mode, a single isolated position, no extra margin added:

- **Binance USDⓈ-M** (the exchange's published formula, isolated wallet balance
  WB = notional / leverage, Side = +1 long / -1 short, Q = size, EP = entry):
  `LP = (WB + amount - Side*Q*EP) / (Q*MMR - Side*Q)`.
- **Bybit UTA**: `LP = EP - (IM - MM) / Q` for a long, `EP + (IM - MM) / Q` for a
  short, with IM = notional / leverage and MM = notional * MMR - amount. Bybit adds
  the fee to close to the position margin; that fee is left out, so this figure is
  slightly conservative.

The tier is chosen by the entry notional. Cross margin has no per-position
liquidation price (it depends on the whole wallet); callers return `None` there.

The bundled tables below are a snapshot, labelled `estimate` wherever they are used.
Exchange-fetched tables (phase 4 adapters) replace them per symbol; an
exchange-reported liquidation price beats both.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

LiquidationVenue = Literal["binance_usdm", "bybit_uta"]


@dataclass(frozen=True)
class MarginTier:
    """One maintenance-margin tier: applies from `notional_floor` (inclusive)."""

    notional_floor: float
    mmr: float
    maintenance_amount: float


def build_tiers(floors_and_rates: Sequence[tuple[float, float]]) -> tuple[MarginTier, ...]:
    """Tiers from `(notional_floor, mmr)` pairs in ascending floor order, with the
    maintenance amount derived so the maintenance margin is continuous."""

    tiers: list[MarginTier] = []
    amount = 0.0
    prev_mmr: float | None = None
    for floor, mmr in floors_and_rates:
        if prev_mmr is not None:
            amount += floor * (mmr - prev_mmr)
        tiers.append(MarginTier(notional_floor=floor, mmr=mmr, maintenance_amount=amount))
        prev_mmr = mmr
    if not tiers or tiers[0].notional_floor != 0.0:
        raise ValueError("a tier table starts at notional 0")
    return tuple(tiers)


# Binance USDⓈ-M BTCUSDT leverage brackets (snapshot). Other symbols fall back to
# `_GENERIC_ALT`, a conservative approximation of the alt-coin brackets.
_BINANCE_BTCUSDT = build_tiers(
    [
        (0.0, 0.004),
        (50_000.0, 0.005),
        (500_000.0, 0.01),
        (8_000_000.0, 0.025),
        (50_000_000.0, 0.05),
        (80_000_000.0, 0.10),
        (100_000_000.0, 0.125),
        (200_000_000.0, 0.15),
        (300_000_000.0, 0.25),
    ]
)
_BINANCE_ETHUSDT = build_tiers(
    [
        (0.0, 0.005),
        (50_000.0, 0.0065),
        (600_000.0, 0.01),
        (3_000_000.0, 0.02),
        (12_000_000.0, 0.05),
        (50_000_000.0, 0.10),
        (65_000_000.0, 0.125),
        (150_000_000.0, 0.15),
        (320_000_000.0, 0.25),
    ]
)
_BYBIT_BTCUSDT = build_tiers(
    [
        (0.0, 0.005),
        (2_000_000.0, 0.01),
        (10_000_000.0, 0.02),
        (20_000_000.0, 0.03),
        (40_000_000.0, 0.05),
    ]
)
_BYBIT_ETHUSDT = build_tiers(
    [
        (0.0, 0.005),
        (1_000_000.0, 0.01),
        (5_000_000.0, 0.02),
        (10_000_000.0, 0.03),
    ]
)
_GENERIC_ALT = build_tiers(
    [
        (0.0, 0.01),
        (5_000.0, 0.015),
        (25_000.0, 0.025),
        (100_000.0, 0.05),
        (250_000.0, 0.10),
        (1_000_000.0, 0.125),
        (5_000_000.0, 0.25),
    ]
)

BUNDLED_TIERS: Mapping[LiquidationVenue, Mapping[str, tuple[MarginTier, ...]]] = {
    "binance_usdm": {"BTCUSDT": _BINANCE_BTCUSDT, "ETHUSDT": _BINANCE_ETHUSDT},
    "bybit_uta": {"BTCUSDT": _BYBIT_BTCUSDT, "ETHUSDT": _BYBIT_ETHUSDT},
}


def perp_symbol(symbol: str) -> str:
    """The linear-perp contract symbol for a chart symbol: `BTC-USD` / `BTCUSD` /
    `BTCUSDT` all map to `BTCUSDT` (USDT-margined linear perps on both venues)."""

    s = symbol.upper().replace("-", "").replace("/", "")
    if s.endswith("USDT"):
        return s
    if s.endswith("USDC"):
        return s[:-4] + "USDT"
    if s.endswith("USD"):
        return s[:-3] + "USDT"
    return s + "USDT"


def bundled_tiers(venue: LiquidationVenue, symbol: str) -> tuple[MarginTier, ...]:
    """The bundled table for `symbol` on `venue`, or the generic alt table."""

    return BUNDLED_TIERS[venue].get(perp_symbol(symbol), _GENERIC_ALT)


def tier_for(tiers: Sequence[MarginTier], notional: float) -> MarginTier:
    """The tier whose floor is the largest one at or below `notional`."""

    chosen = tiers[0]
    for tier in tiers:
        if notional >= tier.notional_floor:
            chosen = tier
        else:
            break
    return chosen


def isolated_liquidation_price(
    *,
    venue: LiquidationVenue,
    side: Literal["long", "short"],
    entry: float,
    size: float,
    leverage: float,
    tiers: Sequence[MarginTier],
) -> float:
    """The isolated-margin liquidation price; see the module docstring for formulas.
    Clamped at 0: a 1x long cannot be liquidated above zero."""

    if entry <= 0 or size <= 0 or leverage < 1:
        raise ValueError("entry and size must be > 0 and leverage >= 1")
    notional = entry * size
    tier = tier_for(tiers, notional)
    initial_margin = notional / leverage
    if venue == "binance_usdm":
        sign = 1.0 if side == "long" else -1.0
        numerator = initial_margin + tier.maintenance_amount - sign * size * entry
        denominator = size * tier.mmr - sign * size
        price = numerator / denominator
    else:
        maintenance = notional * tier.mmr - tier.maintenance_amount
        offset = (initial_margin - maintenance) / size
        price = entry - offset if side == "long" else entry + offset
    return max(price, 0.0)


__all__ = [
    "BUNDLED_TIERS",
    "LiquidationVenue",
    "MarginTier",
    "build_tiers",
    "bundled_tiers",
    "isolated_liquidation_price",
    "perp_symbol",
    "tier_for",
]
