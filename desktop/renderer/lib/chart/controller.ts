/**
 * ChartController — the imperative lightweight-charts core behind
 * `CandlestickChart`. Plain TypeScript, no React: the component creates one per
 * chart, mounts it in a single effect, feeds it through the setters below, and
 * disposes it (`chart.remove()`) on unmount.
 *
 * What it draws: candles with a volume band on the price pane, moving-average
 * lines, the agent's horizontal levels (`price_line` overlays), oscillator
 * sub-panes (RSI, MACD histogram, MFI, OBV — the oscillators a `chart.divergences`
 * segment can pivot against), the pattern trendlines, divergence segments, the
 * freeform drawings, annotation and swing-structure markers, the owner's
 * position overlay, and the studies the agent asks for by overlay (Bollinger
 * bands, Ichimoku, Fibonacci grids).
 *
 * lightweight-charts 5.2 has no `IPaneApi.setVisible`, so hiding the oscillator
 * stack removes its panes and showing it re-creates them.
 */
import {
  CandlestickSeries,
  ColorType,
  HistogramSeries,
  LineSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
} from 'lightweight-charts'
import type {
  IChartApi,
  IPriceLine,
  ISeriesApi,
  ISeriesMarkersPluginApi,
  LineData,
  Logical,
  SeriesMarker,
  Time,
  UTCTimestamp,
} from 'lightweight-charts'

import { toLightweightBar } from '../../api/client'
import type { Bar } from '../../types/sidecar/bar'
import type { Divergence, OverlaySpec, TrendlineSpec } from '../../types/events'
import { monthlyTickMarkFormatter } from '../chartAxis'
import {
  DivergencePrimitive,
  divergenceOscillatorToPaneKind,
  readDivergenceColors,
} from '../divergences'
import { DrawingPrimitive } from '../drawings'
import { FIB_ANCHOR_COLOR, fibAnchorLines, fibLevelColor, fibonacciGrid } from '../fibonacci'
import { IchimokuPrimitive, computeIchimokuGeometry, readIchimokuColors } from '../ichimoku'
import { computeBbands, computeEma, computeSma } from '../indicators'
import { annotationsToMarkers, toUtcSeconds, type ChartMarker } from '../markers'
import type { MarketStructureResult } from '../marketStructure'
import { computeMacdHist, computeRsi } from '../oscillators'
import {
  PositionZonesPrimitive,
  createPositionLines,
  type PositionOverlaySpec,
} from '../positionOverlay'
import { TrendlinePrimitive, readTrendlineColors } from '../trendlines'
import { computeMfi, computeObv, computeVolumeBars } from '../volume'
import { readChartColors, type ChartColors } from './colors'
import type { MutRef } from './ref'

export type OscillatorKind = 'rsi' | 'macd' | 'mfi' | 'obv'
export const OSCILLATOR_KINDS: ReadonlySet<string> = new Set(['rsi', 'macd', 'mfi', 'obv'])

export interface MaLine {
  kind: 'ema' | 'sma'
  period: number
  /** The first line of a pair takes the fast colour, the second the slow one. */
  tone: 'fast' | 'slow'
}

export interface StructurePoint {
  time: UTCTimestamp
  label: string
}

const VOLUME_SCALE_ID = 'volume'
// Candles in the upper band of the price pane, volume hugging its bottom.
const PRICE_SCALE_MARGINS = { top: 0.05, bottom: 0.2 }
const VOLUME_SCALE_MARGINS = { top: 0.82, bottom: 0 }
const OSCILLATOR_PANE_HEIGHT = 110
const OSCILLATOR_TITLES: Record<OscillatorKind, string> = {
  rsi: 'RSI 14',
  macd: 'MACD hist',
  mfi: 'MFI 14',
  obv: 'OBV',
}
/** A change-of-character stands apart from the trend colours. */
const CHOCH_COLOR = '#f59e0b'
/** Bollinger bands: one static violet for all three lines, on both themes. */
const BBANDS_COLOR = '#8b5cf6'
/** The Python `bollinger` defaults, applied when the overlay omits them. */
const BBANDS_DEFAULT_PERIOD = 20
const BBANDS_DEFAULT_K = 2

function oscillatorData(kind: OscillatorKind, bars: Bar[]): LineData[] {
  if (kind === 'rsi') return computeRsi(bars)
  if (kind === 'macd') return computeMacdHist(bars)
  if (kind === 'mfi') return computeMfi(bars)
  return computeObv(bars)
}

