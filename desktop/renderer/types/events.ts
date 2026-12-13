/**
 * Hand-written TS mirror of the SSE envelope schema from
 * `src/market_analyser/events/payloads.py` (Plan 0007 phase 2).
 *
 * Why hand-written: the pydantic payload models are internal to the event
 * bus, not bound to any FastAPI response_model, so they don't surface in
 * `components.schemas` of the OpenAPI dump — the gen-types pipeline can't
 * emit them automatically. The parity guard is `events.test.ts`, which
 * dumps `model_json_schema()` from each pydantic model and asserts the
 * literal sets + field names + required flags here match.
 *
 * If you change a pydantic field, change this file too, then run
 * `pnpm --filter desktop test -- events.test.ts` to confirm the parity
 * test still passes.
 */

export type OverlayKind =
  | 'ema'
  | 'sma'
  | 'rsi'
  | 'macd'
  | 'bbands'
  | 'price_line'
  | 'supertrend'
  | 'ichimoku'
  | 'obv'
  // Plan 0091 momentum oscillators — each drawn in its own v5 sub-pane.
  | 'stochastic'
  | 'stoch_rsi'
  | 'cci'
  | 'williams_r'
  | 'roc'
  // Plan 0091 money-flow — each drawn in its own v5 sub-pane.
  | 'mfi'
  | 'cmf'
  | 'ad_line'
  // Plan 0092 price-structure geometry overlays — drawn on the price pane.
  | 'fibonacci'
  | 'pivot_points'
  | 'anchored_vwap'

/** Support/resistance role for a `price_line` overlay; absent for plain levels. */
export type PriceLineRole = 'support' | 'resistance'

/** Fibonacci grid kind for a `fibonacci` overlay (Plan 0092); absent ⇒ retracement. */
export type FibKind = 'retracement' | 'extension'

/** Pivot-point method for a `pivot_points` overlay (Plan 0092); absent ⇒ floor. */
export type PivotMethod = 'floor' | 'camarilla' | 'woodie'

/** Mirror of the pydantic `OverlaySpec`. One model carries two disjoint families
 * (the sidecar's `_validate_kind_fields` keeps them so): indicator overlays use
 * `period` (+ `supertrend`'s ATR `multiplier`); a `price_line` carries `price` +
 * `label` (+ optional `role`) — the channel the agent pushes S/R levels through
 * (Plan 0047). The non-applicable fields are absent on the wire (the bus dumps
 * with `exclude_none`). `supertrend` (Plan 0049) is an additive indicator kind;
 * `ichimoku` (Plan 0073) is another, carrying its own four optional period fields
 * (`conversion`/`base`/`span_b`/`displacement`) — absent ⇒ the renderer applies
 * the classic 9/26/52/26 defaults. `obv` (Plan 0076) is a fieldless indicator kind
 * (OBV is cumulative/unparameterized); it always draws in its own bottom strip.
 * Plan 0092 adds the price-structure geometry overlays `fibonacci` /
 * `pivot_points` / `anchored_vwap`, each carrying its own optional params
 * (`fib_kind` + the four explicit-anchor fields; `method`; `anchor_ts`) — absent
 * ⇒ the renderer auto-anchors from the bars it holds (ADR-0077 client path). Kept
 * disjoint from the other families by the sidecar's `_validate_kind_fields`. */
export interface OverlaySpec {
  kind: OverlayKind
  period?: number | null
  /** Supertrend's ATR multiplier (Plan 0049); reused as Bollinger's std-dev
   * multiplier `k` (Plan 0082); absent on the other kinds. */
  multiplier?: number | null
  /** Ichimoku period fields (Plan 0073); absent on the other kinds. */
  conversion?: number | null
  base?: number | null
  span_b?: number | null
  displacement?: number | null
  price?: number | null
  label?: string | null
  role?: PriceLineRole | null
  /** `fibonacci`-only params (Plan 0092): the grid kind + an optional explicit
   * swing anchor (all four supplied together or none). Absent ⇒ auto-anchor. */
  fib_kind?: FibKind | null
  /** ISO 8601 UTC timestamp. */
  high_anchor_ts?: string | null
  high_anchor_price?: number | null
  /** ISO 8601 UTC timestamp. */
  low_anchor_ts?: string | null
  low_anchor_price?: number | null
  /** `pivot_points`-only method (Plan 0092); absent ⇒ floor. */
  method?: PivotMethod | null
  /** `anchored_vwap`-only anchor (Plan 0092); ISO 8601 UTC timestamp. Absent ⇒
   * the renderer auto-anchors to the dominant-swing start. */
  anchor_ts?: string | null
}

