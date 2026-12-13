/**
 * Parity guard: assert the hand-written TS in `events.ts` matches the
 * pydantic payload models in `src/market_analyser/events/payloads.py`.
 *
 * The pipeline is a one-shot subprocess that dumps each model's JSON schema
 * and prints them all as one JSON object. We then assert, per model:
 *   - the property names match the TS interface members,
 *   - the `required` set matches the TS non-optional members,
 *   - any literal/enum field's set matches the TS literal union.
 *
 * If this test fails after a pydantic change, update `events.ts` to match.
 * If it fails after a TS-only change, you broke the mirror — revert or
 * propagate to pydantic via /architect.
 *
 * The subprocess uses `uv run --no-sync` per the pattern in
 * `desktop/scripts/gen-types.mjs`.
 */
import { spawnSync } from 'node:child_process'
import { resolve } from 'node:path'

interface JsonSchema {
  properties?: Record<string, JsonSchema>
  required?: string[]
  enum?: unknown[]
  const?: unknown
  type?: string | string[]
  anyOf?: JsonSchema[]
  $ref?: string
  $defs?: Record<string, JsonSchema>
  items?: JsonSchema
}

interface DumpedSchemas {
  OverlaySpec: JsonSchema
  Marker: JsonSchema
  TrendPoint: JsonSchema
  TrendlineSpec: JsonSchema
  TimePricePoint: JsonSchema
  DrawingStyle: JsonSchema
  DrawingSpec: JsonSchema
  ChartAnnotationsPayloadV1: JsonSchema
  ChartShowPayloadV1: JsonSchema
  ChartUpdatePayloadV1: JsonSchema
  ChartTrendlinesPayloadV1: JsonSchema
  PivotPoint: JsonSchema
  Divergence: JsonSchema
  ChartDivergencesPayloadV1: JsonSchema
  GapWindow: JsonSchema
  OhlcvBackfillStartedPayloadV1: JsonSchema
  OhlcvBackfilledPayloadV1: JsonSchema
  OhlcvBackfillFailedPayloadV1: JsonSchema
  AlertTriggeredPayloadV1: JsonSchema
}

const REPO_ROOT = resolve(__dirname, '..', '..', '..')

function dumpPydanticSchemas(): DumpedSchemas {
  const script = [
    'import json',
    'from market_analyser.events import (',
    '    OverlaySpec, Marker,',
    '    TrendPoint, TrendlineSpec,',
    '    TimePricePoint, DrawingStyle, DrawingSpec,',
    '    ChartShowPayloadV1, ChartUpdatePayloadV1,',
    '    ChartTrendlinesPayloadV1,',
    '    ChartDivergencesPayloadV1, ChartAnnotationsPayloadV1,',
    '    GapWindow, OhlcvBackfillStartedPayloadV1,',
    '    OhlcvBackfilledPayloadV1, OhlcvBackfillFailedPayloadV1,',
    '    AlertTriggeredPayloadV1,',
    ')',
    'from market_analyser.analysis.types import Divergence, PivotPoint',
    'print(json.dumps({',
    '    "OverlaySpec": OverlaySpec.model_json_schema(),',
    '    "Marker": Marker.model_json_schema(),',
    '    "TrendPoint": TrendPoint.model_json_schema(),',
    '    "TrendlineSpec": TrendlineSpec.model_json_schema(),',
    '    "TimePricePoint": TimePricePoint.model_json_schema(),',
    '    "DrawingStyle": DrawingStyle.model_json_schema(),',
    '    "DrawingSpec": DrawingSpec.model_json_schema(),',
    '    "ChartAnnotationsPayloadV1": ChartAnnotationsPayloadV1.model_json_schema(),',
    '    "ChartShowPayloadV1": ChartShowPayloadV1.model_json_schema(),',
    '    "ChartUpdatePayloadV1": ChartUpdatePayloadV1.model_json_schema(),',
    '    "ChartTrendlinesPayloadV1": ChartTrendlinesPayloadV1.model_json_schema(),',
    '    "PivotPoint": PivotPoint.model_json_schema(),',
    '    "Divergence": Divergence.model_json_schema(),',
    '    "ChartDivergencesPayloadV1": ChartDivergencesPayloadV1.model_json_schema(),',
    '    "GapWindow": GapWindow.model_json_schema(),',
    '    "OhlcvBackfillStartedPayloadV1": OhlcvBackfillStartedPayloadV1.model_json_schema(),',
    '    "OhlcvBackfilledPayloadV1": OhlcvBackfilledPayloadV1.model_json_schema(),',
    '    "OhlcvBackfillFailedPayloadV1": OhlcvBackfillFailedPayloadV1.model_json_schema(),',
    '    "AlertTriggeredPayloadV1": AlertTriggeredPayloadV1.model_json_schema(),',
    '}))',
  ].join('\n')

  const result = spawnSync('uv', ['run', '--no-sync', 'python', '-c', script], {
    cwd: REPO_ROOT,
    encoding: 'utf-8',
    shell: false,
  })
  if (result.status !== 0) {
    throw new Error(`pydantic schema dump failed (${result.status}): ${result.stderr}`)
  }
  return JSON.parse(result.stdout) as DumpedSchemas
}