interface BbandsLines {
  period: number
  upper: ISeriesApi<'Line'>
  middle: ISeriesApi<'Line'>
  lower: ISeriesApi<'Line'>
}

interface OscillatorPane {
  kind: OscillatorKind
  series: ISeriesApi<'Line'>
  divergence: DivergencePrimitive
}

export class ChartController {
  readonly chartRef: MutRef<IChartApi> = { current: null }
  readonly seriesRef: MutRef<ISeriesApi<'Candlestick'>> = { current: null }
  readonly trendlinePrimitiveRef: MutRef<TrendlinePrimitive> = { current: null }
  readonly divergencePricePrimitiveRef: MutRef<DivergencePrimitive> = { current: null }
  readonly drawingPrimitiveRef: MutRef<DrawingPrimitive> = { current: null }
  /** MA line series by `kind:period`, read by the hover tooltip. */
  readonly lineSeries = new Map<string, { line: MaLine; series: ISeriesApi<'Line'> }>()

  private container: HTMLDivElement | null = null
  private colors: ChartColors | null = null
  private volume: ISeriesApi<'Histogram'> | null = null
  private oscillators: OscillatorPane[] = []
  private levelLines: IPriceLine[] = []
  private bbands = new Map<string, BbandsLines>()
  private fibLines: IPriceLine[] = []
  private ichimoku: IchimokuPrimitive | null = null
  private positionLines: IPriceLine[] = []
  private zones: PositionZonesPrimitive | null = null
  private annotationMarkers: ISeriesMarkersPluginApi<Time> | null = null
  private structureMarkers: ISeriesMarkersPluginApi<Time> | null = null
  private prevBars: Bar[] | null = null
  private prevFirstMs: number | null = null
  private barCount = 0

  mount(container: HTMLDivElement): void {
    this.container = container
    const colors = readChartColors(container)
    this.colors = colors
    const chart = createChart(container, {
      layout: {
        background: { type: ColorType.Solid, color: 'transparent' },
        textColor: colors.text,
      },
      grid: { vertLines: { color: colors.border }, horzLines: { color: colors.border } },
      timeScale: { timeVisible: false, secondsVisible: false },
      autoSize: true,
    })
    const series = chart.addSeries(CandlestickSeries, {})
    this.volume = chart.addSeries(HistogramSeries, {
      priceScaleId: VOLUME_SCALE_ID,
      priceFormat: { type: 'volume' },
      priceLineVisible: false,
      lastValueVisible: false,
    })
    chart.priceScale('right').applyOptions({ scaleMargins: PRICE_SCALE_MARGINS })
    chart.priceScale(VOLUME_SCALE_ID).applyOptions({ scaleMargins: VOLUME_SCALE_MARGINS })

    // Attached once so they ride the series and die with `chart.remove()`. The
    // zones go first so they paint beneath everything else on the price pane.
    this.zones = new PositionZonesPrimitive()
    series.attachPrimitive(this.zones)
    this.ichimoku = new IchimokuPrimitive(readIchimokuColors(container))
    series.attachPrimitive(this.ichimoku)
    const trendlines = new TrendlinePrimitive(readTrendlineColors(container))
    series.attachPrimitive(trendlines)
    const divergence = new DivergencePrimitive('price', readDivergenceColors(container))
    series.attachPrimitive(divergence)
    const drawing = new DrawingPrimitive()
    series.attachPrimitive(drawing)
    this.annotationMarkers = createSeriesMarkers(series)
    this.structureMarkers = createSeriesMarkers(series)

    this.chartRef.current = chart
    this.seriesRef.current = series
    this.trendlinePrimitiveRef.current = trendlines
    this.divergencePricePrimitiveRef.current = divergence
    this.drawingPrimitiveRef.current = drawing
    this.applyColors()
  }