export type MarkerKind = 'bullish_marker' | 'bearish_marker' | 'neutral_marker'

/** Mirror of the pydantic `Marker` (Plan 0049 / ADR-0045). The base shape is a
 * point arrow at `event_ts`; the additive fields carry first-class pattern
 * identity (`pattern`), an optional bar span for multi-bar patterns
 * (`span_start_ts`/`span_end_ts`, present together or not at all), and the
 * detector `strength`. `kind` gains `neutral_marker` so doji et al. render. All
 * additions are absent on the wire when unset (the bus dumps with
 * `exclude_none`), so a legacy point marker is `{event_ts, kind, label?}`. */
export interface Marker {
  event_ts: string
  kind: MarkerKind
  label?: string | null
  pattern?: string | null
  span_start_ts?: string | null
  span_end_ts?: string | null
  strength?: number | null
}

/** Mirror of the pydantic `TrendPoint` (ADR-0049 / Plan 0052): one `(time, price)`
 * anchor of a trendline. `ts` is an ISO timestamp, not a bar index — consistent
 * with `Marker.event_ts`, so the renderer maps it the same way. */
export interface TrendPoint {
  ts: string
  price: number
}

export type TrendlineRole =
  | 'neckline'
  | 'upper_trendline'
  | 'lower_trendline'
  | 'projection'
  | 'skeleton'
  // The horizontal line through a double top/bottom's two matching extremes
  // (Plan 0083 ph8) — a plain 2-point line the renderer strokes with no special
  // handling; declared here so the wire role is type-complete.
  | 'base'

export type TrendlineStyle = 'solid' | 'dashed'

/** Mirror of the pydantic `TrendlineSpec` (ADR-0049 / Plan 0052): a sloped
 * multi-point line (a head-and-shoulders neckline, one bounding trendline of a
 * triangle/wedge). `points` carries ≥2 anchors (validated sidecar-side). `style`
 * is the forming-vs-confirmed cue (`dashed` = forming, `solid` = confirmed); it
 * has a pydantic default of `"solid"` (so it is not in the schema's `required`
 * set) but is never `None`, so under the bus's `exclude_none` dump it is ALWAYS
 * present on the wire — hence required here. `role`/`label`/`pattern` default to
 * `None` and are absent when unset. */
export interface TrendlineSpec {
  points: TrendPoint[]
  role?: TrendlineRole | null
  style: TrendlineStyle
  label?: string | null
  pattern?: string | null
}

/** Mirror of the pydantic `TimePricePoint` (Plan 0097 / ADR-0091): one
 * `(time, price)` anchor of a freeform drawing. `ts` is an ISO timestamp (not a
 * bar index), so a drawing survives timeframe switches. Both fields required.
 * For an `hline` only `price` is meaningful; for a `vline` only `ts`. */
export interface TimePricePoint {
  ts: string
  price: number
}

/** Mirror of the pydantic `DrawingStyle` (Plan 0097): optional per-drawing style;
 * absent fields fall to the renderer defaults. Both are `| None` in pydantic and
 * `exclude_none`-stripped from the wire — hence optional here. */
export interface DrawingStyle {
  color?: string | null
  width?: number | null
}

/** The eleven freeform-drawing geometry kinds: six from Plan 0097 / ADR-0091, five
 * trading-idea kinds from Plan 0104 / ADR-0099 (two position boxes + three range
 * measures). */
export type DrawingKind =
  | 'trendline'
  | 'ray'
  | 'hline'
  | 'vline'
  | 'rect'
  | 'fib'
  | 'long_position'
  | 'short_position'
  | 'date_range'
  | 'price_range'
  | 'date_price_range'

/** Who authored a drawing — the merge + edit-affordance discriminator (ADR-0091):
 * `user` drawings are editable and renderer-local; `agent` drawings are hide-only
 * and arrive over the `chart.annotations` wire. */
export type DrawingProvenance = 'agent' | 'user'

