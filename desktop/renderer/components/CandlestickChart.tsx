/**
 * CandlestickChart — the React adapter over `ChartController`. One effect creates
 * the chart and disposes it (`chart.remove()`) on unmount; the rest are feeds that
 * push props into the controller. The pointer machines (range-select gestures,
 * freeform drawings), lazy history paging and the hover tooltip are hooks that read
 * the controller's refs, so they are called after the creation effect.
 *
 * Defaults (research §5): candles, volume, the agent's horizontal levels and swing
 * structure, plus an optional SMA 50/200 pair and one oscillator pane, both
 * toggled from the toolbar. Agent `ema`/`sma` overlays add lines; `rsi`, `macd`,
 * `mfi` and `obv` add panes; `bbands`, `ichimoku` and `fibonacci` draw on the
 * price pane only when sent. Any other overlay kind is ignored with a warning.
 *
 * `window.__test_chart_render__` mirrors what is actually drawn for the e2e specs.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { useChartGestures } from '../hooks/useChartGestures'
import { useChartTooltip } from '../hooks/useChartTooltip'
import { useDrawingTools } from '../hooks/useDrawingTools'
import { useLazyHistoryTrigger } from '../hooks/useLazyHistoryTrigger'
import { formatRangeLabel } from '../lib/chartAxis'
import {
  ChartController,
  OSCILLATOR_KINDS,
  type MaLine,
  type OscillatorKind,
  type StructurePoint,
} from '../lib/chart/controller'
import { divergenceOscillatorToPaneKind } from '../lib/divergences'
import type { ChartMarker } from '../lib/markers'
import { marketStructure } from '../lib/marketStructure'
import type { PositionOverlaySpec } from '../lib/positionOverlay'
import { getStoredTheme, resolveEffective, subscribeEffective } from '../lib/theme'
import { dedupeTrendlines } from '../lib/trendlines'
import type { Bar } from '../types/sidecar/bar'
import type {
  Divergence,
  DrawingKind,
  DrawingSpec,
  OverlaySpec,
  TrendlineSpec,
} from '../types/events'
import { ChartToolbar, useChartLayers } from './ChartToolbar'
import { ChartTooltip } from './ChartTooltip'
import { DrawingRail } from './DrawingRail'
import { MarketStructureBadge } from './MarketStructureBadge'
import styles from './CandlestickChart.module.css'

declare global {
  interface Window {
    __test_chart_render__?: {
      seriesCount: number
      seriesKinds: ReadonlyArray<{ kind: string; period?: number | null }>
      barCount: number
    }
  }
}

const NOOP = (): void => {}
// Stable empties so a default prop doesn't re-run the feeds on every render.
const NONE: readonly never[] = []
const MA_PAIR: MaLine[] = [
  { kind: 'sma', period: 50, tone: 'fast' },
  { kind: 'sma', period: 200, tone: 'slow' },
]
const DRAWN_KINDS = new Set([
  'ema',
  'sma',
  'price_line',
  'bbands',
  'ichimoku',
  'fibonacci',
  ...OSCILLATOR_KINDS,
])

interface Props {
  bars: Bar[]
  annotations?: ReadonlyArray<ChartMarker>
  overlays?: ReadonlyArray<OverlaySpec>
  /** Pattern trendlines from `chart.trendlines` (dashed = forming, solid = confirmed). */
  trendlines?: ReadonlyArray<TrendlineSpec>
  /** Price↔oscillator divergences from `chart.divergences`. */
  divergences?: ReadonlyArray<Divergence>
  /** The agent's drawings from `chart.annotations` (hide-only, never persisted). */
  agentDrawings?: ReadonlyArray<DrawingSpec>
  /** The owner's open positions on this symbol. */
  positions?: ReadonlyArray<PositionOverlaySpec>
  ariaLabel?: string
  symbol?: string
  timeframe?: string
  /** Fired when the user scrolls near the buffer's left edge. */
  onReachLeftEdge?: () => void
  /** False while an older fetch is in flight or history is exhausted. */
  historyTriggerEnabled?: boolean
}

