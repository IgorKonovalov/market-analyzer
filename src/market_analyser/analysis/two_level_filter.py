"""The two-level filter (Plan 0119, checklist item 4).

The reference curriculum treats a diagonal (trendline) break as an alert only;
the trade triggers on the horizontal: the last lower high for a bullish
reversal, the last higher low for a bearish one. The state machine, read over
closes:

    idle --close through the trendline--> armed
    armed --close through the horizontal--> confirmed
    armed --close back through the trendline--> failed
    confirmed --close back through the horizontal--> failed

The trendline joins a run of at least `MIN_TOUCHES` successive lower highs
(higher lows) on close pivots of `PIVOT_WINGS` bars each side, anchored on the
run's first pivot and the latest pivot that keeps every pivot between them on
or inside the line and leaves `MIN_TOUCHES` pivots touching it. Pivots are
knowable only at their confirming bar, so the scan starts there. Pure,
trailing, deterministic.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from market_analyser.analysis.types import LineSeg, Pivot, PivotPoint, TwoLevelFilter
from market_analyser.data.types import Bar

PIVOT_WINGS = 2  # swing-pivot confirmation: 2 bars each side, on closes
MIN_TOUCHES = 3  # trendline minimum touches
TOUCH_BAND = 0.005  # a pivot within 0.5% of the line touches it

State = Literal["idle", "armed", "confirmed", "failed"]


def close_pivots(bars: Sequence[Bar], wings: int = PIVOT_WINGS) -> list[Pivot]:
    """Confirmed swing pivots on closes: a strict local max (min) of the close
    over `wings` bars each side, ordered by bar. `price` is the close."""

    out: list[Pivot] = []
    for j in range(wings, len(bars) - wings):
        neighbours = [b.close for b in (*bars[j - wings : j], *bars[j + 1 : j + wings + 1])]
        close = bars[j].close
        if close > max(neighbours):
            out.append(Pivot(bar_index=j, ts=bars[j].event_ts, price=close, kind="high"))
        if close < min(neighbours):
            out.append(Pivot(bar_index=j, ts=bars[j].event_ts, price=close, kind="low"))
    return out


def _line(a: Pivot, b: Pivot, x: int) -> float:
    return a.price + (b.price - a.price) * (x - a.bar_index) / (b.bar_index - a.bar_index)


def _runs(pivots: Sequence[Pivot], descending: bool) -> list[list[Pivot]]:
    """Maximal runs of strictly descending (ascending) consecutive pivots."""

    runs: list[list[Pivot]] = []
    for p in pivots:
        if runs and (p.price < runs[-1][-1].price if descending else p.price > runs[-1][-1].price):
            runs[-1].append(p)
        else:
            runs.append([p])
    return runs


def _fit(run: Sequence[Pivot], above: bool) -> tuple[int, int] | None:
    """The latest anchor `e` whose line from `run[0]` keeps the pivots between
    on or inside it, with its touch count; ``None`` if no end qualifies."""

    for e in range(len(run) - 1, MIN_TOUCHES - 2, -1):
        a, b = run[0], run[e]
        touches = 0
        inside = True
        for p in run[: e + 1]:
            line = _line(a, b, p.bar_index)
            band = TOUCH_BAND * line
            residual = p.price - line if above else line - p.price
            if residual > band:
                inside = False
                break
            if residual >= -band:
                touches += 1
        if inside and touches >= MIN_TOUCHES:
            return e, touches
    return None


def _latest_fit(pivots: Sequence[Pivot], bullish: bool) -> tuple[Pivot, Pivot, int] | None:
    """The trendline `(first anchor, last anchor, touches)` of the latest run
    of successive lower highs (higher lows) that fits, or ``None``."""

    for run in reversed(_runs(pivots, descending=bullish)):
        if len(run) < MIN_TOUCHES:
            continue
        fit = _fit(run, above=bullish)
        if fit is not None:
            e, touches = fit
            return run[0], run[e], touches
    return None


def two_level_filter(
    bars: Sequence[Bar], direction: Literal["bullish", "bearish"]
) -> TwoLevelFilter | None:
    """The latest two-level setup in `direction`, or ``None`` when no trendline
    of `MIN_TOUCHES` successive lower highs (higher lows) has formed.

    Walks forward bar by bar. While idle, the trendline and the horizontal are
    refit from the pivots confirmed so far; from the diagonal break on they are
    frozen, so a lower high printed after the break cannot redraw the line it
    broke. A line whose first anchor follows the current setup's last event
    starts a new setup."""

    bullish = direction == "bullish"
    kind = "high" if bullish else "low"
    pivots = [p for p in close_pivots(bars) if p.kind == kind]

    def through(close: float, level: float) -> bool:
        return close > level if bullish else close < level

    line: tuple[Pivot, Pivot, int] | None = None
    horizontal: Pivot | None = None
    state: State = "idle"
    armed: int | None = None
    confirmed: int | None = None
    failed: int | None = None
    known_count = 0
    for k in range(len(bars)):
        known = [p for p in pivots if p.bar_index + PIVOT_WINGS <= k]
        if len(known) != known_count:
            known_count = len(known)
            fit = _latest_fit(known, bullish)
            last_event = failed if failed is not None else confirmed
            if fit is not None and (
                state == "idle" or (last_event is not None and fit[0].bar_index > last_event)
            ):
                if state != "idle" or line is None or fit[:2] != line[:2]:
                    state, armed, confirmed, failed = "idle", None, None, None
                line = fit
            if state == "idle" and line is not None:
                after = [p for p in known if p.bar_index >= line[1].bar_index]
                horizontal = after[-1]
        if line is None or horizontal is None or k < line[1].bar_index + PIVOT_WINGS:
            continue
        a, b, _ = line
        close = bars[k].close
        level = _line(a, b, k)
        if state == "idle":
            if through(close, level):
                state, armed = "armed", k
                if through(close, horizontal.price):
                    state, confirmed = "confirmed", k
        elif state == "armed":
            if through(close, horizontal.price):
                state, confirmed = "confirmed", k
            elif not through(close, level):
                state, failed = "failed", k
        elif state == "confirmed" and not through(close, horizontal.price):
            state, failed = "failed", k

    if line is None or horizontal is None:
        return None
    a, b, touches = line
    known_at = min(horizontal.bar_index + PIVOT_WINGS, len(bars) - 1)
    return TwoLevelFilter(
        direction=direction,
        state=state,
        trendline=LineSeg(
            start=PivotPoint(ts=a.ts, price=a.price),
            end=PivotPoint(ts=b.ts, price=b.price),
            role="upper_trendline" if bullish else "lower_trendline",
        ),
        touches=touches,
        horizontal_level=horizontal.price,
        horizontal_ts=bars[known_at].event_ts,
        armed_index=armed,
        armed_ts=bars[armed].event_ts if armed is not None else None,
        confirmed_index=confirmed,
        confirmed_ts=bars[confirmed].event_ts if confirmed is not None else None,
        failed_index=failed,
        failed_ts=bars[failed].event_ts if failed is not None else None,
    )


__all__ = ["MIN_TOUCHES", "PIVOT_WINGS", "TOUCH_BAND", "close_pivots", "two_level_filter"]
