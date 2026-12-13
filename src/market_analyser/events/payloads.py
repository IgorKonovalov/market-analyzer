"""Typed SSE event payload schemas + the event-type registry (ADR-0017).

The ~20 per-version Pydantic envelope schemas the `EventBus` validates against,
plus the `TYPE_REGISTRY` that maps each wire type string to its payload model.
The shared chart value-types the `chart.*` schemas compose (`OverlaySpec`,
`Marker`, `TrendPoint`, `TrendlineSpec`) live in `events/chart_types.py`.

Split out of `events/__init__.py` in Plan 0072 phase 2 so the schema vocabulary
and the pub/sub runtime (`events/bus.py`) live apart; `events/__init__.py`
re-exports everything so `from market_analyser.events import EventBus, <payload>`
is unchanged. Introspected by `apiref` (the events surface) via `TYPE_REGISTRY`.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from market_analyser.alerts.types import Severity, WatchKind
from market_analyser.analysis.types import Divergence
from market_analyser.events.chart_types import OverlaySpec, TrendlineSpec
from market_analyser.events.drawing_types import DrawingSpec


class ChartShowPayloadV1(BaseModel):
    """`chart.show v1` payload: render this chart fresh."""

    VERSION: ClassVar[int] = 1
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str
    timeframe: str
    range_start: datetime
    range_end: datetime
    overlays: list[OverlaySpec] | None = None


class ChartUpdatePayloadV1(BaseModel):
    """`chart.update v1` payload: apply delta to the chart for symbol+timeframe."""

    VERSION: ClassVar[int] = 1
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str
    timeframe: str
    overlays: list[OverlaySpec] | None = None
    range_start: datetime | None = None
    range_end: datetime | None = None
    focus_bar: datetime | None = None


class ChartTrendlinesPayloadV1(BaseModel):
    """`chart.trendlines v1` payload: layer sloped pattern lines onto the chart
    already showing `symbol`/`timeframe` (ADR-0059, Plan 0064).

    Trendlines live on their OWN channel — not on `chart.show`/`chart.update` —
    so a plain `chart.show` can no longer wipe them and they are recomputed from
    current bars (never persisted). Active-chart-gated in the renderer exactly
    like `chart.highlight`: the reducer applies it only when `symbol`+`timeframe`
    match the chart on screen."""

    VERSION: ClassVar[int] = 1
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str
    timeframe: str
    trendlines: list[TrendlineSpec]


class ChartDivergencesPayloadV1(BaseModel):
    """`chart.divergences v1` payload: layer price↔oscillator divergence segments
    onto the chart already showing `symbol`/`timeframe` (ADR-0090, Plan 0091).

    A divergence is two connecting segments across TWO panes — the price pivots on
    the price pane (pane 0) and the matched oscillator pivots on that oscillator's
    own v5 pane — geometry no single-pane channel (`chart.trendlines`) can carry.
    Each `Divergence` rides inline (the `chart.highlight`/`Marker` precedent): it is
    already pure geometry, and its `oscillator` field is the pane-routing key the
    renderer uses to pick which oscillator pane the second segment attaches to.

    Its own channel — not `chart.show`/`chart.update` — so a plain `chart.show`
    can no longer wipe it, and derived (never persisted), recomputed from bars.
    Active-chart-gated in the renderer exactly like `chart.trendlines`: the reducer
    applies it only when `symbol`+`timeframe` match the chart on screen."""

    VERSION: ClassVar[int] = 1
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str
    timeframe: str
    divergences: list[Divergence]


class ChartAnnotationsPayloadV1(BaseModel):
    """`chart.annotations v1` payload: the AGENT's freeform-drawing set for a
    symbol (ADR-0091, Plan 0097) — a declarative replace, mirroring how
    `chart.update` replaces the agent overlay set. An empty `drawings` list is
    the legitimate "clear my annotations for this symbol" message.

    Per-symbol, NOT per-(symbol, timeframe): a drawing is anchored to
    `(time, price)` and renders across every timeframe, so no `timeframe`
    field exists here (unlike every other `chart.*` payload).

    Agent-only by construction: user drawings never cross the wire (they live
    in the renderer's `ma.userDrawings`), so every spec on this channel must
    carry `provenance="agent"` — enforced structurally below, the same way
    `Recommendation.label` pins its literal. Not persisted by the renderer;
    the agent re-pushes (the ADR-0077 agent-overlay symmetry)."""

    VERSION: ClassVar[int] = 1
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str
    drawings: list[DrawingSpec]

    @model_validator(mode="after")
    def _validate_agent_set(self) -> ChartAnnotationsPayloadV1:
        """Only agent-provenance specs may ride the wire, and the declarative
        set must be unambiguous — a duplicated drawing id is malformed input,
        rejected (never silently deduped)."""
        for spec in self.drawings:
            if spec.provenance != "agent":
                raise ValueError(
                    "chart.annotations carries agent drawings only; "
                    f"got provenance {spec.provenance!r} on drawing {spec.id!r}"
                )
        ids = [spec.id for spec in self.drawings]
        if len(ids) != len(set(ids)):
            dupes = sorted({i for i in ids if ids.count(i) > 1})
            raise ValueError(f"duplicate drawing id(s) in annotation set: {dupes}")
        return self


class ChartUpdateDroppedPayloadV1(BaseModel):
    """Synthetic notice emitted when a subscriber's queue overflowed.

    Carries no fields — the renderer's job is to reconcile state when it sees
    this, not to consume the contents of the dropped frames.
    """

    VERSION: ClassVar[int] = 1
    model_config = ConfigDict(frozen=True, extra="forbid")


class GapWindow(BaseModel):
    """A single `[start, end]` coverage gap the backfill is (or was) filling.
    Shared by the `ohlcv.backfill_started` event and the `backfill_ohlcv` tool
    response (Plan 0013)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    start: datetime
    end: datetime


class OhlcvBackfillStartedPayloadV1(BaseModel):
    """`ohlcv.backfill_started v1`: a backfill fetch began for symbol+timeframe.
    Emitted before the upstream call so the renderer can show its spinner."""

    VERSION: ClassVar[int] = 1
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str
    timeframe: str
    gaps: list[GapWindow]


class OhlcvBackfilledPayloadV1(BaseModel):
    """`ohlcv.backfilled v1`: a backfill completed; the cache is now hot for the
    `[range_start, range_end]` span. The renderer refetches `/ohlcv` on this."""

    VERSION: ClassVar[int] = 1
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str
    timeframe: str
    range_start: datetime
    range_end: datetime
    bars_added: int


class OhlcvBackfillFailedPayloadV1(BaseModel):
    """`ohlcv.backfill_failed v1`: a backfill failed with a typed reason. The
    literal set is closed so the renderer can branch on it exhaustively."""

    VERSION: ClassVar[int] = 1
    model_config = ConfigDict(frozen=True, extra="forbid")

    symbol: str
    timeframe: str
    reason: Literal["rate_limited", "upstream_unavailable", "unknown_symbol", "history_exceeded"]
    message: str


class AlertTriggeredPayloadV1(BaseModel):
    """`alert.triggered v1` payload (Plan 0060, ADR-0055): a watch's condition
    transitioned false→true on its latest evaluation.

    **Condition-only** by construction: the triggering fact (`condition`, a
    human-readable statement like ``rsi 28.44 < 30``), the numbers behind it
    (`values`), and identity/timing fields. Deliberately absent: direction,
    action, conviction, side, size — an alert from a background loop must
    never cross the ADR-0029 advisory boundary (`extra="forbid"` plus the
    schema test in `tests/alerts/test_scheduler.py` pin this).
    """

    VERSION: ClassVar[int] = 1
    model_config = ConfigDict(frozen=True, extra="forbid")

    watch_id: int
    symbol: str
    timeframe: str
    kind: WatchKind
    fired_at: datetime
    condition: str
    values: dict[str, float]
    # Delivery tier: `critical` raises an OS notification in the viewer (ADR-0094).
    severity: Severity = "info"
    # Dedup key `kind|symbol|level|direction`: a repeat inside the watch's window
    # bumps `repeat_count` on the stored alert instead of firing again.
    fingerprint: str | None = None
    repeat_count: int = 1


TYPE_REGISTRY: dict[str, type[BaseModel]] = {
    "chart.show": ChartShowPayloadV1,
    "chart.update": ChartUpdatePayloadV1,
    "chart.trendlines": ChartTrendlinesPayloadV1,
    "chart.divergences": ChartDivergencesPayloadV1,
    "chart.annotations": ChartAnnotationsPayloadV1,
    "chart.update_dropped": ChartUpdateDroppedPayloadV1,
    "ohlcv.backfill_started": OhlcvBackfillStartedPayloadV1,
    "ohlcv.backfilled": OhlcvBackfilledPayloadV1,
    "ohlcv.backfill_failed": OhlcvBackfillFailedPayloadV1,
    "alert.triggered": AlertTriggeredPayloadV1,
}


__all__ = [
    "TYPE_REGISTRY",
    "AlertTriggeredPayloadV1",
    "ChartAnnotationsPayloadV1",
    "ChartDivergencesPayloadV1",
    "ChartShowPayloadV1",
    "ChartTrendlinesPayloadV1",
    "ChartUpdateDroppedPayloadV1",
    "ChartUpdatePayloadV1",
    "GapWindow",
    "OhlcvBackfillFailedPayloadV1",
    "OhlcvBackfillStartedPayloadV1",
    "OhlcvBackfilledPayloadV1",
]
