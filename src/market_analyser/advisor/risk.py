"""Position risk arithmetic (Plan 0118 phase 4): R, stop, size, liquidation, carry.

A pure function over values the caller fetched: the position, its timeframe's bars,
the higher timeframe's bars, the account settings, a tier table and the latest
funding print. Everything is read at the last bar (`bars[-1]`); nothing reads the
clock or the network, so the same inputs give the same `PositionRisk`.

Definitions, with `side` = +1 long / -1 short:

- **Invalidation**: the owner's price if given, else the nearest clustered level
  (`analysis.levels.support_resistance_levels`, either role) beyond entry on the
  adverse side: the highest level below entry for a long, the lowest above for a
  short.
- **Stop**: the owner's `stop` if given (it is the order on the venue), else per
  `stop_rule`: `structure_minus_atr` moves the invalidation `k` x ATR(14) further
  against the position; `close_only` exits on a candle close beyond the
  invalidation, so the stop is the invalidation and its trigger is a close.
- **R**: `r_per_unit = |entry - stop|`, `1R = size * r_per_unit`; current R and
  target R are `side * (price - entry) / r_per_unit`.
- **Sizing**: `risk_budget = risk_pct% * equity`; `suggested_size = budget /
  r_per_unit`. A position more than 1% over it is flagged `oversized`.
- **Carry**: `cost_per_day = side * rate * notional * 24 / interval_hours`; longs
  pay positive funding.
- **Chandelier**: highest close since entry - 3 x ATR(22) for a long (lowest close +
  3 x ATR(22) for a short), ratcheted bar by bar, active once a close reached +1R.
  ADX(14) below 20 marks the trend weak (the stop whipsaws in a range).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from market_analyser.advisor.liquidation import isolated_liquidation_price
from market_analyser.advisor.models import (
    AccountSettings,
    FundingCarry,
    LiquidationRead,
    PositionInput,
    PositionRisk,
    RiskFlag,
    TargetR,
    TrailingStop,
)
from market_analyser.analysis import indicators as ind
from market_analyser.analysis.levels import support_resistance_levels
from market_analyser.analysis.snapshot import _classify_trend
from market_analyser.data.types import Bar, MarginTier

ATR_PERIOD = 14
STOP_WIDE_ATR = 3.0
MIN_STRUCTURAL_RR = 2.0
OVERSIZE_TOLERANCE = 0.01
CHANDELIER_ATR_PERIOD = 22
CHANDELIER_MULTIPLE = 3.0
CHANDELIER_ACTIVATION_R = 1.0
WEAK_TREND_ADX = 20.0

# The timeframe one step up the ladder, for the trend context.
HIGHER_TIMEFRAME: dict[str, str] = {
    "15m": "1h",
    "1h": "4h",
    "4h": "1d",
    "1d": "1w",
    "1w": "1mo",
}


@dataclass(frozen=True)
class FundingPrint:
    """The latest stored funding print for the position's perp."""

    series_id: str
    rate: float
    ts: datetime
    interval_hours: float
    note: str | None = None


def _side(position: PositionInput) -> float:
    return 1.0 if position.side == "long" else -1.0


def _last_defined(series: Sequence[float | None]) -> float | None:
    for value in reversed(series):
        if value is not None:
            return value
    return None