function propertyNames(schema: JsonSchema): string[] {
  return Object.keys(schema.properties ?? {}).sort()
}

function requiredNames(schema: JsonSchema): string[] {
  return (schema.required ?? []).slice().sort()
}

/**
 * Pydantic emits a `Literal[...]` field as either an inline `enum` array, OR
 * (for fields whose value is a referenced enum class) as `$ref` pointing into
 * `$defs[<name>].enum`. We collapse both shapes to a sorted string[] of the
 * permitted values.
 */
function literalValues(schema: JsonSchema, fieldName: string): string[] | null {
  const fieldSchema = schema.properties?.[fieldName]
  if (!fieldSchema) return null

  if (Array.isArray(fieldSchema.enum)) {
    return fieldSchema.enum.map(String).sort()
  }
  if (typeof fieldSchema.$ref === 'string') {
    const refName = fieldSchema.$ref.replace(/^#\/\$defs\//, '')
    const defined = schema.$defs?.[refName]
    if (defined && Array.isArray(defined.enum)) {
      return defined.enum.map(String).sort()
    }
  }
  return null
}

// Subprocess takes ~1–2 s; let Jest give it room.
jest.setTimeout(30_000)

describe('SSE envelope schema parity (TS ↔ pydantic)', () => {
  let dumped: DumpedSchemas

  beforeAll(() => {
    dumped = dumpPydanticSchemas()
  })

  it('OverlaySpec fields match (price_line adds price/label/role; supertrend adds multiplier; ichimoku adds four periods; Plan 0092 adds fib/pivot/anchored-vwap params)', () => {
    expect(propertyNames(dumped.OverlaySpec)).toEqual([
      'anchor_ts',
      'base',
      'conversion',
      'displacement',
      'fib_kind',
      'high_anchor_price',
      'high_anchor_ts',
      'kind',
      'label',
      'low_anchor_price',
      'low_anchor_ts',
      'method',
      'multiplier',
      'period',
      'price',
      'role',
      'span_b',
    ])
    // Every field but `kind` defaults to None → not required (price_line's
    // price+label and the Plan-0092 kind params are enforced by the cross-field
    // validator, not `required`).
    expect(requiredNames(dumped.OverlaySpec)).toEqual(['kind'])
    expect(literalValues(dumped.OverlaySpec, 'kind')).toEqual(
      [
        'ad_line',
        'anchored_vwap',
        'bbands',
        'cci',
        'cmf',
        'ema',
        'fibonacci',
        'ichimoku',
        'macd',
        'mfi',
        'obv',
        'pivot_points',
        'price_line',
        'roc',
        'rsi',
        'sma',
        'stoch_rsi',
        'stochastic',
        'supertrend',
        'williams_r',
      ].sort(),
    )
    // `role`/`fib_kind`/`method` are optional Literals (`| None`), emitted as
    // `anyOf` rather than a top-level `enum`, so `literalValues` (enum/$ref only)
    // can't read them — the property-name + required checks pin their optionality.
  })

  it('Marker fields match (pattern/span/strength added; neutral_marker kind)', () => {
    expect(propertyNames(dumped.Marker)).toEqual([
      'event_ts',
      'kind',
      'label',
      'pattern',
      'span_end_ts',
      'span_start_ts',
      'strength',
    ])
    expect(requiredNames(dumped.Marker)).toEqual(['event_ts', 'kind'])
    expect(literalValues(dumped.Marker, 'kind')).toEqual(
      ['bearish_marker', 'bullish_marker', 'neutral_marker'].sort(),
    )
  })

  it('TrendPoint fields match (both anchors required)', () => {
    expect(propertyNames(dumped.TrendPoint)).toEqual(['price', 'ts'])
    expect(requiredNames(dumped.TrendPoint)).toEqual(['price', 'ts'])
  })

  it('TrendlineSpec fields match (points required; style is a closed solid/dashed set)', () => {
    expect(propertyNames(dumped.TrendlineSpec)).toEqual([
      'label',
      'pattern',
      'points',
      'role',
      'style',
    ])
    // `style` has a non-None default ("solid") → not in `required`, but it is
    // never None so `exclude_none` keeps it on the wire — the TS marks it
    // required. role/label/pattern default to None → optional both sides.
    expect(requiredNames(dumped.TrendlineSpec)).toEqual(['points'])
    expect(literalValues(dumped.TrendlineSpec, 'style')).toEqual(['dashed', 'solid'])
    // `role` is an optional Literal (`| None`), emitted as `anyOf` rather than a
    // top-level `enum` (same shape as OverlaySpec.role) — presence/optionality
    // are pinned by the property-name + required checks above.
  })

  it('TimePricePoint fields match (both anchors required; Plan 0097)', () => {
    expect(propertyNames(dumped.TimePricePoint)).toEqual(['price', 'ts'])
    expect(requiredNames(dumped.TimePricePoint)).toEqual(['price', 'ts'])
  })

  it('DrawingStyle fields match (both optional; Plan 0097)', () => {
    expect(propertyNames(dumped.DrawingStyle)).toEqual(['color', 'width'])
    expect(requiredNames(dumped.DrawingStyle)).toEqual([])
  })

  it('DrawingSpec fields match (eleven kinds; stop/target/rationale/basis added; id always on the wire; Plan 0097+0104 / ADR-0091/0099)', () => {
    expect(propertyNames(dumped.DrawingSpec)).toEqual([
      'basis',
      'id',
      'invalidation',
      'kind',
      'liquidation',
      'points',
      'provenance',
      'rationale',
      'stop',
      'style',
      'target',
      'targets',
    ])
    // `id` has a default_factory → NOT in pydantic `required`, but it is always
    // present on the wire (generated when omitted), so the TS marks it required.
    // `style` defaults to None → optional both sides. `stop`/`target`/`rationale`/
    // `basis` (Plan 0104) all default to None and are `exclude_none`-stripped —
    // optional both sides (required on position kinds by the model validator, not
    // by schema `required`).
    expect(requiredNames(dumped.DrawingSpec)).toEqual(['kind', 'points', 'provenance'])
    expect(literalValues(dumped.DrawingSpec, 'kind')).toEqual(
      [
        'date_price_range',
        'date_range',
        'fib',
        'hline',
        'long_position',
        'price_range',
        'ray',
        'rect',
        'short_position',
        'trendline',
        'vline',
      ].sort(),
    )
    expect(literalValues(dumped.DrawingSpec, 'provenance')).toEqual(['agent', 'user'])
  })

  it('ChartAnnotationsPayloadV1 fields match (per-symbol, NO timeframe; Plan 0097)', () => {
    expect(propertyNames(dumped.ChartAnnotationsPayloadV1)).toEqual(['drawings', 'symbol'])
    expect(requiredNames(dumped.ChartAnnotationsPayloadV1)).toEqual(['drawings', 'symbol'])
    // The distinguishing invariant: no timeframe on this channel.
    expect(propertyNames(dumped.ChartAnnotationsPayloadV1)).not.toContain('timeframe')
  })

  it('ChartShowPayloadV1 fields match (trendlines REMOVED, Plan 0064/ADR-0059)', () => {
    expect(propertyNames(dumped.ChartShowPayloadV1)).toEqual([
      'overlays',
      'range_end',
      'range_start',
      'symbol',
      'timeframe',
    ])
    expect(requiredNames(dumped.ChartShowPayloadV1)).toEqual([
      'range_end',
      'range_start',
      'symbol',
      'timeframe',
    ])
  })

  it('ChartUpdatePayloadV1 fields match (trendlines REMOVED; all optional except symbol+timeframe)', () => {
    expect(propertyNames(dumped.ChartUpdatePayloadV1)).toEqual([
      'focus_bar',
      'overlays',
      'range_end',
      'range_start',
      'symbol',
      'timeframe',
    ])
    expect(requiredNames(dumped.ChartUpdatePayloadV1)).toEqual(['symbol', 'timeframe'])
  })

  it('ChartTrendlinesPayloadV1 fields match (dedicated channel, Plan 0064/ADR-0059)', () => {
    expect(propertyNames(dumped.ChartTrendlinesPayloadV1)).toEqual([
      'symbol',
      'timeframe',
      'trendlines',
    ])
    expect(requiredNames(dumped.ChartTrendlinesPayloadV1)).toEqual([
      'symbol',
      'timeframe',
      'trendlines',
    ])
  })

  it('PivotPoint fields match (both anchors required — Plan 0091 / ADR-0090)', () => {
    expect(propertyNames(dumped.PivotPoint)).toEqual(['price', 'ts'])
    expect(requiredNames(dumped.PivotPoint)).toEqual(['price', 'ts'])
  })

  it('Divergence fields match (all required; oscillator + kind closed sets — ADR-0090)', () => {
    expect(propertyNames(dumped.Divergence)).toEqual([
      'bar_index',
      'kind',
      'oscillator',
      'oscillator_pivots',
      'price_pivots',
      'strength',
    ])
    // No pydantic defaults, nothing nullable → every field is schema-required.
    expect(requiredNames(dumped.Divergence)).toEqual([
      'bar_index',
      'kind',
      'oscillator',
      'oscillator_pivots',
      'price_pivots',
      'strength',
    ])
    expect(literalValues(dumped.Divergence, 'oscillator')).toEqual(
      ['macd_hist', 'mfi', 'obv', 'rsi'].sort(),
    )
    expect(literalValues(dumped.Divergence, 'kind')).toEqual(
      ['hidden_bearish', 'hidden_bullish', 'regular_bearish', 'regular_bullish'].sort(),
    )
  })

  it('ChartDivergencesPayloadV1 fields match (dedicated cross-pane channel, ADR-0090)', () => {
    expect(propertyNames(dumped.ChartDivergencesPayloadV1)).toEqual([
      'divergences',
      'symbol',
      'timeframe',
    ])
    expect(requiredNames(dumped.ChartDivergencesPayloadV1)).toEqual([
      'divergences',
      'symbol',
      'timeframe',
    ])
  })

  it('GapWindow fields match', () => {
    expect(propertyNames(dumped.GapWindow)).toEqual(['end', 'start'])
    expect(requiredNames(dumped.GapWindow)).toEqual(['end', 'start'])
  })

  it('OhlcvBackfillStartedPayloadV1 fields match', () => {
    expect(propertyNames(dumped.OhlcvBackfillStartedPayloadV1)).toEqual([
      'gaps',
      'symbol',
      'timeframe',
    ])
    expect(requiredNames(dumped.OhlcvBackfillStartedPayloadV1)).toEqual([
      'gaps',
      'symbol',
      'timeframe',
    ])
  })

  it('OhlcvBackfilledPayloadV1 fields match', () => {
    expect(propertyNames(dumped.OhlcvBackfilledPayloadV1)).toEqual([
      'bars_added',
      'range_end',
      'range_start',
      'symbol',
      'timeframe',
    ])
    expect(requiredNames(dumped.OhlcvBackfilledPayloadV1)).toEqual([
      'bars_added',
      'range_end',
      'range_start',
      'symbol',
      'timeframe',
    ])
  })

  it('OhlcvBackfillFailedPayloadV1 fields match (reason is a closed literal set)', () => {
    expect(propertyNames(dumped.OhlcvBackfillFailedPayloadV1)).toEqual([
      'message',
      'reason',
      'symbol',
      'timeframe',
    ])
    expect(requiredNames(dumped.OhlcvBackfillFailedPayloadV1)).toEqual([
      'message',
      'reason',
      'symbol',
      'timeframe',
    ])
    expect(literalValues(dumped.OhlcvBackfillFailedPayloadV1, 'reason')).toEqual(
      ['rate_limited', 'unknown_symbol', 'upstream_unavailable', 'history_exceeded'].sort(),
    )
  })

  it('AlertTriggeredPayloadV1 fields match (all required; kind is a closed literal set)', () => {
    expect(propertyNames(dumped.AlertTriggeredPayloadV1)).toEqual([
      'condition',
      'fingerprint',
      'fired_at',
      'kind',
      'repeat_count',
      'severity',
      'symbol',
      'timeframe',
      'values',
      'watch_id',
    ])
    expect(requiredNames(dumped.AlertTriggeredPayloadV1)).toEqual([
      'condition',
      'fired_at',
      'kind',
      'symbol',
      'timeframe',
      'values',
      'watch_id',
    ])
    expect(literalValues(dumped.AlertTriggeredPayloadV1, 'kind')).toEqual(
      [
        'indicator_threshold',
        'pattern',
        'level_cross',
        'structure_break',
        'position_stop_distance',
        'funding_extreme',
      ].sort(),
    )
  })
})
