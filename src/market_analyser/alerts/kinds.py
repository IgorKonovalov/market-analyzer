"""Stateful alert kinds (Plan 0118 phase 7).

Each evaluator is pure: `(watch params, bars, context, now, previous state)` in,
`Outcome` out, where `Outcome.state` is the memory to persist for the next tick.
A `None` previous state means a fresh watch: the evaluator records where things
stand and does not fire (armed, the ADR-0055 rule), except `position_stop_distance`,
which fires on its first look when the price is already near the stop: a critical
risk alert is not held back for an edge.

- ``level_cross``: the live price (the forming bar's close) against `level`, with
  a hysteresis band (`hysteresis_pct` % of the level, or `hysteresis_atr` x
  ATR(14) on closed bars). The side only changes once the price clears the band,
  so a print oscillating around the level does not flap. A fire per direction is
  held back for `cooldown_seconds`.
- ``structure_break``: the latest closed bar's close beyond the most recent swing
  pivot confirmed *before* that bar (`analysis.levels.swing_pivots`, 3/3 wings,
  so a pivot at bar j is known at bar j + 3). Each pivot fires once.
- ``position_stop_distance``: `advisor.risk.assess_position` on the live bars
  (bundled tier table or the exchange-reported liquidation) and the distance from
  the price to the stop and/or liquidation, within `within_atr` x ATR(14) or
  `within_pct` % of price. Fires when the price enters the zone.
- ``funding_extreme``: the latest funding print's percentile mid-rank among the
  trailing `window_days` of prints; `high` at or above `percentile`, `low` at or
  below `100 - percentile`. Fires on entering a zone.

Facts only (ADR-0029): conditions and the numbers behind them, never an action.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from market_analyser.advisor.liquidation import bundled_tiers, perp_symbol
from market_analyser.advisor.models import Position
from market_analyser.advisor.risk import assess_position
from market_analyser.alerts.types import (
    FundingExtremeParams,
    LevelCrossParams,
    PositionStopDistanceParams,
    StructureBreakParams,
    Watch,
)
from market_analyser.analysis import indicators as ind
from market_analyser.analysis.levels import DEFAULT_PIVOT_RIGHT, swing_pivots
from market_analyser.data.metric_series import MetricPoint
from market_analyser.data.timeframes import timeframe_spec
from market_analyser.data.types import Bar

ATR_PERIOD = 14
MIN_FUNDING_PRINTS = 30


@dataclass(frozen=True)
class AlertContext:
    """What a stateful kind reads beyond the bars: the watched position and the
    stored funding prints for the symbol's perp."""

    position: Position | None = None
    funding: Sequence[MetricPoint] = field(default_factory=tuple)


@dataclass(frozen=True)
class Outcome:
    fire: bool
    # `None` keeps a fresh watch unarmed (its first look had too little data).
    state: dict[str, Any] | None
    condition: str
    values: dict[str, float]
    fingerprint: str | None


def _quiet(state: dict[str, Any] | None, condition: str) -> Outcome:
    return Outcome(fire=False, state=state, condition=condition, values={}, fingerprint=None)


def funding_series_id(symbol: str) -> str:
    return f"binance.funding_rate.{perp_symbol(symbol)}"


def evaluate_stateful(
    watch: Watch,
    bars: Sequence[Bar],
    *,
    now: datetime,
    context: AlertContext,
) -> Outcome:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware (UTC)")
    params = watch.params
    previous = watch.state
    if isinstance(params, LevelCrossParams):
        return _level_cross(watch, params, bars, now, previous)
    if isinstance(params, StructureBreakParams):
        return _structure_break(watch, params, _closed(watch, bars, now), previous)
    if isinstance(params, PositionStopDistanceParams):
        return _position_stop_distance(watch, params, bars, context.position, previous)
    if isinstance(params, FundingExtremeParams):
        return _funding_extreme(watch, params, context.funding, now, previous)
    raise ValueError(f"{watch.kind} is not a stateful kind")


