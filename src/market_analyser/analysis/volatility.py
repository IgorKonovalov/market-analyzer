"""Deterministic volatility reads and the rule-based trend x volatility regime label.

Every series is the input length with a leading run of ``None`` where the measure is
undefined, the `analysis/indicators.py` convention: ``result[i]`` reads only
``bars[0..=i]``, so truncating the future never changes the past.

* `ewma_vol_series`: RiskMetrics EWMA of per-bar log returns,
  ``sigma2[i] = lam * sigma2[i-1] + (1 - lam) * r[i]**2``.
* `atr_pct_series`: ATR(14) as a fraction of close, the raw volatility measure.
* `atr_percentile_series` / `vol_level_series`: where today's ATR% sits in its own
  trailing window, and the ``low`` / ``normal`` / ``high`` tercile of that rank.
* `regime_label_series`: the `snapshot._classify_trend` trend (one trend definition in
  the codebase) crossed with a ``quiet`` / ``volatile`` split of ATR% at its trailing
  median.

Conditions only: these describe how much the market moves, never which way to trade.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from enum import StrEnum

from market_analyser.analysis import indicators as ind
from market_analyser.analysis.snapshot import _classify_trend
from market_analyser.analysis.types import Trend
from market_analyser.data.types import Bar

# RiskMetrics' daily decay.
DEFAULT_EWMA_LAMBDA = 0.94

# Same parameterisation as the rest of the analyst surface (snapshot, levels).
ATR_PERIOD = 14
ADX_PERIOD = 14

# The trailing window ATR% is ranked against, and the minimum number of defined readings
# before a rank (and so a state) exists.
VOL_PERCENTILE_WINDOW = 90
VOL_SPLIT_PERCENTILE = 50.0  # regime axis: above the median -> volatile
MIN_VOL_SAMPLE = 20

# Tercile bounds on the trailing percentile rank for `VolLevel`.
VOL_LEVEL_LOW_MAX = 100.0 / 3.0
VOL_LEVEL_HIGH_MIN = 200.0 / 3.0


class VolState(StrEnum):
    """The regime's two-state volatility axis."""

    QUIET = "quiet"
    VOLATILE = "volatile"


