"""Retests and failed breaks of a horizontal zone (Plan 0119, checklist item 5).

- Throwback: after an upside break, price returns to the broken resistance
  from above. Pullback: after a downside break, price returns to the lost
  support from below. The outcome is ``held`` once a close leaves the zone
  again in the break direction, ``failed`` once a close crosses the far edge,
  ``pending`` while price sits in the zone and ``none`` before it returns. The
  trend filter reports whether the SMA 200 slope agrees (a throwback with a
  rising SMA 200, a pullback with a falling one).
- Spring: a poke below the zone recaptured (a close back at or above the zone
  low) within `FALSE_BREAK_WINDOW` bars; a signal up. Upthrust: the mirror
  above; a signal down. Their stops: the recaptured edge plus the stop buffer,
  and the sweep extreme plus the buffer as the wider candidate.

Pure and trailing: a false break is emitted at its recapture bar and reads
nothing after it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from market_analyser.analysis import indicators as ind
from market_analyser.analysis.confirmation import close_beyond, volume_ratio
from market_analyser.analysis.ma_ladder import SLOPE_WINDOW, ma_slope
from market_analyser.analysis.types import BreakDirection, FalseBreak, Retest, Zone
from market_analyser.data.types import Bar

FALSE_BREAK_WINDOW = 3  # bars from the poke to the recapture, on the signal timeframe
HEAVY_POKE_RATIO = 1.5  # poke-bar volume over the prior-20 mean; reported, never a gate
STOP_BUFFER_PCT = 0.01  # the stop sits 1% beyond the zone's far edge
TREND_MA_PERIOD = 200


def stop_below(price: float, buffer_pct: float = STOP_BUFFER_PCT) -> float:
    """A long's stop `buffer_pct` below `price` (a zone edge or a sweep low)."""

    return price * (1.0 - buffer_pct)


def stop_above(price: float, buffer_pct: float = STOP_BUFFER_PCT) -> float:
    """A short's stop `buffer_pct` above `price`."""

    return price * (1.0 + buffer_pct)


def _trend_agrees(bars: Sequence[Bar], index: int, up: bool) -> bool | None:
    closes = [b.close for b in bars[: index + 1]]
    sma = ind.sma(closes, TREND_MA_PERIOD) if len(closes) >= TREND_MA_PERIOD else []
    slope = ma_slope(sma[-SLOPE_WINDOW - 1 :]) if sma else None
    if slope is None:
        return None
    return slope == ("rising" if up else "falling")


def first_break(
    bars: Sequence[Bar], zone: Zone, direction: BreakDirection, since: int = 0
) -> int | None:
    """The first close beyond the zone edge after a close that was not,
    searched from `since`."""

    for i in range(max(since, 1), len(bars)):
        if close_beyond(bars[i].close, zone, direction) and not close_beyond(
            bars[i - 1].close, zone, direction
        ):
            return i
    return None


def retest(
    bars: Sequence[Bar], zone: Zone, direction: BreakDirection, since: int = 0
) -> Retest | None:
    """The retest after the first break of `zone` in `direction` from `since`,
    ``None`` when nothing broke. Keyed on the first break, not the latest: a
    throwback that closes inside the zone and leaves it again is one retest of
    one break, while `confirmation.confirm_break` reads it as a failed break
    and a new one."""

    break_index = first_break(bars, zone, direction, since)
    if break_index is None:
        return None
    up = direction == "up"
    touch: int | None = None
    resolved: int | None = None
    outcome: Literal["none", "pending", "held", "failed"] = "none"
    for k in range(break_index + 1, len(bars)):
        bar = bars[k]
        if touch is None:
            if (up and bar.low <= zone.high) or (not up and bar.high >= zone.low):
                touch = k
                outcome = "pending"
            else:
                continue
        if (up and bar.close < zone.low) or (not up and bar.close > zone.high):
            outcome, resolved = "failed", k
            break
        if (up and bar.close > zone.high) or (not up and bar.close < zone.low):
            outcome, resolved = "held", k
            break
    agrees = _trend_agrees(bars, touch if touch is not None else len(bars) - 1, up)
    return Retest(
        kind="throwback" if up else "pullback",
        zone=zone,
        break_index=break_index,
        break_ts=bars[break_index].event_ts,
        touch_index=touch,
        touch_ts=bars[touch].event_ts if touch is not None else None,
        outcome=outcome,
        resolved_index=resolved,
        resolved_ts=bars[resolved].event_ts if resolved is not None else None,
        with_trend=agrees,
    )


def false_breaks(
    bars: Sequence[Bar], zone: Zone, window: int = FALSE_BREAK_WINDOW
) -> list[FalseBreak]:
    """Springs and upthrusts of `zone`, ordered by recapture bar."""

    out: list[FalseBreak] = []
    i = 1
    while i < len(bars):
        bar, prev = bars[i], bars[i - 1]
        spring = bar.low < zone.low and prev.close >= zone.low
        upthrust = bar.high > zone.high and prev.close <= zone.high
        if not (spring or upthrust):
            i += 1
            continue
        recapture: int | None = None
        for r in range(i, min(len(bars), i + window + 1)):
            if (spring and bars[r].close >= zone.low) or (upthrust and bars[r].close <= zone.high):
                recapture = r
                break
        if recapture is None:
            i += 1
            continue
        span = bars[i : recapture + 1]
        ratio = volume_ratio(bars, i)
        if spring:
            sweep = min(b.low for b in span)
            out.append(
                FalseBreak(
                    kind="spring",
                    direction="bullish",
                    zone=zone,
                    poke_index=i,
                    poke_ts=bar.event_ts,
                    recapture_index=recapture,
                    recapture_ts=bars[recapture].event_ts,
                    sweep_extreme=sweep,
                    poke_volume_ratio=ratio,
                    heavy_poke=ratio is not None and ratio >= HEAVY_POKE_RATIO,
                    stop=stop_below(zone.low),
                    wide_stop=stop_below(sweep),
                )
            )
        else:
            sweep = max(b.high for b in span)
            out.append(
                FalseBreak(
                    kind="upthrust",
                    direction="bearish",
                    zone=zone,
                    poke_index=i,
                    poke_ts=bar.event_ts,
                    recapture_index=recapture,
                    recapture_ts=bars[recapture].event_ts,
                    sweep_extreme=sweep,
                    poke_volume_ratio=ratio,
                    heavy_poke=ratio is not None and ratio >= HEAVY_POKE_RATIO,
                    stop=stop_above(zone.high),
                    wide_stop=stop_above(sweep),
                )
            )
        i = recapture + 1
    return out


__all__ = [
    "FALSE_BREAK_WINDOW",
    "HEAVY_POKE_RATIO",
    "STOP_BUFFER_PCT",
    "false_breaks",
    "first_break",
    "retest",
    "stop_above",
    "stop_below",
]
