"""The moving-average ladder read (Plan 0119).

The reference curriculum reads trend from a fixed set of averages: the EMA 8
as the primary uptrend support (and downtrend underside), the SMA 20 and EMA 34
as the secondary support, the SMA 50 as the deeper mean-reversion average and
the SMA 200 as the trend line (above = uptrend, below = downtrend). The fan is
EMA 8 / EMA 34 / SMA 50, the short cross pair EMA 8 / EMA 34.

`ma_slope` is the shared slope rule (also used by `stages.py`): the sign of the
average's change over the slope window, ``flat`` when the change is under the
flat threshold per 10 bars. Pure, trailing, deterministic.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from market_analyser.analysis import indicators as ind
from market_analyser.analysis.types import MaLadder, MaLine, Slope
from market_analyser.data.types import Bar

# Defaults from the reviewed parameter table (owner phase 3).
SLOPE_WINDOW = 20  # sign of the MA's change over the last 20 bars
FLAT_PCT_PER_10_BARS = 0.01  # |change| under 1% per 10 bars is flat
FAN_WINDOW = 5  # bars over which fan gaps must widen (fanned) or narrow (flattening)

# (name, kind, period) in ladder order.
LADDER: tuple[tuple[str, Literal["ema", "sma"], int], ...] = (
    ("ema8", "ema", 8),
    ("sma20", "sma", 20),
    ("ema34", "ema", 34),
    ("sma50", "sma", 50),
    ("sma200", "sma", 200),
)


def ma_series(
    closes: Sequence[float], kind: Literal["ema", "sma"], period: int
) -> list[float | None]:
    return ind.ema(closes, period) if kind == "ema" else ind.sma(closes, period)


def slope_pct_per_10(series: Sequence[float | None], window: int = SLOPE_WINDOW) -> float | None:
    """The average's relative change over `window` bars, scaled to 10 bars.
    ``None`` when either end is undefined."""

    if len(series) <= window:
        return None
    now, then = series[-1], series[-1 - window]
    if now is None or then is None or then == 0:
        return None
    return (now - then) / then * 10.0 / window


def ma_slope(
    series: Sequence[float | None],
    window: int = SLOPE_WINDOW,
    flat_pct_per_10: float = FLAT_PCT_PER_10_BARS,
) -> Slope | None:
    """``rising`` / ``falling`` / ``flat`` per the slope rule, ``None`` if undefined."""

    rate = slope_pct_per_10(series, window)
    if rate is None:
        return None
    if abs(rate) < flat_pct_per_10:
        return "flat"
    return "rising" if rate > 0 else "falling"


def _fan_gaps(
    ema8: Sequence[float | None],
    ema34: Sequence[float | None],
    sma50: Sequence[float | None],
    i: int,
) -> tuple[float, float] | None:
    a, b, c = ema8[i], ema34[i], sma50[i]
    if a is None or b is None or c is None:
        return None
    return (a - b, b - c)


def ma_ladder(bars: Sequence[Bar]) -> MaLadder:
    """The ladder read at the last bar. Requires at least one bar."""

    if not bars:
        raise ValueError("ma_ladder requires at least one bar")
    closes = [b.close for b in bars]
    close = closes[-1]
    series = {name: ma_series(closes, kind, period) for name, kind, period in LADDER}

    lines: list[MaLine] = []
    for name, _, _ in LADDER:
        value = series[name][-1]
        if value is None:
            continue
        lines.append(
            MaLine(
                name=name,
                value=value,
                slope=ma_slope(series[name]),
                distance_pct=(close - value) / value,
                price_above=close > value,
            )
        )
    by_name = {line.name: line for line in lines}

    stack: Literal["bullish", "bearish", "mixed"] | None = None
    fanned = False
    flattening = False
    gaps_now = _fan_gaps(series["ema8"], series["ema34"], series["sma50"], -1)
    if gaps_now is not None:
        if gaps_now[0] > 0 and gaps_now[1] > 0:
            stack = "bullish"
        elif gaps_now[0] < 0 and gaps_now[1] < 0:
            stack = "bearish"
        else:
            stack = "mixed"
        then = len(bars) - 1 - FAN_WINDOW
        gaps_then = (
            _fan_gaps(series["ema8"], series["ema34"], series["sma50"], then) if then >= 0 else None
        )
        if gaps_then is not None:
            widening = all(abs(n) > abs(t) for n, t in zip(gaps_now, gaps_then, strict=True))
            narrowing = all(abs(n) < abs(t) for n, t in zip(gaps_now, gaps_then, strict=True))
            fanned = stack != "mixed" and widening
            flattening = narrowing
    ema8_line = by_name.get("ema8")
    if ema8_line is not None and ema8_line.slope == "flat":
        flattening = True

    sma200 = by_name.get("sma200")
    sma50 = by_name.get("sma50")
    trend_state: Literal["uptrend", "downtrend"] | None = None
    trend_tier: Literal["bullish", "neutral", "bearish"] | None = None
    if sma200 is not None:
        trend_state = "uptrend" if sma200.price_above else "downtrend"
    if sma200 is not None and sma200.price_above:
        trend_tier = "bullish"
    elif sma50 is not None:
        trend_tier = "neutral" if sma50.price_above else "bearish"

    short_cross: Literal["bullish", "bearish"] | None = None
    ema34_line = by_name.get("ema34")
    if ema8_line is not None and ema34_line is not None and ema8_line.value != ema34_line.value:
        short_cross = "bullish" if ema8_line.value > ema34_line.value else "bearish"

    below = [line for line in lines if line.value < close]
    above = [line for line in lines if line.value > close]
    return MaLadder(
        lines=lines,
        stack=stack,
        fanned=fanned,
        flattening=flattening,
        trend_state=trend_state,
        trend_tier=trend_tier,
        short_cross=short_cross,
        nearest_support=max(below, key=lambda line: line.value, default=None),
        nearest_resistance=min(above, key=lambda line: line.value, default=None),
    )


__all__ = [
    "FAN_WINDOW",
    "FLAT_PCT_PER_10_BARS",
    "LADDER",
    "SLOPE_WINDOW",
    "ma_ladder",
    "ma_series",
    "ma_slope",
    "slope_pct_per_10",
]
