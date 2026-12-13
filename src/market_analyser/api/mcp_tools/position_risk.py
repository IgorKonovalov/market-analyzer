"""`position_risk` MCP tool (Plan 0118 phase 4).

Reads a stored position (or an inline one), the cached bars on its timeframe and the
next timeframe up, the venue's tier table and the latest stored funding print, and
returns `advisor.risk.assess_position`'s arithmetic. It publishes `chart.annotations`
for the symbol (entry, stop, targets, invalidation, liquidation), which REPLACES the
agent's annotation set for that symbol, so the chart follows the call.

Tier tables: Binance's signed leverage-bracket endpoint when the read key pair is
set, Bybit's public risk-limit endpoint, else the bundled snapshot (labelled
`estimate`). A failed fetch falls back to the bundled table with a note, never an
error. Advisory only (ADR-0029): facts and flags, no order, no action field.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, ConfigDict, model_validator

from market_analyser.advisor.liquidation import bundled_tiers, perp_symbol
from market_analyser.advisor.models import PositionInput, PositionRisk
from market_analyser.advisor.risk import HIGHER_TIMEFRAME, FundingPrint, assess_position
from market_analyser.data.adapters.binance_leverage_brackets import (
    BinanceLeverageBracketsAdapter,
    TierTableError,
)
from market_analyser.data.adapters.bybit_risk_limits import BybitRiskLimitsAdapter
from market_analyser.data.errors import UpstreamDataError
from market_analyser.data.metric_series import is_registered
from market_analyser.data.provider import MarketDataProvider
from market_analyser.data.timeframes import bar_duration, max_history
from market_analyser.data.types import Bar, MarginTier
from market_analyser.events import ChartAnnotationsPayloadV1, DrawingSpec, EventBus
from market_analyser.persistence.repositories.metric_points import MetricPointsRepository
from market_analyser.persistence.repositories.positions import (
    AccountSettingsRepository,
    PositionsRepository,
)

# Bars read for the position's timeframe and the higher one; enough for ATR(22),
# ADX(14) and the level clustering without walking years of history.
_BARS_WINDOW = 400

_DESCRIPTION = (
    "Risk arithmetic for one position against the latest cached bar: invalidation "
    "(owner's, else the nearest clustered level beyond entry on the adverse side), "
    "stop (owner's, else per stop_rule; default invalidation - 1.0 x ATR(14)), R per "
    "unit, 1R in quote and % of equity, current R, R at each target and at the nearest "
    "structural target, size for risk_pct x equity, isolated liquidation (exchange "
    "reported > exact from the venue's tier table > bundled `estimate`; cross and spot "
    "return null), funding carry per 8h/day/year on notional and equity, the higher "
    "timeframe's trend, and an optional Chandelier trail (active after +1R). `flags` "
    "lists stop_breached, stop_wide (>3 ATR), rr_below_2, oversized, "
    "liquidation_before_stop, no_stop, against_htf_trend. Pass `position_id` for a "
    "stored position or `position` (the positions.upsert shape) for a what-if. "
    "Publishes chart.annotations for the symbol (replaces your annotation set there) "
    "unless `publish=false`. Advisory facts only; no orders."
)


class PositionRiskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    position_id: int | None = None
    position: PositionInput | None = None
    publish: bool = True

    @model_validator(mode="after")
    def _one_source(self) -> PositionRiskInput:
        if (self.position_id is None) == (self.position is None):
            raise ValueError("pass exactly one of position_id or position")
        return self


class BarsMemo:
    """Bar reads kept for `ttl_seconds`. Every provider read refreshes the forming
    bar upstream, a 0.4-1.5 s round trip; re-assessing a position within a minute
    reuses the read, so the mark can trail by up to the TTL."""

    def __init__(
        self, ttl_seconds: float = 60.0, monotonic: Callable[[], float] = time.monotonic
    ) -> None:
        self._ttl = ttl_seconds
        self._monotonic = monotonic
        self._entries: dict[tuple[str, str], tuple[float, list[Bar]]] = {}
        self._lock = threading.Lock()

    def read(
        self, provider: MarketDataProvider, symbol: str, timeframe: str, end: datetime
    ) -> list[Bar]:
        key = (symbol, timeframe)
        now = self._monotonic()
        with self._lock:
            hit = self._entries.get(key)
        if hit is not None and now - hit[0] < self._ttl:
            return hit[1]
        bars = _bars(provider, symbol, timeframe, end)
        if bars:
            with self._lock:
                self._entries[key] = (now, bars)
        return bars


@dataclass
class TierSources:
    """The venues' tier-table adapters. Either may be absent (tests, offline)."""

    binance: BinanceLeverageBracketsAdapter | None = None
    bybit: BybitRiskLimitsAdapter | None = None


