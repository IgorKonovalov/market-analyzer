/**
 * Annotation → chart-marker mapping. Pure: the persisted agent annotations
 * (bull/bear only) become lightweight-charts series markers for the v5 markers
 * plugin. Glyph-only on the chart; the label shows in the hover tooltip, because
 * marker text has no backing and reads as loose text over the candles.
 */
import type { SeriesMarker, UTCTimestamp } from 'lightweight-charts'

import type { Annotation } from '../types/sidecar/annotation'

export type ChartMarker = Pick<Annotation, 'event_ts' | 'kind' | 'label'>

export interface MarkerColors {
  bullish: string
  bearish: string
}

const DEFAULT_MARKER_COLORS: MarkerColors = { bullish: '#10b981', bearish: '#f43f5e' }

// The library default (1) reads as too subtle next to the candles.
const MARKER_SIZE = 2

export function toUtcSeconds(iso: string): UTCTimestamp {
  return Math.floor(new Date(iso).getTime() / 1000) as UTCTimestamp
}

/** Bullish below the bar with an up-arrow, bearish above with a down-arrow. Sorted
 * ascending by time, which the markers plugin requires. */
export function annotationsToMarkers(
  markers: ReadonlyArray<ChartMarker>,
  colors: MarkerColors = DEFAULT_MARKER_COLORS,
): SeriesMarker<UTCTimestamp>[] {
  return markers
    .map((m) => {
      const bullish = m.kind === 'bullish_marker'
      return {
        time: toUtcSeconds(m.event_ts),
        position: bullish ? ('belowBar' as const) : ('aboveBar' as const),
        shape: bullish ? ('arrowUp' as const) : ('arrowDown' as const),
        color: bullish ? colors.bullish : colors.bearish,
        size: MARKER_SIZE,
      }
    })
    .sort((a, b) => a.time - b.time)
}