def _closed(watch: Watch, bars: Sequence[Bar], now: datetime) -> list[Bar]:
    duration = timeframe_spec(watch.timeframe).bar_duration
    return [b for b in bars if b.event_ts + duration <= now]


def _last_atr(bars: Sequence[Bar]) -> float | None:
    return next((v for v in reversed(ind.atr(bars, ATR_PERIOD)) if v is not None), None)


def _level_cross(
    watch: Watch,
    params: LevelCrossParams,
    bars: Sequence[Bar],
    now: datetime,
    previous: dict[str, Any] | None,
) -> Outcome:
    prev = previous or {}
    if not bars:
        return _quiet(previous, "no bars to evaluate")
    price = bars[-1].close
    band = params.level * params.hysteresis_pct / 100.0
    if params.hysteresis_atr is not None:
        atr = _last_atr(bars[:-1])
        if atr is not None:
            band = params.hysteresis_atr * atr
    side: str | None = prev.get("side")
    if price > params.level + band:
        side = "above"
    elif price < params.level - band:
        side = "below"
    last_fired: dict[str, str] = dict(prev.get("last_fired", {}))
    fire = (
        previous is not None
        and prev.get("side") is not None
        and side is not None
        and side != prev.get("side")
        and params.direction in ("either", side)
    )
    if fire and side in last_fired:
        since = now - datetime.fromisoformat(last_fired[side])
        fire = since >= timedelta(seconds=params.cooldown_seconds)
    if fire and side is not None:
        last_fired[side] = now.isoformat()
    state: dict[str, Any] = {"side": side, "last_fired": last_fired}
    where = side or "inside the band"
    return Outcome(
        fire=fire,
        state=state,
        condition=f"price {price:.6g} {where} {params.level:g} (band +/-{band:.6g})",
        values={"price": price, "level": params.level, "band": band},
        fingerprint=f"level_cross|{watch.symbol}|{params.level:g}|{side}",
    )


def _structure_break(
    watch: Watch,
    params: StructureBreakParams,
    closed: Sequence[Bar],
    previous: dict[str, Any] | None,
) -> Outcome:
    prev = previous or {}
    if len(closed) < 2:
        return _quiet(previous, "not enough closed bars")
    last = closed[-1]
    pivots = swing_pivots(closed[:-1])
    high = next((p for p in reversed(pivots) if p.kind == "high"), None)
    low = next((p for p in reversed(pivots) if p.kind == "low"), None)
    state = dict(prev)
    fired: tuple[str, Any] | None = None
    for direction, pivot, beyond in (
        ("up", high, high is not None and last.close > high.price),
        ("down", low, low is not None and last.close < low.price),
    ):
        if pivot is None or not beyond:
            continue
        key = pivot.ts.isoformat()
        if prev.get(direction) == key:
            continue
        state[direction] = key
        if previous is not None and params.direction in ("either", direction) and fired is None:
            fired = (direction, pivot)
    if fired is None:
        return Outcome(
            False,
            state,
            f"close {last.close:.6g} inside the last confirmed swings",
            {"close": last.close},
            None,
        )
    direction, pivot = fired
    confirmed = closed[min(pivot.bar_index + DEFAULT_PIVOT_RIGHT, len(closed) - 1)].event_ts
    word = "above the swing high" if direction == "up" else "below the swing low"
    return Outcome(
        fire=True,
        state=state,
        condition=(
            f"{watch.timeframe} close {last.close:.6g} {word} {pivot.price:.6g} "
            f"(pivot {pivot.ts.isoformat()}, confirmed {confirmed.isoformat()})"
        ),
        values={
            "close": last.close,
            "pivot_price": pivot.price,
            "pivot_ts": pivot.ts.timestamp(),
            "confirmed_ts": confirmed.timestamp(),
        },
        fingerprint=f"structure_break|{watch.symbol}|{pivot.price:g}|{direction}",
    )


