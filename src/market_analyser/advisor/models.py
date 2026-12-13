"""Position and account boundary types (Plan 0118 phase 3).

A `Position` is what the owner holds: side, entry, size (base-asset quantity),
leverage and margin mode on one venue. `invalidation` (the price where the thesis is
wrong) and `stop` (where the order sits) are separate fields: the stop is the
invalidation plus a buffer chosen by `stop_rule`. Account equity and the default
risk budget are account-level (`AccountSettings`, one account); `account_equity` and
`risk_pct` on a position are per-position overrides.

`source="screenshot"` marks a position the agent read from an exchange screenshot.
Such input carries the exchange's own figures in `reported` so the sidecar can
recompute them and flag disagreement (`ConsistencyWarning`) before anything is
analysed: screenshot misreads (dropped decimals, digit swaps) are the main intake
failure. An exchange-reported liquidation price, when present, wins over the
sidecar's estimate.

Advisory only (ADR-0029): nothing here places or sizes an order on an exchange.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from market_analyser.data.timeframes import registry_timeframes

Venue = Literal["binance_usdm", "bybit_uta", "spot"]
Side = Literal["long", "short"]
MarginMode = Literal["isolated", "cross"]
PositionSource = Literal["typed", "screenshot"]
PositionStatus = Literal["open", "closed"]

DEFAULT_STOP_ATR_MULTIPLE = 1.0


class StructureMinusAtr(BaseModel):
    """Stop = invalidation moved `k` x ATR(14) further against the position."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule: Literal["structure_minus_atr"] = "structure_minus_atr"
    k: float = Field(default=DEFAULT_STOP_ATR_MULTIPLE, gt=0)


class CloseOnly(BaseModel):
    """Exit only on a candle close beyond the invalidation; no resting stop order."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule: Literal["close_only"] = "close_only"


class FixedStop(BaseModel):
    """The stop is the stored `stop` price as given; nothing is derived."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule: Literal["fixed"] = "fixed"


StopRule = Annotated[StructureMinusAtr | CloseOnly | FixedStop, Field(discriminator="rule")]


class ReportedFigures(BaseModel):
    """Figures read off the exchange (typically a screenshot), kept for the
    consistency check and, for liquidation, as the authoritative value."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    notional: float | None = Field(default=None, gt=0)
    margin: float | None = Field(default=None, gt=0)
    liquidation: float | None = Field(default=None, gt=0)


class PositionInput(BaseModel):
    """The `positions.upsert` payload. `id` set updates that position; unset creates."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int | None = None
    symbol: str = Field(min_length=1)
    venue: Venue
    side: Side
    entry: float = Field(gt=0)
    size: float = Field(gt=0, description="base-asset quantity, e.g. 0.5 for 0.5 BTC")
    leverage: float = Field(default=1.0, ge=1)
    margin_mode: MarginMode = "isolated"
    timeframe: str = "4h"
    account_equity: float | None = Field(default=None, gt=0)
    risk_pct: float | None = Field(default=None, gt=0, le=100)
    invalidation: float | None = Field(default=None, gt=0)
    stop: float | None = Field(default=None, gt=0)
    stop_rule: StopRule = Field(default_factory=StructureMinusAtr)
    targets: list[float] = Field(default_factory=list)
    thesis: str = ""
    opened_at: datetime | None = None
    source: PositionSource = "typed"
    reported: ReportedFigures | None = None

    @field_validator("timeframe")
    @classmethod
    def _known_timeframe(cls, v: str) -> str:
        if v not in registry_timeframes():
            raise ValueError(
                f"unknown timeframe {v!r} (supported: {sorted(registry_timeframes())})"
            )
        return v

    @field_validator("opened_at")
    @classmethod
    def _utc(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return None
        if v.tzinfo is None:
            raise ValueError("opened_at must be timezone-aware (UTC)")
        return v.astimezone(UTC)

    @field_validator("targets")
    @classmethod
    def _positive_targets(cls, v: list[float]) -> list[float]:
        if any(t <= 0 for t in v):
            raise ValueError("targets must be positive prices")
        return v

    @model_validator(mode="after")
    def _geometry(self) -> PositionInput:
        """Invalidation, stop and targets must sit on the right side of entry; a spot
        position has no leverage and no margin mode to speak of."""
        long = self.side == "long"

        def adverse_ok(price: float) -> bool:
            return price < self.entry if long else price > self.entry

        for name in ("invalidation", "stop"):
            price = getattr(self, name)
            if price is not None and not adverse_ok(price):
                where = "below" if self.side == "long" else "above"
                raise ValueError(
                    f"{name} {price} must be {where} entry {self.entry} for a {self.side}"
                )
        for target in self.targets:
            if adverse_ok(target) or target == self.entry:
                where = "above" if self.side == "long" else "below"
                raise ValueError(
                    f"target {target} must be {where} entry {self.entry} for a {self.side}"
                )
        if isinstance(self.stop_rule, FixedStop) and self.stop is None:
            raise ValueError("stop_rule 'fixed' needs a stop price")
        if self.venue == "spot" and (self.leverage != 1.0 or self.side == "short"):
            raise ValueError("a spot position is a long with leverage 1")
        return self


class Position(PositionInput):
    """A stored position: the input plus identity and lifecycle fields."""

    id: int
    opened_at: datetime
    status: PositionStatus = "open"
    closed_at: datetime | None = None
    exit_price: float | None = Field(default=None, gt=0)
    updated_at: datetime


class AccountSettings(BaseModel):
    """The one account's equity and default per-trade risk budget, in percent."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    account_equity: float | None = Field(default=None, gt=0)
    risk_pct: float | None = Field(default=None, gt=0, le=100)
    updated_at: datetime | None = None


class ConsistencyWarning(BaseModel):
    """A reported figure that disagrees with the sidecar's recomputation beyond
    tolerance. Facts only: which field, both values, the relative gap."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    field: Literal["notional", "margin", "liquidation"]
    reported: float
    computed: float
    relative_diff: float
    tolerance: float
    message: str


__all__ = [
    "AccountSettings",
    "CloseOnly",
    "ConsistencyWarning",
    "FixedStop",
    "MarginMode",
    "Position",
    "PositionInput",
    "PositionSource",
    "PositionStatus",
    "ReportedFigures",
    "Side",
    "StopRule",
    "StructureMinusAtr",
    "Venue",
]
