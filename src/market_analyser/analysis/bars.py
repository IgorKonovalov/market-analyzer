"""Bar-structure signals (Plan 0119).

- ``inside_bar``: the bar's range sits within the prior (mother) bar's range.
- ``double_inside``: two inside bars in a row, each inside its predecessor (the
  coil); the mother is the bar before the first inside bar.
- ``double_inside_break``: the first close beyond the double-inside mother's
  range, in the direction of the close.
- ``outside_bar``: a higher high and a lower low than the prior bar; direction
  from the close against the open.
- ``narrow_range``: the narrowest range of the last `NR_LOOKBACK` bars (NR7).
- ``equilibrium``: a lower swing high and a higher swing low together, the
  range narrowing into a consolidation.

An inside bar whose volume reaches `HOOK_VOLUME_RATIO` of its mother's carries
`volume_hook`. Each signal at bar `i` reads only `bars[0..=i]` (the
equilibrium's pivots are confirmed pivots, emitted at their confirming bar).
"""

from __future__ import annotations

from collections.abc import Sequence

from market_analyser.analysis.levels import swing_pivots
from market_analyser.analysis.types import BarSignal, BarSignalKind, Direction, Pivot
from market_analyser.data.types import Bar

DOUBLE_INSIDE_BARS = 2
NR_LOOKBACK = 7
HOOK_VOLUME_RATIO = 1.5
EQUILIBRIUM_PIVOT_WINGS = 2


def _is_inside(bar: Bar, mother: Bar) -> bool:
    return bar.high <= mother.high and bar.low >= mother.low


def _signal(
    kind: BarSignalKind,
    bars: Sequence[Bar],
    i: int,
    direction: Direction,
    mother_high: float,
    mother_low: float,
    volume_hook: bool = False,
) -> BarSignal:
    return BarSignal(
        kind=kind,
        bar_index=i,
        ts=bars[i].event_ts,
        direction=direction,
        mother_high=mother_high,
        mother_low=mother_low,
        volume_hook=volume_hook,
    )


def _close_direction(bar: Bar) -> Direction:
    if bar.close > bar.open:
        return "bullish"
    if bar.close < bar.open:
        return "bearish"
    return "neutral"


def _inside_signals(bars: Sequence[Bar]) -> list[BarSignal]:
    out: list[BarSignal] = []
    run = 0  # consecutive inside bars ending at i
    pending_mother: int | None = None  # double-inside mother awaiting its break
    for i in range(1, len(bars)):
        bar, prev = bars[i], bars[i - 1]
        if pending_mother is not None:
            mother = bars[pending_mother]
            if bar.close > mother.high or bar.close < mother.low:
                direction: Direction = "bullish" if bar.close > mother.high else "bearish"
                out.append(
                    _signal("double_inside_break", bars, i, direction, mother.high, mother.low)
                )
                pending_mother = None
        if _is_inside(bar, prev):
            run += 1
            hook = prev.volume > 0 and bar.volume >= HOOK_VOLUME_RATIO * prev.volume
            out.append(_signal("inside_bar", bars, i, "neutral", prev.high, prev.low, hook))
            if run == DOUBLE_INSIDE_BARS:
                mother_i = i - DOUBLE_INSIDE_BARS
                mother = bars[mother_i]
                out.append(_signal("double_inside", bars, i, "neutral", mother.high, mother.low))
                pending_mother = mother_i
        else:
            run = 0
            if bar.high > prev.high and bar.low < prev.low:
                out.append(
                    _signal("outside_bar", bars, i, _close_direction(bar), prev.high, prev.low)
                )
    return out


def _narrow_range_signals(bars: Sequence[Bar]) -> list[BarSignal]:
    out: list[BarSignal] = []
    for i in range(NR_LOOKBACK - 1, len(bars)):
        window = bars[i - NR_LOOKBACK + 1 : i]
        rng = bars[i].high - bars[i].low
        if all(rng < b.high - b.low for b in window):
            out.append(_signal("narrow_range", bars, i, "neutral", bars[i].high, bars[i].low))
    return out


def _equilibrium_signals(bars: Sequence[Bar]) -> list[BarSignal]:
    """A lower high and a higher low, emitted at the bar confirming whichever of
    the four pivots came last."""

    pivots = swing_pivots(bars, left=EQUILIBRIUM_PIVOT_WINGS, right=EQUILIBRIUM_PIVOT_WINGS)
    out: list[BarSignal] = []
    highs: list[Pivot] = []
    lows: list[Pivot] = []
    for p in pivots:
        (highs if p.kind == "high" else lows).append(p)
        if len(highs) < 2 or len(lows) < 2:
            continue
        h1, h2 = highs[-2], highs[-1]
        l1, l2 = lows[-2], lows[-1]
        # Only the pivot just added can complete a new equilibrium.
        if p not in (h2, l2):
            continue
        # The two swings must interleave: both lows fall inside the highs' span
        # or vice versa, so they describe one narrowing range.
        if (
            h2.price < h1.price
            and l2.price > l1.price
            and max(h1.bar_index, l1.bar_index) < min(h2.bar_index, l2.bar_index)
        ):
            out.append(
                _signal(
                    "equilibrium",
                    bars,
                    p.bar_index + EQUILIBRIUM_PIVOT_WINGS,
                    "neutral",
                    h1.price,
                    l1.price,
                )
            )
    return out


def detect_bar_signals(bars: Sequence[Bar]) -> list[BarSignal]:
    """Every bar-structure signal over `bars`, ordered by `(bar_index, kind)`."""

    signals = [*_inside_signals(bars), *_narrow_range_signals(bars), *_equilibrium_signals(bars)]
    signals.sort(key=lambda s: (s.bar_index, s.kind))
    return signals


__all__ = [
    "DOUBLE_INSIDE_BARS",
    "EQUILIBRIUM_PIVOT_WINGS",
    "HOOK_VOLUME_RATIO",
    "NR_LOOKBACK",
    "detect_bar_signals",
]