def _position_stop_distance(
    watch: Watch,
    params: PositionStopDistanceParams,
    bars: Sequence[Bar],
    position: Position | None,
    previous: dict[str, Any] | None,
) -> Outcome:
    if position is None or position.status != "open":
        return _quiet({"in_zone": False}, f"position {params.position_id} is not open")
    if position.symbol != watch.symbol:
        return _quiet({"in_zone": False}, f"position {position.id} is on {position.symbol}")
    if not bars:
        return _quiet(previous, "no bars to evaluate")
    risk = assess_position(
        position,
        position_id=position.id,
        opened_at=position.opened_at,
        bars=bars,
        htf_bars=[],
        htf_timeframe=None,
        account=None,
        tiers=(
            bundled_tiers(position.venue, position.symbol)
            if position.venue != "spot" and position.margin_mode == "isolated"
            else None
        ),
        tier_source="bundled",
        funding=None,
    )
    side = 1.0 if position.side == "long" else -1.0
    references: list[tuple[str, float]] = []
    if params.reference in ("stop", "either") and risk.stop is not None:
        references.append(("stop", risk.stop))
    if params.reference in ("liquidation", "either") and risk.liquidation.price is not None:
        references.append(("liquidation", risk.liquidation.price))
    if params.within_pct is not None:
        threshold: float | None = risk.mark * params.within_pct / 100.0
    else:
        threshold = params.within_atr * risk.atr if risk.atr is not None else None
    if not references or threshold is None:
        return _quiet({"in_zone": False}, "no stop, liquidation or ATR to measure")
    name, ref = min(references, key=lambda r: side * (risk.mark - r[1]))
    distance = side * (risk.mark - ref)
    in_zone = distance <= threshold
    was_in = bool((previous or {}).get("in_zone", False))
    return Outcome(
        fire=in_zone and not was_in,
        state={"in_zone": in_zone},
        condition=(
            f"price {risk.mark:.6g} is {distance:.6g} from the {name} {ref:.6g} "
            f"(threshold {threshold:.6g})"
        ),
        values={"price": risk.mark, name: ref, "distance": distance, "threshold": threshold},
        fingerprint=f"position_stop_distance|{watch.symbol}|{ref:g}|{name}",
    )


def _funding_extreme(
    watch: Watch,
    params: FundingExtremeParams,
    points: Sequence[MetricPoint],
    now: datetime,
    previous: dict[str, Any] | None,
) -> Outcome:
    start = now.timestamp() - params.window_days * 86_400
    window = sorted((p for p in points if start <= p.ts <= now.timestamp()), key=lambda p: p.ts)
    if len(window) < MIN_FUNDING_PRINTS:
        return Outcome(
            False,
            previous,
            f"{len(window)} funding prints in the window (need {MIN_FUNDING_PRINTS})",
            {},
            None,
        )
    latest = window[-1].value
    # Mid-rank: ties count half, so a value repeated at the top of a flat window
    # reads near the middle of its tie block, not as the 100th percentile.
    below = sum(1 for p in window if p.value < latest)
    ties = sum(1 for p in window if p.value == latest)
    rank = 100.0 * (below + 0.5 * ties) / len(window)
    zone: str | None = None
    if rank >= params.percentile:
        zone = "high"
    elif rank <= 100.0 - params.percentile:
        zone = "low"
    prev_zone = (previous or {}).get("zone")
    fire = previous is not None and zone is not None and zone != prev_zone
    return Outcome(
        fire=fire,
        state={"zone": zone},
        condition=(
            f"funding {latest:.6g} at the {rank:.1f}th percentile of "
            f"{len(window)} prints over {params.window_days}d"
        ),
        values={"funding_rate": latest, "percentile_rank": rank},
        fingerprint=f"funding_extreme|{watch.symbol}|{params.percentile:g}|{zone}",
    )


__all__ = ["AlertContext", "Outcome", "evaluate_stateful", "funding_series_id"]