def _tiers(
    position: PositionInput, sources: TierSources, notes: list[str]
) -> tuple[tuple[MarginTier, ...] | None, str | None]:
    if position.venue == "spot" or position.margin_mode == "cross":
        return None, None
    symbol = perp_symbol(position.symbol)
    fetched: tuple[MarginTier, ...] | None = None
    try:
        if position.venue == "binance_usdm" and sources.binance is not None:
            fetched = sources.binance.tiers(symbol)
            if fetched is None:
                notes.append("no Binance read key: bundled tier table, liquidation is an estimate")
        elif position.venue == "bybit_uta" and sources.bybit is not None:
            fetched = sources.bybit.tiers(symbol)
    except TierTableError as err:
        notes.append(f"tier table fetch failed ({err}); bundled table used")
    if fetched is not None:
        return fetched, "exchange"
    return bundled_tiers(position.venue, symbol), "bundled"


def _funding(
    position: PositionInput, store: MetricPointsRepository | None, now: datetime
) -> FundingPrint | None:
    if store is None or position.venue == "spot":
        return None
    series_id = f"binance.funding_rate.{perp_symbol(position.symbol)}"
    if not is_registered(series_id):
        return None
    latest = store.as_of(series_id, int(now.timestamp()))
    if latest is None:
        return None
    previous = store.as_of(series_id, latest.ts - 1)
    # Cadence from the spacing of the two latest prints (8h for majors, 4h for some
    # alts); 8h when only one print is stored.
    interval_hours = (latest.ts - previous.ts) / 3600.0 if previous is not None else 8.0
    notes: list[str] = []
    if position.venue == "bybit_uta":
        notes.append("Binance funding used as the proxy for the Bybit perp")
    age_hours = (now.timestamp() - latest.ts) / 3600.0
    if age_hours > 2 * interval_hours:
        notes.append(
            f"latest stored print is {age_hours / 24:.1f} days old; "
            "derivatives_snapshot(refresh=true) fetches newer prints"
        )
    return FundingPrint(
        series_id=series_id,
        rate=latest.value,
        ts=datetime.fromtimestamp(latest.ts, tz=UTC),
        interval_hours=interval_hours,
        note="; ".join(notes) or None,
    )


def _bars(provider: MarketDataProvider, symbol: str, timeframe: str, end: datetime) -> list[Bar]:
    step = bar_duration(timeframe)
    span = step * _BARS_WINDOW
    cap = max_history(timeframe)
    if cap is not None and span > cap:
        span = cap
    start = end - span
    # Start on a bar open (intraday and daily bars open on epoch multiples): a start
    # inside a bar leaves a head gap the provider would refetch on every call.
    if step <= timedelta(days=1):
        epoch = datetime(1970, 1, 1, tzinfo=UTC)
        start = start - (start - epoch) % step
    try:
        return list(provider.get_ohlcv(symbol, timeframe, start, end))
    except UpstreamDataError:
        return []


def _drawings(position: PositionInput, risk: PositionRisk, ref: str) -> list[DrawingSpec]:
    anchor = risk.as_of
    if position.opened_at is not None:
        anchor = position.opened_at
    target = position.targets[0] if position.targets else None
    if target is None and risk.nearest_structural_target is not None:
        target = risk.nearest_structural_target.price
    liquidation = risk.liquidation.price
    style_id = f"position-{ref}"
    if risk.stop is not None and target is not None:
        kind = "long_position" if position.side == "long" else "short_position"
        return [
            DrawingSpec.model_validate(
                {
                    "kind": kind,
                    "id": style_id,
                    "points": [{"ts": anchor, "price": position.entry}],
                    "stop": risk.stop,
                    "target": target,
                    "targets": list(position.targets[1:]) or None,
                    "liquidation": liquidation,
                    "invalidation": risk.invalidation,
                    "rationale": position.thesis or "owner position",
                    "basis": f"position_risk {ref}",
                    "provenance": "agent",
                }
            )
        ]
    # Without a stop or a target there is no box to draw; mark the known prices.
    lines = [("entry", position.entry), ("stop", risk.stop), ("liquidation", liquidation)]
    lines += [("invalidation", risk.invalidation)]
    lines += [(f"target-{i}", t) for i, t in enumerate(position.targets)]
    return [
        DrawingSpec.model_validate(
            {
                "kind": "hline",
                "id": f"{style_id}-{name}",
                "points": [{"ts": anchor, "price": price}],
                "provenance": "agent",
            }
        )
        for name, price in lines
        if price is not None
    ]


