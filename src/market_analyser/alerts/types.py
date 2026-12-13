"""Watch boundary types (Plan 0060 phase 1, ADR-0055).

A watch names a symbol, a canonical timeframe, an evaluation `kind`, and a
kind-discriminated `params` payload. Each kind wraps an existing read-only
primitive:

- ``indicator_threshold`` — an indicator id from the ADR-0023 snapshot surface
  compared against a level (evaluated on the latest *closed* bar, phase 2);
- ``pattern`` — a candlestick pattern name printing on the latest closed bar;
- ``level_cross`` — the live price crossing a level, with a hysteresis band and a
  cooldown;
- ``structure_break`` — a 4h/1d close beyond the last confirmed swing pivot;
- ``position_stop_distance`` — a stored position's price within N ATR or N% of its
  stop or liquidation (critical);
- ``funding_extreme`` — the latest funding print at a trailing-window percentile
  extreme.

`validate_watch_params` is the one boundary: unknown kinds raise
`UnknownWatchKindError`, malformed params raise pydantic `ValidationError`.
Everything downstream (repository, evaluators, scheduler) trusts a validated
`Watch`.

Alert payloads are deliberately **not** defined here: `alert.triggered v1` is
an SSE payload and lives with the rest of the wire vocabulary in `events/`
(phase 3). Condition facts only, never a directive (ADR-0029 boundary).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from market_analyser.data.timeframes import registry_timeframes

WatchKind = Literal[
    "indicator_threshold",
    "pattern",
    "level_cross",
    "structure_break",
    "position_stop_distance",
    "funding_extreme",
]

# Severity decides delivery: `critical` raises an OS notification (ADR-0094),
# the rest stay in-app.
Severity = Literal["info", "warning", "critical"]

# Timeframes a structure break is read on: swing pivots below 4h are noise for a
# 4h-1w horizon.
STRUCTURE_BREAK_TIMEFRAMES = frozenset({"4h", "1d"})

# One cap for the free-text watch note, shared by every boundary that accepts
# it (MCP `create_watch`, the REST partial update, the repository writes).
NOTE_MAX_LENGTH = 500

# The scalar indicator ids of the ADR-0023 condition-snapshot surface
# (`analysis/snapshot.py`'s `indicators` dict), plus `close`. The trailing
# percentile ranks (`rsi_pct90`/`atr_pct90`) are excluded: they are derived
# ranks private to the snapshot composition, not primitive indicator reads.
IndicatorId = Literal[
    "close",
    "rsi",
    "macd",
    "macd_signal",
    "macd_hist",
    "bb_upper",
    "bb_middle",
    "bb_lower",
    "bb_pct_b",
    "atr",
    "adx",
    "plus_di",
    "minus_di",
    "supertrend",
    "supertrend_direction",
    "volume",
    "vol_sma20",
    "rel_volume",
    "vol_pct90",
    "obv",
    "obv_slope",
    "vwap",
]

ThresholdOperator = Literal["<", "<=", ">", ">="]

# The candlestick pattern vocabulary — exactly the names `analysis/patterns.py`
# detectors emit. A watch naming anything else can never fire, so the boundary
# rejects it.
PatternName = Literal[
    "doji",
    "hammer",
    "hanging_man",
    "marubozu",
    "bullish_engulfing",
    "bearish_engulfing",
    "dark_cloud_cover",
    "piercing_line",
    "bullish_harami",
    "bearish_harami",
    "morning_star",
    "evening_star",
    "three_white_soldiers",
    "three_black_crows",
]

INDICATOR_IDS: frozenset[str] = frozenset(get_args(IndicatorId))
PATTERN_NAMES: frozenset[str] = frozenset(get_args(PatternName))
WATCH_KINDS: frozenset[str] = frozenset(get_args(WatchKind))


class IndicatorThresholdParams(BaseModel):
    """``indicator_threshold`` params: fire when `indicator <op> level` on the
    latest closed bar."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    indicator: IndicatorId
    operator: ThresholdOperator
    level: float


class PatternParams(BaseModel):
    """``pattern`` params: fire when `pattern` completes on the latest closed bar."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pattern: PatternName


class LevelCrossParams(BaseModel):
    """``level_cross`` params: fire when the live price moves from one side of
    `level` to the other, past a hysteresis band of `hysteresis_pct` % of the level
    (or `hysteresis_atr` x ATR(14) when set), at most once per `cooldown_seconds`
    for the same direction."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    level: float = Field(gt=0)
    direction: Literal["above", "below", "either"] = "either"
    hysteresis_pct: float = Field(default=0.5, ge=0)
    hysteresis_atr: float | None = Field(default=None, gt=0)
    cooldown_seconds: int = Field(default=3600, ge=0)


class StructureBreakParams(BaseModel):
    """``structure_break`` params: fire when a closed bar closes beyond the most
    recent confirmed swing high (`up`) or low (`down`). Each pivot fires once."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    direction: Literal["up", "down", "either"] = "either"


class PositionStopDistanceParams(BaseModel):
    """``position_stop_distance`` params: fire when the stored position's price
    comes within `within_atr` x ATR(14) (or `within_pct` % of price, when set) of
    its stop, its liquidation, or either."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    position_id: int
    reference: Literal["stop", "liquidation", "either"] = "either"
    within_atr: float = Field(default=1.0, gt=0)
    within_pct: float | None = Field(default=None, gt=0)