export function CandlestickChart({
  bars,
  annotations = NONE,
  overlays = NONE,
  trendlines = NONE,
  divergences = NONE,
  agentDrawings = NONE,
  positions = NONE,
  ariaLabel,
  symbol,
  timeframe,
  onReachLeftEdge,
  historyTriggerEnabled = false,
}: Props): JSX.Element {
  const containerRef = useRef<HTMLDivElement>(null)
  const controllerRef = useRef<ChartController | null>(null)
  if (controllerRef.current === null) controllerRef.current = new ChartController()
  const controller = controllerRef.current
  const [layers, toggleLayer] = useChartLayers()
  const [theme, setTheme] = useState(() => resolveEffective(getStoredTheme()))
  useEffect(() => subscribeEffective(setTheme), [])

  const syncTestHook = useCallback((): void => {
    const kinds = controller.renderedKinds()
    window.__test_chart_render__ = {
      seriesCount: kinds.length,
      seriesKinds: kinds,
      barCount: controller.bars,
    }
  }, [controller])

  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    controller.mount(container)
    syncTestHook()
    return () => {
      controller.dispose()
      syncTestHook()
    }
  }, [controller, syncTestHook])

  useEffect(() => {
    controller.setBars(bars)
    syncTestHook()
  }, [controller, bars, syncTestHook])

  // Recolour in place before the colour-bearing feeds below re-run on the flip.
  useEffect(() => controller.applyColors(), [controller, theme])

  useEffect(() => {
    for (const o of overlays) {
      if (DRAWN_KINDS.has(o.kind)) continue
      console.warn(`[CandlestickChart] overlay kind "${o.kind}" is not drawn — ignored`)
    }
  }, [overlays])

  const maLines = useMemo(() => {
    const lines = new Map<string, MaLine>()
    if (layers.ma) for (const l of MA_PAIR) lines.set(`${l.kind}:${l.period}`, l)
    for (const o of overlays) {
      if (o.kind !== 'ema' && o.kind !== 'sma') continue
      const line: MaLine = {
        kind: o.kind,
        period: o.period ?? 20,
        tone: o.kind === 'ema' ? 'fast' : 'slow',
      }
      const key = `${line.kind}:${line.period}`
      if (!lines.has(key)) lines.set(key, line)
    }
    return [...lines.values()]
  }, [layers.ma, overlays])
  useEffect(() => {
    controller.setLines(bars, maLines)
    syncTestHook()
  }, [controller, bars, maLines, syncTestHook])

  useEffect(() => controller.setLevels(overlays), [controller, overlays, theme])
  useEffect(() => {
    controller.setStudies(bars, overlays)
    syncTestHook()
  }, [controller, bars, overlays, syncTestHook])

  // RSI by default; the agent's oscillator overlays and any a divergence needs join
  // it. The toolbar toggle hides the whole stack.
  const oscillatorKinds = useMemo(() => {
    if (!layers.oscillator) return NONE
    const kinds = new Set<OscillatorKind>(['rsi'])
    for (const o of overlays) if (OSCILLATOR_KINDS.has(o.kind)) kinds.add(o.kind as OscillatorKind)
    for (const d of divergences) kinds.add(divergenceOscillatorToPaneKind(d.oscillator))
    return [...kinds]
  }, [layers.oscillator, overlays, divergences])
  useEffect(() => {
    controller.setOscillators(bars, oscillatorKinds)
    syncTestHook()
  }, [controller, bars, oscillatorKinds, syncTestHook])
  useEffect(
    () => controller.setDivergences(divergences),
    [controller, divergences, oscillatorKinds, theme],
  )

  const shownTrendlines = useMemo(() => dedupeTrendlines(trendlines), [trendlines])
  useEffect(() => controller.setTrendlines(shownTrendlines), [controller, shownTrendlines, theme])

  const structure = useMemo(() => marketStructure(bars), [bars])
  const [structurePoints, setStructurePoints] = useState<ReadonlyArray<StructurePoint>>(NONE)
  useEffect(() => {
    setStructurePoints(controller.setStructure(layers.structure ? structure : null, bars))
  }, [controller, structure, bars, layers.structure, theme])

  useEffect(() => controller.setPositions(positions), [controller, positions, theme])
  useEffect(() => controller.setTimeframeAxis(timeframe), [controller, timeframe])

  // The two pointer machines are mutually exclusive: the gesture machine parks
  // while a drawing tool is armed, the drawing machine while range-select is on.
  const [activeTool, setActiveTool] = useState<DrawingKind | null>(null)
  const { selectRangeMode, toggleSelectRange, selection, rangeLabel, clickedBarTs } =
    useChartGestures(containerRef, controller.chartRef, controller.seriesRef, {
      symbol,
      timeframe,
      bars,
      suspended: activeTool !== null,
    })
  useEffect(
    () => controller.setMarkers(annotations, clickedBarTs),
    [controller, annotations, clickedBarTs, theme],
  )

  // The overlay draws owner position N itself, so the agent's `position-N` box
  // (published by `position_risk`) would draw it twice. What-if boxes still render.
  const shownAgentDrawings = useMemo(() => {
    const drawn = new Set(positions.map((p) => `position-${p.id}`))
    return drawn.size === 0 ? agentDrawings : agentDrawings.filter((d) => !drawn.has(d.id))
  }, [agentDrawings, positions])
  const {
    setActiveTool: setDrawingTool,
    selectedId: selectedDrawingId,
    selectedProvenance: selectedDrawingProvenance,
    deleteSelected: deleteSelectedDrawing,
  } = useDrawingTools(
    containerRef,
    controller.chartRef,
    controller.seriesRef,
    controller.drawingPrimitiveRef,
    {
      symbol,
      bars,
      selectRangeMode,
      activeTool,
      onActiveToolChange: setActiveTool,
      agentDrawings: shownAgentDrawings,
    },
  )
  const handleSelectTool = useCallback(
    (tool: DrawingKind | null): void => {
      if (tool !== null && selectRangeMode) toggleSelectRange()
      setDrawingTool(tool)
    },
    [selectRangeMode, toggleSelectRange, setDrawingTool],
  )
  const handleToggleSelectRange = useCallback((): void => {
    if (!selectRangeMode) setDrawingTool(null)
    toggleSelectRange()
  }, [selectRangeMode, toggleSelectRange, setDrawingTool])

  useLazyHistoryTrigger(controller.chartRef, {
    enabled: historyTriggerEnabled && onReachLeftEdge !== undefined,
    onReachLeftEdge: onReachLeftEdge ?? NOOP,
  })

  const tooltip = useChartTooltip(controller, annotations, structurePoints)

  return (
    <div className={styles.wrapper}>
      <ChartToolbar
        layers={layers}
        onToggleLayer={toggleLayer}
        selectRangeMode={selectRangeMode}
        toggleSelectRange={handleToggleSelectRange}
      />
      <div className={styles.chartArea}>
        <div className={styles.leftRail} data-testid="chart-left-rail">
          <DrawingRail
            activeTool={activeTool}
            onSelectTool={handleSelectTool}
            onDelete={deleteSelectedDrawing}
            hasSelection={selectedDrawingId !== null}
            selectedProvenance={selectedDrawingProvenance}
            disabled={symbol === undefined}
          />
        </div>
        <div
          ref={containerRef}
          className={`${styles.chartContainer} ${selectRangeMode ? styles.selectRangeActive : ''}`.trim()}
          data-testid="candlestick-chart"
          role="img"
          aria-label={ariaLabel ?? `Candlestick chart, ${bars.length} bars`}
        />
        {layers.structure && <MarketStructureBadge structure={structure} />}
        {selection && (
          <div
            className={styles.selectionOverlay}
            data-testid="range-selection-overlay"
            aria-hidden="true"
            style={{
              left: Math.min(selection.startX, selection.endX),
              width: Math.abs(selection.endX - selection.startX),
            }}
          />
        )}
        {selection && rangeLabel && (
          <div
            className={styles.selectionLabel}
            data-testid="range-selection-label"
            style={{ left: Math.min(selection.startX, selection.endX) }}
          >
            {formatRangeLabel(rangeLabel.start, rangeLabel.end)}
          </div>
        )}
        {tooltip && (
          <ChartTooltip
            content={tooltip.content}
            x={tooltip.x}
            y={tooltip.y}
            containerWidth={containerRef.current?.clientWidth ?? 0}
            containerHeight={containerRef.current?.clientHeight ?? 0}
          />
        )}
      </div>
    </div>
  )
}