class VolLevel(StrEnum):
    """Three-state volatility level: the tercile of ATR%'s trailing percentile rank."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class RegimeState(StrEnum):
    """The product of the `Trend` axis and the `VolState` axis."""

    DOWN_QUIET = "down_quiet"
    DOWN_VOLATILE = "down_volatile"
    SIDEWAYS_QUIET = "sideways_quiet"
    SIDEWAYS_VOLATILE = "sideways_volatile"
    UP_QUIET = "up_quiet"
    UP_VOLATILE = "up_volatile"


_TREND_PREFIX: dict[Trend, str] = {
    Trend.UP: "up",
    Trend.DOWN: "down",
    Trend.SIDEWAYS: "sideways",
}


def compose_regime(trend: Trend, vol: VolState) -> RegimeState:
    """Combine the trend and volatility axes into a `RegimeState`."""

    return RegimeState(f"{_TREND_PREFIX[trend]}_{vol.value}")


def log_returns(closes: Sequence[float]) -> list[float | None]:
    """Per-bar log return ``ln(close[i] / close[i-1])``; ``None`` at bar 0 and wherever a
    non-positive close makes the log undefined."""

    out: list[float | None] = [None]
    for i in range(1, len(closes)):
        prev, cur = closes[i - 1], closes[i]
        out.append(math.log(cur / prev) if prev > 0.0 and cur > 0.0 else None)
    return out


def ewma_vol_series(
    rets: Sequence[float | None], lam: float = DEFAULT_EWMA_LAMBDA
) -> list[float | None]:
    """Per-bar EWMA volatility (not annualised), seeded from the first defined squared
    return. A ``None`` return carries the previous estimate forward. ``None`` until the
    recursion is seeded."""

    out: list[float | None] = [None] * len(rets)
    sigma2: float | None = None
    for i, r in enumerate(rets):
        if r is None:
            out[i] = math.sqrt(sigma2) if sigma2 is not None else None
            continue
        sigma2 = r * r if sigma2 is None else lam * sigma2 + (1.0 - lam) * r * r
        out[i] = math.sqrt(sigma2)
    return out


def atr_pct_series(bars: Sequence[Bar]) -> list[float | None]:
    """ATR(14) as a fraction of close, per bar. ``None`` while ATR is undefined or the
    close is non-positive."""

    atr = ind.atr(bars, ATR_PERIOD)
    out: list[float | None] = []
    for bar, a in zip(bars, atr, strict=True):
        out.append(a / bar.close if a is not None and bar.close > 0.0 else None)
    return out


def _trailing_window(atr_pct: Sequence[float | None], i: int) -> list[float]:
    """The defined ATR% readings of the last `VOL_PERCENTILE_WINDOW` bars ending at ``i``,
    the current one included."""

    return [v for v in atr_pct[max(0, i - VOL_PERCENTILE_WINDOW + 1) : i + 1] if v is not None]


def _percentile(sample: Sequence[float], pct: float) -> float:
    """The ``pct``-th percentile of a non-empty ``sample`` by linear interpolation between
    the two nearest ranks (numpy's default). ``pct`` in [0, 100]."""

    ordered = sorted(sample)
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return ordered[lo]
    frac = rank - lo
    return ordered[lo] * (1.0 - frac) + ordered[hi] * frac


def vol_state_series(atr_pct: Sequence[float | None]) -> list[VolState | None]:
    """``VOLATILE`` when ATR% exceeds the trailing median of its window, else ``QUIET``.
    ``None`` until `MIN_VOL_SAMPLE` readings exist."""

    out: list[VolState | None] = [None] * len(atr_pct)
    for i, cur in enumerate(atr_pct):
        if cur is None:
            continue
        window = _trailing_window(atr_pct, i)
        if len(window) < MIN_VOL_SAMPLE:
            continue
        threshold = _percentile(window, VOL_SPLIT_PERCENTILE)
        out[i] = VolState.VOLATILE if cur > threshold else VolState.QUIET
    return out


def atr_percentile_series(atr_pct: Sequence[float | None]) -> list[float | None]:
    """Percentile rank of today's ATR% in its trailing window: the share of readings at or
    below it, in (0, 100]. ``None`` until `MIN_VOL_SAMPLE` readings exist."""

    out: list[float | None] = [None] * len(atr_pct)
    for i, cur in enumerate(atr_pct):
        if cur is None:
            continue
        window = _trailing_window(atr_pct, i)
        if len(window) < MIN_VOL_SAMPLE:
            continue
        out[i] = 100.0 * sum(1 for v in window if v <= cur) / len(window)
    return out


def vol_level_series(atr_pct: Sequence[float | None]) -> list[VolLevel | None]:
    """The `VolLevel` tercile of `atr_percentile_series`."""

    out: list[VolLevel | None] = []
    for rank in atr_percentile_series(atr_pct):
        if rank is None:
            out.append(None)
        elif rank < VOL_LEVEL_LOW_MAX:
            out.append(VolLevel.LOW)
        elif rank > VOL_LEVEL_HIGH_MIN:
            out.append(VolLevel.HIGH)
        else:
            out.append(VolLevel.NORMAL)
    return out


def regime_label_series(bars: Sequence[Bar]) -> list[RegimeState | None]:
    """Per-bar regime: `_classify_trend(closes[0..=i], adx[i])` crossed with the
    `VolState`. ``None`` until the volatility axis is defined; the trend axis always is
    (it falls back to ``SIDEWAYS``)."""

    closes = [b.close for b in bars]
    adx = ind.adx(bars, ADX_PERIOD)
    vol_states = vol_state_series(atr_pct_series(bars))
    out: list[RegimeState | None] = [None] * len(bars)
    for i in range(len(bars)):
        vol = vol_states[i]
        if vol is None:
            continue
        adx_i = adx[i]
        adx_val = adx_i.adx if adx_i is not None else None
        trend = _classify_trend(closes[: i + 1], adx_val)
        out[i] = compose_regime(trend, vol)
    return out


__all__ = [
    "ADX_PERIOD",
    "ATR_PERIOD",
    "DEFAULT_EWMA_LAMBDA",
    "MIN_VOL_SAMPLE",
    "VOL_PERCENTILE_WINDOW",
    "RegimeState",
    "VolLevel",
    "VolState",
    "atr_pct_series",
    "atr_percentile_series",
    "compose_regime",
    "ewma_vol_series",
    "log_returns",
    "regime_label_series",
    "vol_level_series",
    "vol_state_series",
]