  /** Re-read the theme tokens and recolour the chart in place (no remount). The
   * caller re-runs the colour-bearing feeds (levels, markers, primitives) after. */
  applyColors(): void {
    const chart = this.chartRef.current
    const series = this.seriesRef.current
    if (chart === null || series === null || this.container === null) return
    const c = readChartColors(this.container)
    this.colors = c
    chart.applyOptions({
      layout: { textColor: c.text },
      grid: { vertLines: { color: c.border }, horzLines: { color: c.border } },
    })
    series.applyOptions({
      upColor: c.up,
      downColor: c.down,
      wickUpColor: c.up,
      wickDownColor: c.down,
      borderUpColor: c.up,
      borderDownColor: c.down,
    })
    for (const { line, series: s } of this.lineSeries.values()) {
      s.applyOptions({ color: line.tone === 'fast' ? c.maFast : c.maSlow })
    }
    for (const pane of this.oscillators)
      pane.series.applyOptions({ color: this.oscColor(pane.kind) })
    this.trendlinePrimitiveRef.current?.setColors(readTrendlineColors(this.container))
    this.ichimoku?.setColors(readIchimokuColors(this.container))
    const divColors = readDivergenceColors(this.container)
    this.divergencePricePrimitiveRef.current?.setColors(divColors)
    for (const pane of this.oscillators) pane.divergence.setColors(divColors)
  }

  /** Push bars. A left-edge prepend (lazy paging) shifts the visible logical range
   * by the prepended count so the viewport stays put; any other genuine data
   * change fits the content. */
  setBars(bars: Bar[]): void {
    const chart = this.chartRef.current
    const series = this.seriesRef.current
    if (chart === null || series === null) return
    const firstMs = bars.length > 0 ? new Date(bars[0].event_ts).getTime() : null
    const prevFirst = this.prevFirstMs
    const grewOnLeft = prevFirst !== null && firstMs !== null && firstMs < prevFirst
    const before = grewOnLeft ? chart.timeScale().getVisibleLogicalRange() : null

    series.setData(bars.map(toLightweightBar))
    this.volume?.setData(computeVolumeBars(bars))
    this.barCount = bars.length

    if (grewOnLeft && before !== null && prevFirst !== null) {
      let prepended = 0
      while (prepended < bars.length && new Date(bars[prepended].event_ts).getTime() < prevFirst) {
        prepended += 1
      }
      chart.timeScale().setVisibleLogicalRange({
        from: (before.from + prepended) as Logical,
        to: (before.to + prepended) as Logical,
      })
    } else if (this.prevBars !== bars) {
      chart.timeScale().fitContent()
    }
    this.prevBars = bars
    this.prevFirstMs = firstMs
  }

  /** Reconcile the moving-average lines by `kind:period`. */
  setLines(bars: Bar[], lines: ReadonlyArray<MaLine>): void {
    const chart = this.chartRef.current
    const c = this.colors
    if (chart === null || c === null) return
    const wanted = new Map(lines.map((l) => [`${l.kind}:${l.period}`, l]))
    for (const [key, entry] of this.lineSeries) {
      if (!wanted.has(key)) {
        chart.removeSeries(entry.series)
        this.lineSeries.delete(key)
      }
    }
    for (const [key, line] of wanted) {
      let entry = this.lineSeries.get(key)
      if (entry === undefined) {
        const series = chart.addSeries(LineSeries, {
          color: line.tone === 'fast' ? c.maFast : c.maSlow,
          lineWidth: 2,
          priceLineVisible: false,
          lastValueVisible: false,
        })
        entry = { line, series }
        this.lineSeries.set(key, entry)
      }
      const compute = line.kind === 'ema' ? computeEma : computeSma
      entry.series.setData(compute(bars, line.period))
    }
  }

  /** The agent's horizontal levels: support reads bullish, resistance bearish. */
  setLevels(overlays: ReadonlyArray<OverlaySpec>): void {
    const series = this.seriesRef.current
    const c = this.colors
    if (series === null || c === null) return
    for (const line of this.levelLines) series.removePriceLine(line)
    this.levelLines = overlays
      .filter((o) => o.kind === 'price_line' && o.price != null)
      .map((o) =>
        series.createPriceLine({
          price: o.price as number,
          color: o.role === 'support' ? c.bullish : o.role === 'resistance' ? c.bearish : c.accent,
          axisLabelVisible: true,
          title: o.label ?? '',
        }),
      )
  }

