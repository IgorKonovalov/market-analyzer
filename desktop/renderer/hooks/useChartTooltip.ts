/**
 * Hover tooltip: on crosshair move, collects what is under the pointer — a
 * trendline, a divergence, an agent drawing's advisory, structure markers and
 * annotation labels on the hovered bar, and the MA values there. Owns the tooltip
 * state and returns it; unsubscribes on unmount. Call after the chart mounts.
 */
import { useEffect, useState } from 'react'
import type { LineData, MouseEventParams } from 'lightweight-charts'

import type { ChartController, StructurePoint } from '../lib/chart/controller'
import { toUtcSeconds, type ChartMarker } from '../lib/markers'
import {
  divergenceTooltipText,
  drawingAdvisoryTooltip,
  structureTooltipText,
  trendlineTooltipText,
  type OverlayReading,
  type TooltipContent,
} from '../lib/tooltip'

export interface TooltipState {
  content: TooltipContent
  x: number
  y: number
}

export function useChartTooltip(
  controller: ChartController,
  markers: ReadonlyArray<ChartMarker>,
  structure: ReadonlyArray<StructurePoint>,
): TooltipState | null {
  const [tooltip, setTooltip] = useState<TooltipState | null>(null)
  useEffect(() => {
    const chart = controller.chartRef.current
    if (!chart) return
    const handler = (param: MouseEventParams): void => {
      // A trendline can extend past the last bar, so gate on the point only and
      // read the time-keyed content when a time is present.
      if (param.point === undefined) {
        setTooltip(null)
        return
      }
      const { x, y } = param.point
      const lines: string[] = []
      const trendline = controller.trendlinePrimitiveRef.current?.hitTestTrendline(x, y) ?? null
      if (trendline) lines.push(trendlineTooltipText(trendline))
      const divergence =
        controller.divergencePricePrimitiveRef.current?.hitTestDivergence(x, y) ?? null
      if (divergence) lines.push(divergenceTooltipText(divergence))
      const drawing = controller.drawingPrimitiveRef.current?.hoveredDrawingSpec(x, y) ?? null
      const advisory = drawing ? drawingAdvisoryTooltip(drawing) : null
      if (advisory !== null) lines.push(advisory)

      const readings: OverlayReading[] = []
      const time = param.time
      if (time !== undefined) {
        for (const p of structure) if (p.time === time) lines.push(structureTooltipText(p.label))
        for (const m of markers) {
          if (toUtcSeconds(m.event_ts) !== time) continue
          lines.push(m.label ?? (m.kind === 'bullish_marker' ? 'Bullish' : 'Bearish'))
        }
        for (const { line, series } of controller.lineSeries.values()) {
          const value = (param.seriesData.get(series) as LineData | undefined)?.value
          if (typeof value === 'number') {
            readings.push({ label: `${line.kind.toUpperCase()}(${line.period})`, value })
          }
        }
      }
      setTooltip(
        lines.length === 0 && readings.length === 0 ? null : { content: { lines, readings }, x, y },
      )
    }
    chart.subscribeCrosshairMove(handler)
    return () => chart.unsubscribeCrosshairMove(handler)
  }, [controller, markers, structure])
  return tooltip
}