/** Mirror of the pydantic `DrawingSpec` (Plan 0097 / ADR-0091): one freeform chart
 * drawing — the shared shape for both the agent wire source (`chart.annotations`)
 * and the renderer's user-local persistence (`ma.userDrawings`). Anchored to
 * `(time, price)`, so it renders across every timeframe (per-symbol, no timeframe
 * field anywhere). `points` count is fixed per kind (1 for hline/vline, 2 for the
 * rest — validated sidecar-side). `id` has a pydantic default-factory (uuid4 hex)
 * so it is NOT in the schema's `required` set but is ALWAYS present on the wire —
 * hence required here (the `TrendlineSpec.style` precedent). `style` defaults to
 * None and is `exclude_none`-stripped — hence optional.
 *
 * Plan 0104 adds four optional fields: `stop`/`target` (the position kinds' price
 * levels — required on `long_position`/`short_position`, absent elsewhere; the
 * sidecar validates the `stop < entry < target` / `target < entry < stop` ordering)
 * and `rationale`/`basis` (an agent-placed position's advisory obligation, ADR-0029;
 * user drawings carry neither). All four are `| None` in pydantic and
 * `exclude_none`-stripped from the wire — hence optional here. */
export interface DrawingSpec {
  kind: DrawingKind
  points: TimePricePoint[]
  stop?: number | null
  target?: number | null
  /** Position kinds only (Plan 0118): further targets, liquidation, invalidation. */
  targets?: number[] | null
  liquidation?: number | null
  invalidation?: number | null
  rationale?: string | null
  basis?: string | null
  provenance: DrawingProvenance
  style?: DrawingStyle | null
  id: string
}

/** Mirror of the pydantic `ChartAnnotationsPayloadV1` (Plan 0097 / ADR-0091): the
 * AGENT's freeform-drawing set for a symbol — a declarative replace (an empty
 * list clears it). Per-SYMBOL, so there is deliberately NO `timeframe` field
 * (unlike every other `chart.*` payload) — a drawing renders across every
 * timeframe. Every spec carries `provenance: "agent"` (the sidecar enforces it);
 * user drawings never ride this channel. */
export interface ChartAnnotationsPayloadV1 {
  symbol: string
  drawings: DrawingSpec[]
}

export interface ChartShowPayloadV1 {
  symbol: string
  timeframe: string
  range_start: string
  range_end: string
  overlays?: OverlaySpec[] | null
}

export interface ChartUpdatePayloadV1 {
  symbol: string
  timeframe: string
  overlays?: OverlaySpec[] | null
  range_start?: string | null
  range_end?: string | null
  focus_bar?: string | null
}

/** Mirror of the pydantic `ChartTrendlinesPayloadV1` (ADR-0059 / Plan 0064):
 * sloped pattern lines on their OWN channel — moved off `chart.show`/`chart.update`
 * so a plain `chart.show` can't wipe them. Active-chart-gated in the reducer;
 * pushed by the agent's chart-pattern tool (never persisted). */
export interface ChartTrendlinesPayloadV1 {
  symbol: string
  timeframe: string
  trendlines: TrendlineSpec[]
}

/** Mirror of the pydantic `PivotPoint` (Plan 0052): a pure `(time, price)` anchor.
 * Shared geometry shape the divergence segments consume — on an oscillator pivot,
 * `price` carries the oscillator VALUE at that pivot (its y on the oscillator pane). */
export interface PivotPoint {
  ts: string
  price: number
}

/** Mirror of the pydantic `DivergenceKind` literal (Plan 0091): the four
 * price↔oscillator divergence classes (regular/hidden × bullish/bearish). */
export type DivergenceKind =
  | 'regular_bullish'
  | 'regular_bearish'
  | 'hidden_bullish'
  | 'hidden_bearish'

/** Mirror of the pydantic `Divergence` (Plan 0091, ADR-0090): a price↔oscillator
 * divergence over confirmed swing pivots. `oscillator` is the pane-routing key
 * (which oscillator pane the second segment draws on); `price_pivots` /
 * `oscillator_pivots` are the two anchors each (older first); `bar_index` is the
 * confirming bar (trailing knowability); `strength` is a detector 0..1 magnitude,
 * not a probability. Conditions-only geometry — never a buy/sell call. */
export interface Divergence {
  oscillator: 'rsi' | 'macd_hist' | 'obv' | 'mfi'
  kind: DivergenceKind
  price_pivots: PivotPoint[]
  oscillator_pivots: PivotPoint[]
  bar_index: number
  strength: number
}

/** Mirror of the pydantic `ChartDivergencesPayloadV1` (ADR-0090 / Plan 0091):
 * price↔oscillator divergences on their OWN cross-pane channel — each drawn as
 * two segments (price pivots on pane 0, oscillator pivots on that oscillator's own
 * v5 pane). Active-chart-gated in the reducer like `chart.trendlines`; derived,
 * never persisted. Carries the `Divergence` model inline. */
