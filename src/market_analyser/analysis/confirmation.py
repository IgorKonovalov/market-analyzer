"""Break confirmation against a horizontal zone (Plan 0119, checklist item 3).

A level is a zone, ±1% of price by default or the span of its clustered
touches if wider. A break is confirmed by a close beyond the zone edge on the
working timeframe; a wick never counts. The curriculum's other filters are
reported beside the close rule and never replace it:

- N closes: consecutive closes beyond the edge from the break bar (default 2);
- percent filter: a close at least 3% beyond the level (level 100 -> 103);
- volume: break-bar volume at least 1.5x the mean of the prior 20 bars;
- failed move: a break that never travels 5% past the level.

All functions are pure over closed bars and read nothing after the last one.
"""

from __future__ import annotations

from collections.abc import Sequence

from market_analyser.analysis.types import BreakConfirmation, BreakDirection, Zone
from market_analyser.data.types import Bar

ZONE_HALF_WIDTH_PCT = 0.01
N_CLOSES = 2
PCT_FILTER = 0.03
VOLUME_RATIO_MIN = 1.5
VOLUME_LOOKBACK = 20
FAILED_MOVE_PCT = 0.05


def zone_around(
    level: float,
    touch_low: float | None = None,
    touch_high: float | None = None,
    half_width_pct: float = ZONE_HALF_WIDTH_PCT,
) -> Zone:
    """The zone for `level`: ±`half_width_pct` of it, widened to the touch span
    when the clustered touch extremes reach further."""

    low = level * (1.0 - half_width_pct)
    high = level * (1.0 + half_width_pct)
    if touch_low is not None:
        low = min(low, touch_low)
    if touch_high is not None:
        high = max(high, touch_high)
    return Zone(level=level, low=low, high=high)


def close_beyond(close: float, zone: Zone, direction: BreakDirection) -> bool:
    """Is `close` beyond the zone edge in `direction`?"""

    return close > zone.high if direction == "up" else close < zone.low


def n_closes_beyond(
    bars: Sequence[Bar], zone: Zone, direction: BreakDirection, start: int, n: int = N_CLOSES
) -> bool:
    """Did the `n` closes from `start` all sit beyond the zone edge?"""

    if start < 0 or start + n > len(bars):
        return False
    return all(close_beyond(bars[k].close, zone, direction) for k in range(start, start + n))


def pct_beyond(close: float, level: float, direction: BreakDirection) -> float:
    """Signed fraction the close sits past `level` in `direction`."""

    return (close - level) / level if direction == "up" else (level - close) / level


def pct_filter(
    close: float, level: float, direction: BreakDirection, pct: float = PCT_FILTER
) -> bool:
    return pct_beyond(close, level, direction) >= pct


def volume_ratio(bars: Sequence[Bar], index: int, lookback: int = VOLUME_LOOKBACK) -> float | None:
    """Volume of `bars[index]` over the mean of the `lookback` bars before it;
    ``None`` with too little history or a zero mean."""

    if index < lookback:
        return None
    prior = bars[index - lookback : index]
    mean = sum(b.volume for b in prior) / lookback
    if mean <= 0:
        return None
    return bars[index].volume / mean


def confirm_break(
    bars: Sequence[Bar],
    zone: Zone,
    direction: BreakDirection,
    since: int = 0,
) -> BreakConfirmation:
    """The confirmation state of the latest break of `zone` in `direction`.

    The break bar is the first close beyond the edge after a close that was not
    (searched from `since`). With several breaks, the latest one is read: a
    level that broke, failed and broke again reports the second break. A close
    back inside (or through the far edge) after the break is a failure.
    """

    start = max(since, 1)
    break_index: int | None = None
    for i in range(len(bars) - 1, start - 1, -1):
        if close_beyond(bars[i].close, zone, direction) and not close_beyond(
            bars[i - 1].close, zone, direction
        ):
            break_index = i
            break
    if break_index is None:
        return BreakConfirmation(
            direction=direction,
            zone=zone,
            state="pending",
            break_index=None,
            break_ts=None,
            failed_index=None,
            failed_ts=None,
            closes_beyond=0,
            two_closes=False,
            pct_beyond=None,
            pct_filter=False,
            volume_ratio=None,
            volume_confirmed=False,
            move_pct=None,
            failed_move=False,
        )

    closes = 0
    failed_index: int | None = None
    furthest_close = float("-inf")
    furthest_move = float("-inf")
    for k in range(break_index, len(bars)):
        bar = bars[k]
        if not close_beyond(bar.close, zone, direction):
            failed_index = k
            break
        closes += 1
        furthest_close = max(furthest_close, pct_beyond(bar.close, zone.level, direction))
        extreme = bar.high if direction == "up" else bar.low
        furthest_move = max(furthest_move, pct_beyond(extreme, zone.level, direction))
    ratio = volume_ratio(bars, break_index)
    return BreakConfirmation(
        direction=direction,
        zone=zone,
        state="failed" if failed_index is not None else "confirmed",
        break_index=break_index,
        break_ts=bars[break_index].event_ts,
        failed_index=failed_index,
        failed_ts=bars[failed_index].event_ts if failed_index is not None else None,
        closes_beyond=closes,
        two_closes=closes >= N_CLOSES,
        pct_beyond=furthest_close,
        pct_filter=furthest_close >= PCT_FILTER,
        volume_ratio=ratio,
        volume_confirmed=ratio is not None and ratio >= VOLUME_RATIO_MIN,
        move_pct=furthest_move,
        failed_move=furthest_move < FAILED_MOVE_PCT,
    )


__all__ = [
    "FAILED_MOVE_PCT",
    "N_CLOSES",
    "PCT_FILTER",
    "VOLUME_LOOKBACK",
    "VOLUME_RATIO_MIN",
    "ZONE_HALF_WIDTH_PCT",
    "close_beyond",
    "confirm_break",
    "n_closes_beyond",
    "pct_beyond",
    "pct_filter",
    "volume_ratio",
    "zone_around",
]
