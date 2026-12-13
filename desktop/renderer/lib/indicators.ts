/**
 * Moving averages for the price pane (the 50/200 pair and agent `ema`/`sma`
 * overlays). Every value at index `i` reads `bars[0..=i]` only.
 */
import type { LineData, UTCTimestamp } from 'lightweight-charts'

import type { Bar } from '../types/sidecar/bar'

function tsOf(bar: Bar): UTCTimestamp {
  return Math.floor(new Date(bar.event_ts).getTime() / 1000) as UTCTimestamp
}

/**
 * Exponential Moving Average. Seeded with the SMA of the first `period`
 * closes; subsequent values use the standard recurrence
 * `ema_i = (close_i - ema_{i-1}) * k + ema_{i-1}` with `k = 2 / (period + 1)`.
 *
 * Returns an empty array if `period <= 0` or `bars.length < period`.
 */
export function computeEma(bars: ReadonlyArray<Bar>, period: number): LineData[] {
  if (period <= 0 || bars.length < period) return []
  const multiplier = 2 / (period + 1)
  const result: LineData[] = []

  let seed = 0
  for (let i = 0; i < period; i++) seed += bars[i].close
  seed /= period
  result.push({ time: tsOf(bars[period - 1]), value: seed })

  let prev = seed
  for (let i = period; i < bars.length; i++) {
    const next = (bars[i].close - prev) * multiplier + prev
    result.push({ time: tsOf(bars[i]), value: next })
    prev = next
  }
  return result
}

/**
 * Simple Moving Average over a rolling window of `period` closes. Returns
 * an empty array if `period <= 0` or `bars.length < period`.
 */
export function computeSma(bars: ReadonlyArray<Bar>, period: number): LineData[] {
  if (period <= 0 || bars.length < period) return []
  const result: LineData[] = []
  let sum = 0
  for (let i = 0; i < bars.length; i++) {
    sum += bars[i].close
    if (i >= period) sum -= bars[i - period].close
    if (i >= period - 1) {
      result.push({ time: tsOf(bars[i]), value: sum / period })
    }
  }
  return result
}
