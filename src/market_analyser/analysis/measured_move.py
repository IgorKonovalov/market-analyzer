"""Measured moves, obstacles and targets (Plan 0119, checklist item 7).

The measured move projects a pattern's height (or a flag's pole) from its
horizontal trigger. Crypto moves are projected on a log scale: the target
spans the same *ratio* the pattern did (a bullish pattern from `trigger -
height` to `trigger` projects to `trigger * trigger / (trigger - height)`);
the linear projection is reported beside it. The first key level between the
entry and the projection is the obstacle: it caps the first target and the
uncapped move becomes the second. With no measured move the first target is
the nearest level in the trade's direction; with no level either (blue sky)
it is the 1.618 extension of the last swing.

`enrich_pattern_hits` reads chart-pattern hits as of the series end: the
confirmation state of each directional hit's trigger and its obstacle. Pure,
deterministic.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from market_analyser.analysis.confirmation import confirm_break, zone_around
from market_analyser.analysis.types import ChartPatternHit, KeyLevel, MeasuredMove, TargetRead
from market_analyser.data.types import Bar

EXTENSION_RATIO = 1.618

Side = Literal["bullish", "bearish"]


def measured_move(
    trigger: float, height: float, direction: Side, basis: Literal["height", "pole"] = "height"
) -> MeasuredMove | None:
    """Project `height` from `trigger`; ``None`` for a degenerate pattern (a
    non-positive height, or a bullish height reaching zero)."""

    if height <= 0 or trigger <= 0:
        return None
    if direction == "bullish":
        base = trigger - height
        if base <= 0:
            return None
        target_log = trigger * trigger / base
        target_linear = trigger + height
    else:
        target_log = trigger * trigger / (trigger + height)
        target_linear = max(trigger - height, 0.0)
    return MeasuredMove(
        basis=basis,
        direction=direction,
        trigger=trigger,
        height=height,
        target_log=target_log,
        target_linear=target_linear,
    )


def extension_target(swing_start: float, swing_end: float, ratio: float = EXTENSION_RATIO) -> float:
    """The `ratio` extension of the swing from `swing_start` to `swing_end`
    (an up-swing projects above its high, a down-swing below its low)."""

    return swing_start + ratio * (swing_end - swing_start)


def obstacle(
    levels: Sequence[KeyLevel], entry: float, target: float, direction: Side
) -> float | None:
    """The near edge of the first key level strictly between `entry` and
    `target`, or ``None``. A level whose zone contains the entry is the one
    being traded from, not an obstacle."""

    if direction == "bullish":
        edges = [lv.zone.low for lv in levels if entry < lv.zone.low < target]
        return min(edges) if edges else None
    edges = [lv.zone.high for lv in levels if target < lv.zone.high < entry]
    return max(edges) if edges else None


def targets(
    entry: float,
    direction: Side,
    move: MeasuredMove | None,
    levels: Sequence[KeyLevel],
    swing: tuple[float, float] | None = None,
) -> TargetRead | None:
    """First and second targets for a trade from `entry`. `swing` is the last
    swing `(start, end)` for the blue-sky extension. ``None`` when no target can
    be computed."""

    if move is not None:
        capped = obstacle(levels, entry, move.target_log, direction)
        if capped is not None:
            return TargetRead(
                basis="measured_move",
                first_target=capped,
                second_target=move.target_log,
                obstacle=capped,
            )
        return TargetRead(
            basis="measured_move", first_target=move.target_log, second_target=None, obstacle=None
        )
    far = float("inf") if direction == "bullish" else 0.0
    nearest = obstacle(levels, entry, far, direction)
    if nearest is not None:
        return TargetRead(
            basis="structure", first_target=nearest, second_target=None, obstacle=None
        )
    if swing is not None:
        ext = extension_target(*swing)
        if (direction == "bullish" and ext > entry) or (direction == "bearish" and ext < entry):
            return TargetRead(
                basis="extension", first_target=ext, second_target=None, obstacle=None
            )
    return None


def enrich_pattern_hits(
    hits: Sequence[ChartPatternHit], bars: Sequence[Bar], levels: Sequence[KeyLevel]
) -> list[ChartPatternHit]:
    """Each directional hit with a trigger gains `confirmation` (the trigger
    zone's break state as of the last bar, searched from the hit's last pivot)
    and `obstacle` (the first key level inside its log projection)."""

    index_of: dict[datetime, int] = {b.event_ts: i for i, b in enumerate(bars)}
    out: list[ChartPatternHit] = []
    for hit in hits:
        if hit.trigger_level is None or hit.direction == "neutral":
            out.append(hit)
            continue
        since = max((index_of.get(p.ts, 0) for p in hit.pivots), default=0)
        brk = confirm_break(
            bars,
            zone_around(hit.trigger_level),
            "up" if hit.direction == "bullish" else "down",
            since=since,
        )
        block = (
            obstacle(levels, hit.trigger_level, hit.measured_move.target_log, hit.direction)
            if hit.measured_move is not None
            else None
        )
        out.append(hit.model_copy(update={"confirmation": brk, "obstacle": block}))
    return out


__all__ = [
    "EXTENSION_RATIO",
    "enrich_pattern_hits",
    "extension_target",
    "measured_move",
    "obstacle",
    "targets",
]
