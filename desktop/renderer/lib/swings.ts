/**
 * Client-side swing pivots, the input to the market-structure markers. A mirror of
 * `analysis/levels.py::swing_pivots`. Trailing by construction: a pivot at bar `j`
 * needs a full wing of right-context, so no bar beyond the series end is read.
 */
import type { Bar } from '../types/sidecar/bar'

export interface SwingPivot {
  barIndex: number
  ts: string
  price: number
  kind: 'high' | 'low'
}

/** Confirmed swing wings — the 3/3 window the snapshot's SR_PIVOT_WINDOW uses. */
export const DEFAULT_WING = 3

/** Confirmed swing pivots, ordered by `barIndex` (a same-bar high before its low),
 * mirroring the Python `swing_pivots`: a `high` pivot strictly exceeds every high
 * in the `left`/`right` neighbourhood, a `low` pivot mirrors on lows. */
export function swingPivots(bars: Bar[], left = DEFAULT_WING, right = DEFAULT_WING): SwingPivot[] {
  const pivots: SwingPivot[] = []
  const n = bars.length
  for (let j = left; j < n - right; j++) {
    let isHigh = true
    let isLow = true
    for (let k = j - left; k <= j + right; k++) {
      if (k === j) continue
      if (bars[k].high >= bars[j].high) isHigh = false
      if (bars[k].low <= bars[j].low) isLow = false
    }
    if (isHigh) {
      pivots.push({ barIndex: j, ts: bars[j].event_ts, price: bars[j].high, kind: 'high' })
    }
    if (isLow) {
      pivots.push({ barIndex: j, ts: bars[j].event_ts, price: bars[j].low, kind: 'low' })
    }
  }
  return pivots
}
