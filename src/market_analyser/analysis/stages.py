"""Stage analysis 1-4 around the stage moving average (Plan 0119).

Stage 2 (advancing): the stage MA rising and the close above it. Stage 4
(declining): the MA falling and the close below it. A flat MA after an advance
is stage 3 (topping), after a decline stage 1 (basing). A close on the other
side of a still-sloped MA keeps the previous stage: a pullback below a rising
MA is not yet a top.

The stage MA is the 30-period SMA on 1w and the 210-period SMA on 1d (30
seven-day weeks); other timeframes have no stage read. Slope uses the shared
`ma_ladder.ma_slope` rule. Pure, trailing, deterministic.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from market_analyser.analysis import indicators as ind
from market_analyser.analysis.ma_ladder import SLOPE_WINDOW, ma_slope, slope_pct_per_10
from market_analyser.analysis.types import StageRead
from market_analyser.data.types import Bar

STAGE_MA_PERIOD: dict[str, int] = {"1w": 30, "1d": 210}

StageNum = Literal[1, 2, 3, 4]


def _next_stage(prev: StageNum | None, slope: str, above: bool) -> StageNum:
    if slope == "rising" and above:
        return 2
    if slope == "falling" and not above:
        return 4
    if slope == "flat":
        return 3 if prev in (2, 3) else 1
    # Close against a still-sloped MA: the stage has not changed yet.
    return prev if prev is not None else 1


def stage_series(bars: Sequence[Bar], period: int) -> list[StageNum | None]:
    """The stage at every bar (``None`` until the MA slope is defined). Each
    entry reads only `bars[0..=i]`."""

    closes = [b.close for b in bars]
    ma = ind.sma(closes, period)
    out: list[StageNum | None] = []
    prev: StageNum | None = None
    for i in range(len(bars)):
        value = ma[i]
        # The slope only needs the window's two ends; slicing keeps this O(n).
        slope = ma_slope(ma[max(0, i - SLOPE_WINDOW) : i + 1])
        if value is None or slope is None:
            out.append(None)
            continue
        prev = _next_stage(prev, slope, closes[i] > value)
        out.append(prev)
    return out


def stage(bars: Sequence[Bar], timeframe: str) -> StageRead | None:
    """The stage at the last bar, or ``None`` when the timeframe has no stage MA
    or the bars are too few for its slope."""

    period = STAGE_MA_PERIOD.get(timeframe)
    if period is None or not bars:
        return None
    stages = stage_series(bars, period)
    current = stages[-1]
    if current is None:
        return None
    since = len(stages) - 1
    while since > 0 and stages[since - 1] == current:
        since -= 1
    ma = ind.sma([b.close for b in bars], period)
    ma_value = ma[-1]
    slope = ma_slope(ma)
    rate = slope_pct_per_10(ma)
    if ma_value is None or slope is None or rate is None:  # pragma: no cover - guarded above
        return None
    return StageRead(
        stage=current,
        ma_period=period,
        ma_value=ma_value,
        slope=slope,
        slope_pct_per_10=rate,
        close_above=bars[-1].close > ma_value,
        since_index=since,
        since_ts=bars[since].event_ts,
    )


__all__ = ["STAGE_MA_PERIOD", "stage", "stage_series"]