  /** The studies the agent asks for by overlay, drawn on the price pane:
   * Bollinger bands keyed by `period:k`, Ichimoku clouds, and Fibonacci grids as
   * price lines (the levels plus dashed anchor boundaries). */
  setStudies(bars: Bar[], overlays: ReadonlyArray<OverlaySpec>): void {
    const chart = this.chartRef.current
    const series = this.seriesRef.current
    if (chart === null || series === null) return

    const wanted = new Map<string, { period: number; k: number }>()
    for (const o of overlays) {
      if (o.kind !== 'bbands') continue
      const period = o.period ?? BBANDS_DEFAULT_PERIOD
      const k = o.multiplier ?? BBANDS_DEFAULT_K
      wanted.set(`${period}:${k}`, { period, k })
    }
    for (const [key, lines] of this.bbands) {
      if (wanted.has(key)) continue
      chart.removeSeries(lines.upper)
      chart.removeSeries(lines.middle)
      chart.removeSeries(lines.lower)
      this.bbands.delete(key)
    }
    for (const [key, { period, k }] of wanted) {
      let lines = this.bbands.get(key)
      if (lines === undefined) {
        const band = {
          color: BBANDS_COLOR,
          lineWidth: 1 as const,
          priceLineVisible: false,
          lastValueVisible: false,
        }
        lines = {
          period,
          upper: chart.addSeries(LineSeries, band),
          middle: chart.addSeries(LineSeries, { ...band, lineStyle: LineStyle.Dashed }),
          lower: chart.addSeries(LineSeries, band),
        }
        this.bbands.set(key, lines)
      }
      const data = computeBbands(bars, period, k)
      lines.upper.setData(data.upper)
      lines.middle.setData(data.middle)
      lines.lower.setData(data.lower)
    }

    this.ichimoku?.setGeometries(
      overlays.filter((o) => o.kind === 'ichimoku').map((o) => computeIchimokuGeometry(bars, o)),
    )

    for (const line of this.fibLines) series.removePriceLine(line)
    this.fibLines = []
    for (const o of overlays) {
      if (o.kind !== 'fibonacci') continue
      const grid = fibonacciGrid(bars, o)
      if (grid === null) continue
      for (const level of grid.levels) {
        this.fibLines.push(
          series.createPriceLine({
            price: level.price,
            color: fibLevelColor(level.ratio),
            lineWidth: 1,
            axisLabelVisible: true,
            title: `Fib ${level.ratio}`,
          }),
        )
      }
      for (const anchor of fibAnchorLines(grid)) {
        this.fibLines.push(
          series.createPriceLine({
            price: anchor.price,
            color: FIB_ANCHOR_COLOR,
            lineWidth: 1,
            lineStyle: LineStyle.Dashed,
            axisLabelVisible: true,
            title: anchor.title,
          }),
        )
      }
    }
  }

  /** One sub-pane per oscillator kind, in the given order. The stack is rebuilt
   * when the set changes (pane indices shift on removal); otherwise data only. */
  setOscillators(bars: Bar[], kinds: ReadonlyArray<OscillatorKind>): void {
    const chart = this.chartRef.current
    if (chart === null || this.container === null) return
    const same =
      kinds.length === this.oscillators.length &&
      kinds.every((k, i) => this.oscillators[i].kind === k)
    if (!same) {
      // Remove bottom-up so the remaining indices stay valid; an emptied pane is
      // dropped by the library.
      for (const pane of [...this.oscillators].reverse()) chart.removeSeries(pane.series)
      const divColors = readDivergenceColors(this.container)
      this.oscillators = kinds.map((kind, i) => {
        const series = chart.addSeries(
          LineSeries,
          {
            color: this.oscColor(kind),
            lineWidth: 2,
            priceLineVisible: false,
            title: OSCILLATOR_TITLES[kind],
          },
          i + 1,
        )
        chart.panes()[i + 1]?.setHeight(OSCILLATOR_PANE_HEIGHT)
        const divergence = new DivergencePrimitive('oscillator', divColors)
        series.attachPrimitive(divergence)
        return { kind, series, divergence }
      })
    }
    for (const pane of this.oscillators) pane.series.setData(oscillatorData(pane.kind, bars))
  }

  /** Price-pivot segments on the price pane; each oscillator's segments on its pane. */
  setDivergences(divergences: ReadonlyArray<Divergence>): void {
    this.divergencePricePrimitiveRef.current?.setDivergences(divergences)
    for (const pane of this.oscillators) {
      pane.divergence.setDivergences(
        divergences.filter((d) => divergenceOscillatorToPaneKind(d.oscillator) === pane.kind),
      )
    }
  }

  setTrendlines(specs: ReadonlyArray<TrendlineSpec>): void {
    this.trendlinePrimitiveRef.current?.setTrendlines(specs)
  }