export interface ChartDivergencesPayloadV1 {
  symbol: string
  timeframe: string
  divergences: Divergence[]
}

/** A single [start, end] coverage gap a backfill is/was filling (Plan 0013). */
export interface GapWindow {
  start: string
  end: string
}

export interface OhlcvBackfillStartedPayloadV1 {
  symbol: string
  timeframe: string
  gaps: GapWindow[]
}

export interface OhlcvBackfilledPayloadV1 {
  symbol: string
  timeframe: string
  range_start: string
  range_end: string
  bars_added: number
}

/** Closed set — mirror of the pydantic `Literal` on `OhlcvBackfillFailedPayloadV1.reason`. */
export type BackfillFailureReason = 'rate_limited' | 'upstream_unavailable' | 'unknown_symbol'

export interface OhlcvBackfillFailedPayloadV1 {
  symbol: string
  timeframe: string
  reason: BackfillFailureReason
  message: string
}

/** Closed set — mirror of the pydantic `Literal` on `AlertTriggeredPayloadV1.kind`. */
export type WatchKind =
  | 'indicator_threshold'
  | 'pattern'
  | 'level_cross'
  | 'structure_break'
  | 'position_stop_distance'
  | 'funding_extreme'

/** Delivery tier: `critical` also raises an OS notification (ADR-0094). */
export type AlertSeverity = 'info' | 'warning' | 'critical'

/** Mirror of the pydantic `AlertTriggeredPayloadV1` (Plan 0060 / ADR-0055): a
 * watch's condition transitioned false→true. Condition-only by construction
 * (ADR-0029) — `condition` is the human-readable fact (e.g. `rsi 28.44 < 30`),
 * `values` the numbers behind it; there is deliberately no direction/action/
 * conviction field. Unlike the older event mirrors, this payload is ALSO
 * Zod-validated at the SSE boundary (`schemas/alertTriggered.ts`) — the
 * standing SSE-validation follow-up pattern starts here. */
export interface AlertTriggeredPayloadV1 {
  watch_id: number
  symbol: string
  timeframe: string
  kind: WatchKind
  /** ISO 8601 UTC timestamp. */
  fired_at: string
  condition: string
  values: Record<string, number>
  severity: AlertSeverity
  /** Dedup key `kind|symbol|level|direction`; repeats bump `repeat_count`. */
  fingerprint: string | null
  repeat_count: number
}
export type EnvelopeType =
  | 'chart.show'
  | 'chart.update'
  | 'chart.trendlines'
  | 'chart.divergences'
  | 'chart.annotations'
  | 'chart.update_dropped'
  | 'ohlcv.backfill_started'
  | 'ohlcv.backfilled'
  | 'ohlcv.backfill_failed'
  | 'alert.triggered'

export interface Envelope<T = unknown> {
  type: string
  version: number
  ts: string
  payload: T
}

export type ChartShowEnvelope = Envelope<ChartShowPayloadV1> & { type: 'chart.show'; version: 1 }
export type ChartUpdateEnvelope = Envelope<ChartUpdatePayloadV1> & {
  type: 'chart.update'
  version: 1
}
export type ChartTrendlinesEnvelope = Envelope<ChartTrendlinesPayloadV1> & {
  type: 'chart.trendlines'
  version: 1
}
export type ChartDivergencesEnvelope = Envelope<ChartDivergencesPayloadV1> & {
  type: 'chart.divergences'
  version: 1
}
export type ChartAnnotationsEnvelope = Envelope<ChartAnnotationsPayloadV1> & {
  type: 'chart.annotations'
  version: 1
}
export type OhlcvBackfillStartedEnvelope = Envelope<OhlcvBackfillStartedPayloadV1> & {
  type: 'ohlcv.backfill_started'
  version: 1
}
export type OhlcvBackfilledEnvelope = Envelope<OhlcvBackfilledPayloadV1> & {
  type: 'ohlcv.backfilled'
  version: 1
}
export type OhlcvBackfillFailedEnvelope = Envelope<OhlcvBackfillFailedPayloadV1> & {
  type: 'ohlcv.backfill_failed'
  version: 1
}
export type AlertTriggeredEnvelope = Envelope<AlertTriggeredPayloadV1> & {
  type: 'alert.triggered'
  version: 1
}