def position_risk_response(
    params: PositionRiskInput,
    *,
    provider: MarketDataProvider,
    positions_repository: PositionsRepository,
    account_repository: AccountSettingsRepository,
    metric_points_repository: MetricPointsRepository | None,
    tier_sources: TierSources,
    now: datetime,
    bars_memo: BarsMemo | None = None,
) -> tuple[PositionRisk, PositionInput]:
    """The tool body, synchronous: resolve the position, gather the inputs, assess.
    Returns the assessment and the position it was computed for."""

    if params.position_id is not None:
        stored = positions_repository.get(params.position_id)
        if stored is None:
            raise ValueError(f"no position with id {params.position_id}")
        position: PositionInput = stored
        position_id: int | None = stored.id
        opened_at: datetime | None = stored.opened_at
    else:
        if params.position is None:  # unreachable: the input validator enforces one
            raise ValueError("pass exactly one of position_id or position")
        position, position_id, opened_at = params.position, None, params.position.opened_at

    notes: list[str] = []
    htf = HIGHER_TIMEFRAME.get(position.timeframe)
    # The two reads each refresh their forming bar upstream; run them side by side.
    memo = bars_memo if bars_memo is not None else BarsMemo(ttl_seconds=0.0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        bars_future = pool.submit(memo.read, provider, position.symbol, position.timeframe, now)
        htf_future = (
            pool.submit(memo.read, provider, position.symbol, htf, now) if htf is not None else None
        )
        bars = bars_future.result()
        htf_bars = htf_future.result() if htf_future is not None else []
    tiers, tier_source = _tiers(position, tier_sources, notes)
    risk = assess_position(
        position,
        position_id=position_id,
        opened_at=opened_at,
        bars=bars,
        htf_bars=htf_bars,
        htf_timeframe=htf,
        account=account_repository.get(),
        tiers=tiers,
        tier_source=tier_source,
        funding=_funding(position, metric_points_repository, now),
    )
    if notes:
        risk = risk.model_copy(update={"notes": [*risk.notes, *notes]})
    return risk, position


def register_position_risk(
    server: FastMCP,
    *,
    provider: MarketDataProvider,
    event_bus: EventBus,
    positions_repository: PositionsRepository,
    account_repository: AccountSettingsRepository,
    metric_points_repository: MetricPointsRepository | None,
    tier_sources: TierSources,
    bars_memo: BarsMemo | None = None,
) -> None:
    memo = bars_memo if bars_memo is not None else BarsMemo()

    @server.tool(description=_DESCRIPTION)
    async def position_risk(params: PositionRiskInput) -> dict[str, Any]:
        def _run() -> tuple[PositionRisk, list[DrawingSpec]]:
            risk, position = position_risk_response(
                params,
                provider=provider,
                positions_repository=positions_repository,
                account_repository=account_repository,
                metric_points_repository=metric_points_repository,
                tier_sources=tier_sources,
                now=datetime.now(tz=UTC),
                bars_memo=memo,
            )
            ref = str(risk.position_id) if risk.position_id is not None else "what-if"
            return risk, _drawings(position, risk, ref)

        risk, drawings = await asyncio.to_thread(_run)
        published = False
        if params.publish:
            event_bus.publish(
                "chart.annotations",
                ChartAnnotationsPayloadV1(symbol=risk.symbol, drawings=drawings),
            )
            published = True
        return {"risk": risk.model_dump(mode="json"), "chart_annotations_published": published}


__all__ = ["PositionRiskInput", "TierSources", "position_risk_response", "register_position_risk"]