  /** Annotation markers plus the clicked-bar affordance. */
  setMarkers(markers: ReadonlyArray<ChartMarker>, clickedBarTs: string | null): void {
    const c = this.colors
    if (this.annotationMarkers === null || c === null) return
    const out: SeriesMarker<UTCTimestamp>[] = annotationsToMarkers(markers, {
      bullish: c.bullish,
      bearish: c.bearish,
    })
    if (clickedBarTs !== null) {
      out.push({
        time: toUtcSeconds(clickedBarTs),
        position: 'aboveBar',
        shape: 'circle',
        color: c.accent,
        text: clickedBarTs.slice(0, 10),
      })
      out.sort((a, b) => a.time - b.time)
    }
    this.annotationMarkers.setMarkers(out)
  }

  /** HH/HL/LH/LL at confirmed swing pivots plus BOS/CHoCH glyphs, on their own
   * markers plugin. `null` clears. Returns the drawn points for the tooltip. */
  setStructure(structure: MarketStructureResult | null, bars: Bar[]): StructurePoint[] {
    const c = this.colors
    if (this.structureMarkers === null || c === null) return []
    const out: SeriesMarker<UTCTimestamp>[] = []
    for (const { pivot, label } of structure?.labeledPivots ?? []) {
      const high = pivot.kind === 'high'
      out.push({
        time: toUtcSeconds(pivot.ts),
        position: high ? 'aboveBar' : 'belowBar',
        shape: high ? 'arrowDown' : 'arrowUp',
        color: label === 'HH' || label === 'HL' ? c.bullish : c.bearish,
        text: label,
      })
    }
    for (const event of structure?.events ?? []) {
      const bar = bars[event.barIndex]
      if (bar === undefined) continue
      const bullish = event.direction === 'bullish'
      out.push({
        time: toUtcSeconds(bar.event_ts),
        position: bullish ? 'aboveBar' : 'belowBar',
        shape: 'circle',
        color: event.kind === 'CHoCH' ? CHOCH_COLOR : bullish ? c.bullish : c.bearish,
        text: event.kind,
      })
    }
    out.sort((a, b) => a.time - b.time)
    this.structureMarkers.setMarkers(out)
    return out.map((m) => ({ time: m.time, label: m.text ?? '' }))
  }

  setPositions(specs: ReadonlyArray<PositionOverlaySpec>): void {
    const series = this.seriesRef.current
    const c = this.colors
    if (series === null || c === null) return
    for (const line of this.positionLines) series.removePriceLine(line)
    this.positionLines = createPositionLines(series, specs, c.accent)
    this.zones?.setPositions(specs)
  }

  /** `1mo` gets month/year tick marks; every other timeframe the library default. */
  setTimeframeAxis(timeframe: string | undefined): void {
    this.chartRef.current?.applyOptions({
      timeScale: { tickMarkFormatter: timeframe === '1mo' ? monthlyTickMarkFormatter : undefined },
    })
  }

  /** What is actually drawn, for the e2e test hook. */
  renderedKinds(): Array<{ kind: string; period?: number | null }> {
    if (this.seriesRef.current === null) return []
    return [
      { kind: 'candlestick' },
      { kind: 'volume' },
      ...[...this.lineSeries.values()].map(({ line }) => ({
        kind: line.kind,
        period: line.period,
      })),
      ...[...this.bbands.values()].map(({ period }) => ({ kind: 'bbands', period })),
      ...this.oscillators.map((p) => ({ kind: p.kind })),
    ]
  }

  get bars(): number {
    return this.seriesRef.current !== null ? this.barCount : 0
  }

  dispose(): void {
    this.chartRef.current?.remove()
    this.chartRef.current = null
    this.seriesRef.current = null
    this.trendlinePrimitiveRef.current = null
    this.divergencePricePrimitiveRef.current = null
    this.drawingPrimitiveRef.current = null
    this.lineSeries.clear()
    this.container = null
    this.colors = null
    this.volume = null
    this.oscillators = []
    this.levelLines = []
    this.bbands.clear()
    this.fibLines = []
    this.ichimoku = null
    this.positionLines = []
    this.zones = null
    this.annotationMarkers = null
    this.structureMarkers = null
    this.prevBars = null
    this.prevFirstMs = null
    this.barCount = 0
  }

  private oscColor(kind: OscillatorKind): string {
    const c = this.colors
    if (c === null) return '#888888'
    return kind === 'obv' ? c.obv : kind === 'macd' ? c.maSlow : c.maFast
  }
}