class FundingExtremeParams(BaseModel):
    """``funding_extreme`` params: fire when the latest funding print ranks at or
    above `percentile` (or at or below `100 - percentile`) of the trailing
    `window_days` of prints for the symbol's perp."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    percentile: float = Field(default=95.0, gt=50, lt=100)
    window_days: int = Field(default=90, ge=7, le=365)


WatchParams = (
    IndicatorThresholdParams
    | PatternParams
    | LevelCrossParams
    | StructureBreakParams
    | PositionStopDistanceParams
    | FundingExtremeParams
)

_PARAMS_MODEL_BY_KIND: dict[str, type[WatchParams]] = {
    "indicator_threshold": IndicatorThresholdParams,
    "pattern": PatternParams,
    "level_cross": LevelCrossParams,
    "structure_break": StructureBreakParams,
    "position_stop_distance": PositionStopDistanceParams,
    "funding_extreme": FundingExtremeParams,
}

SEVERITY_BY_KIND: dict[str, Severity] = {
    "indicator_threshold": "info",
    "pattern": "info",
    "level_cross": "warning",
    "structure_break": "warning",
    "position_stop_distance": "critical",
    "funding_extreme": "warning",
}


class UnknownWatchKindError(ValueError):
    """`validate_watch_params` was called with a kind outside the closed set."""


def validate_watch_params(kind: str, params: Mapping[str, Any]) -> WatchParams:
    """Validate `(kind, params)` at the boundary and return the typed model.

    Raises `UnknownWatchKindError` for a kind outside `WATCH_KINDS` and
    pydantic `ValidationError` for params that fail the kind's model
    (unknown keys are rejected — every model is `extra="forbid"`).
    """
    model = _PARAMS_MODEL_BY_KIND.get(kind)
    if model is None:
        raise UnknownWatchKindError(
            f"unknown watch kind: {kind!r} (supported: {sorted(WATCH_KINDS)})",
        )
    return model.model_validate(dict(params))


class Watch(BaseModel):
    """A validated watch definition — the domain shape the repository returns
    and the evaluators/scheduler consume.

    `timeframe` must be a canonical registry value; `params` must be the typed
    model matching `kind` (both enforced below, so a `Watch` instance is
    trustable downstream). `last_state` is the edge-detector's persisted
    memory: the previous evaluation's predicate value, `None` until the first
    evaluation lands (a fresh watch is *armed*, not pre-fired).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    symbol: str = Field(min_length=1)
    timeframe: str
    kind: WatchKind
    params: WatchParams
    interval_seconds: Annotated[int, Field(gt=0)]
    enabled: bool
    last_state: bool | None
    created_at: datetime
    note: Annotated[str, Field(max_length=NOTE_MAX_LENGTH)] | None = None
    # Evaluator memory for the kinds a bool cannot hold (the band side and last
    # fire of a level cross, the pivots already broken, the zone a position or
    # funding print sits in). `None` until the first evaluation: armed, not fired.
    state: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _validate_consistency(self) -> Watch:
        """`timeframe` in the canonical registry; `params` type matching `kind`."""
        if self.timeframe not in registry_timeframes():
            raise ValueError(
                f"unknown timeframe {self.timeframe!r} "
                f"(supported: {sorted(registry_timeframes())})",
            )
        if self.kind == "structure_break" and self.timeframe not in STRUCTURE_BREAK_TIMEFRAMES:
            raise ValueError(
                f"structure_break reads 4h or 1d swings, got timeframe {self.timeframe!r}"
            )
        expected = _PARAMS_MODEL_BY_KIND[self.kind]
        if not isinstance(self.params, expected):
            raise ValueError(
                f"params type {type(self.params).__name__} does not match "
                f"kind {self.kind!r} (expected {expected.__name__})",
            )
        return self


class Alert(BaseModel):
    """A fired alert read back from history.

    `payload` is the stored `alert.triggered v1` condition-only JSON — kept
    generic here (the typed payload model lives with the wire vocabulary in
    `events/`, phase 3), so history reads don't couple to payload versioning.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    watch_id: int
    fired_at: datetime
    payload: dict[str, Any]


__all__ = [
    "INDICATOR_IDS",
    "NOTE_MAX_LENGTH",
    "PATTERN_NAMES",
    "SEVERITY_BY_KIND",
    "STRUCTURE_BREAK_TIMEFRAMES",
    "WATCH_KINDS",
    "Alert",
    "FundingExtremeParams",
    "IndicatorId",
    "IndicatorThresholdParams",
    "LevelCrossParams",
    "PatternName",
    "PatternParams",
    "PositionStopDistanceParams",
    "Severity",
    "StructureBreakParams",
    "ThresholdOperator",
    "UnknownWatchKindError",
    "Watch",
    "WatchKind",
    "WatchParams",
    "validate_watch_params",
]