def assess_position(
    position: PositionInput,
    *,
    position_id: int | None,
    opened_at: datetime | None,
    bars: Sequence[Bar],
    htf_bars: Sequence[Bar],
    htf_timeframe: str | None,
    account: AccountSettings | None,
    tiers: Sequence[MarginTier] | None,
    tier_source: str | None,
    funding: FundingPrint | None,
) -> PositionRisk:
    if not bars:
        raise ValueError(f"no cached {position.timeframe} bars for {position.symbol}")
    side = _side(position)
    last = bars[-1]
    mark = last.close
    entry = position.entry
    notional = entry * position.size
    margin = notional / position.leverage
    atr = _last_defined(ind.atr(bars, ATR_PERIOD))
    flags: list[RiskFlag] = []
    notes: list[str] = []

    levels = support_resistance_levels(bars)
    adverse = sorted(
        (lv.price for lv in levels if side * (lv.price - entry) < 0),
        key=lambda p: abs(p - entry),
    )
    favourable = sorted(
        (lv.price for lv in levels if side * (lv.price - entry) > 0),
        key=lambda p: abs(p - entry),
    )

    invalidation: float | None
    invalidation_source: str | None
    if position.invalidation is not None:
        invalidation, invalidation_source = position.invalidation, "owner"
    elif adverse:
        invalidation, invalidation_source = adverse[0], "structure"
    else:
        invalidation, invalidation_source = None, None
        notes.append("no clustered level beyond entry on the adverse side")

    rule = position.stop_rule
    stop_trigger = "close" if rule.rule == "close_only" else "touch"
    stop: float | None = None
    stop_source: str | None = None
    if position.stop is not None:
        stop, stop_source = position.stop, "owner"
    elif invalidation is not None:
        if rule.rule == "structure_minus_atr":
            if atr is not None:
                stop, stop_source = invalidation - side * rule.k * atr, "rule"
            else:
                notes.append(f"ATR({ATR_PERIOD}) undefined: too few bars for the stop rule")
        elif rule.rule == "close_only":
            stop, stop_source = invalidation, "rule"
    if stop is not None and side * (stop - entry) >= 0:
        notes.append("the derived stop is not on the adverse side of entry; ignored")
        stop, stop_source = None, None
    if stop is None:
        flags.append("no_stop")

    r_per_unit = abs(entry - stop) if stop is not None else None
    one_r = r_per_unit * position.size if r_per_unit is not None else None
    equity = position.account_equity or (account.account_equity if account else None)
    risk_pct = position.risk_pct or (account.risk_pct if account else None)
    one_r_pct_equity = one_r / equity * 100.0 if one_r is not None and equity else None
    current_r = side * (mark - entry) / r_per_unit if r_per_unit else None
    stop_distance_atr = r_per_unit / atr if r_per_unit is not None and atr else None

    if stop is not None and side * (mark - stop) <= 0:
        flags.append("stop_breached")
    if stop_distance_atr is not None and stop_distance_atr > STOP_WIDE_ATR:
        flags.append("stop_wide")

    def r_of(price: float) -> float | None:
        return side * (price - entry) / r_per_unit if r_per_unit else None

    targets = [TargetR(price=t, r=r_of(t), source="owner") for t in position.targets]
    nearest_structural = (
        TargetR(price=favourable[0], r=r_of(favourable[0]), source="structure")
        if favourable
        else None
    )
    if (
        nearest_structural is not None
        and nearest_structural.r is not None
        and nearest_structural.r < MIN_STRUCTURAL_RR
    ):
        flags.append("rr_below_2")

    risk_budget = equity * risk_pct / 100.0 if equity and risk_pct else None
    suggested_size = risk_budget / r_per_unit if risk_budget and r_per_unit else None
    if suggested_size is not None and position.size > suggested_size * (1 + OVERSIZE_TOLERANCE):
        flags.append("oversized")

    liquidation = _liquidation(position, tiers, tier_source, mark)
    if (
        liquidation.price is not None
        and stop is not None
        and side * (liquidation.price - stop) >= 0
    ):
        flags.append("liquidation_before_stop")

    carry = _carry(position, funding, notional, equity)

    htf_trend: str | None = None
    if htf_bars:
        adx_last = ind.adx(htf_bars, ATR_PERIOD)[-1]
        htf_trend = _classify_trend(
            [b.close for b in htf_bars], adx_last.adx if adx_last is not None else None
        ).value
        if (htf_trend == "down" and side > 0) or (htf_trend == "up" and side < 0):
            flags.append("against_htf_trend")

    trailing = _chandelier(position, bars, opened_at, r_per_unit)

    return PositionRisk.model_validate(
        {
            "position_id": position_id,
            "symbol": position.symbol,
            "venue": position.venue,
            "side": position.side,
            "margin_mode": position.margin_mode,
            "leverage": position.leverage,
            "timeframe": position.timeframe,
            "as_of": last.event_ts,
            "mark": mark,
            "entry": entry,
            "size": position.size,
            "notional": notional,
            "margin": margin,
            "atr": atr,
            "invalidation": invalidation,
            "invalidation_source": invalidation_source,
            "stop": stop,
            "stop_source": stop_source,
            "stop_rule": rule.rule,
            "stop_trigger": stop_trigger,
            "stop_distance_atr": stop_distance_atr,
            "r_per_unit": r_per_unit,
            "one_r": one_r,
            "one_r_pct_equity": one_r_pct_equity,
            "current_r": current_r,
            "unrealised_pnl": side * (mark - entry) * position.size,
            "targets": targets,
            "nearest_structural_target": nearest_structural,
            "account_equity": equity,
            "risk_pct": risk_pct,
            "risk_budget": risk_budget,
            "suggested_size": suggested_size,
            "liquidation": liquidation,
            "funding": carry,
            "htf_timeframe": htf_timeframe if htf_bars else None,
            "htf_trend": htf_trend,
            "trailing": trailing,
            "flags": flags,
            "notes": notes,
        }
    )


def _liquidation(
    position: PositionInput,
    tiers: Sequence[MarginTier] | None,
    tier_source: str | None,
    mark: float,
) -> LiquidationRead:
    if position.venue == "spot":
        return LiquidationRead(price=None, basis=None, tier_source=None, distance_pct=None)
    if position.margin_mode == "cross":
        return LiquidationRead(
            price=None,
            basis=None,
            tier_source=None,
            distance_pct=None,
            note=(
                "cross margin: liquidation depends on the whole wallet; watch the "
                "account margin ratio on the venue"
            ),
        )
    reported = position.reported.liquidation if position.reported else None
    if reported is not None:
        price, basis, source = reported, "exchange_reported", None
    elif tiers:
        price = isolated_liquidation_price(
            venue=position.venue,
            side=position.side,
            entry=position.entry,
            size=position.size,
            leverage=position.leverage,
            tiers=tiers,
        )
        source = "exchange" if tier_source == "exchange" else "bundled"
        basis = "exact" if source == "exchange" else "estimate"
    else:
        return LiquidationRead(
            price=None, basis=None, tier_source=None, distance_pct=None, note="no tier table"
        )
    return LiquidationRead.model_validate(
        {
            "price": price,
            "basis": basis,
            "tier_source": source,
            "distance_pct": abs(mark - price) / mark * 100.0 if mark else None,
        }
    )


def _carry(
    position: PositionInput,
    funding: FundingPrint | None,
    notional: float,
    equity: float | None,
) -> FundingCarry | None:
    if position.venue == "spot" or funding is None or funding.interval_hours <= 0:
        return None
    per_day = funding.rate * 24.0 / funding.interval_hours
    cost = _side(position) * per_day * notional
    return FundingCarry(
        series_id=funding.series_id,
        rate=funding.rate,
        interval_hours=funding.interval_hours,
        as_of=funding.ts,
        rate_per_8h=funding.rate * 8.0 / funding.interval_hours,
        rate_per_day=per_day,
        rate_annualised=per_day * 365.0,
        cost_per_day=cost,
        cost_per_day_pct_equity=cost / equity * 100.0 if equity else None,
        note=funding.note,
    )


def _chandelier(
    position: PositionInput,
    bars: Sequence[Bar],
    opened_at: datetime | None,
    r_per_unit: float | None,
) -> TrailingStop | None:
    if opened_at is None:
        return None
    start = next((i for i, b in enumerate(bars) if b.event_ts >= opened_at), None)
    if start is None:
        return None
    side = _side(position)
    atr22 = ind.atr(bars, CHANDELIER_ATR_PERIOD)
    adx_last = ind.adx(bars, ATR_PERIOD)[-1]
    adx_val = adx_last.adx if adx_last is not None else None
    extreme: float | None = None
    trail: float | None = None
    reached_r = False
    for i in range(start, len(bars)):
        close = bars[i].close
        if extreme is None:
            extreme = close
        else:
            extreme = max(extreme, close) if side > 0 else min(extreme, close)
        if r_per_unit and side * (close - position.entry) >= CHANDELIER_ACTIVATION_R * r_per_unit:
            reached_r = True
        a = atr22[i]
        if a is None:
            continue
        level = extreme - side * CHANDELIER_MULTIPLE * a
        trail = level if trail is None else (max(trail, level) if side > 0 else min(trail, level))
    return TrailingStop(
        price=trail,
        active=reached_r and trail is not None,
        multiple=CHANDELIER_MULTIPLE,
        adx=adx_val,
        weak_trend=adx_val is not None and adx_val < WEAK_TREND_ADX,
    )


__all__ = ["HIGHER_TIMEFRAME", "FundingPrint", "assess_position"]
