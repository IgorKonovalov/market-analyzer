/**
 * Volume math for the chart: the volume histogram on the price pane and the OBV
 * and MFI sub-panes (both are `chart.divergences` oscillators). Presentation
 * copies of `analysis/volume.py`; every value at index `i` reads `bars[0..=i]`.
 */
import type { HistogramData, LineData, UTCTimestamp } from 'lightweight-charts'

import type { Bar } from '../types/sidecar/bar'

export const MFI_PERIOD = 14

// Semi-transparent so the histogram reads as a backdrop band under the candles.
export const VOLUME_BULLISH_COLOR = 'rgba(22, 163, 74, 0.5)' // close >= open
export const VOLUME_BEARISH_COLOR = 'rgba(220, 38, 38, 0.5)' // close < open

function tsOf(bar: Bar): UTCTimestamp {
  return Math.floor(new Date(bar.event_ts).getTime() / 1000) as UTCTimestamp
}

/**
 * Per-bar volume histogram data, each bar tinted bullish when `close >= open`
 * and bearish otherwise. One point per bar; empty when `bars` is empty.
 */
export function computeVolumeBars(bars: ReadonlyArray<Bar>): HistogramData[] {
  return bars.map((b) => ({
    time: tsOf(b),
    value: b.volume,
    color: b.close >= b.open ? VOLUME_BULLISH_COLOR : VOLUME_BEARISH_COLOR,
  }))
}

/**
 * Cumulative on-balance volume, seeded at `0` on the first bar. From `i >= 1`,
 * the bar's volume is added when `close > prev_close`, subtracted when
 * `close < prev_close`, and unchanged on a flat close. One point per bar; empty
 * when `bars` is empty. Mirrors `analysis/volume.py::obv`.
 */
export function computeObv(bars: ReadonlyArray<Bar>): LineData[] {
  if (bars.length === 0) return []
  const result: LineData[] = [{ time: tsOf(bars[0]), value: 0 }]
  let cumulative = 0
  for (let i = 1; i < bars.length; i++) {
    if (bars[i].close > bars[i - 1].close) cumulative += bars[i].volume
    else if (bars[i].close < bars[i - 1].close) cumulative -= bars[i].volume
    result.push({ time: tsOf(bars[i]), value: cumulative })
  }
  return result
}

/**
 * Money Flow Index — a volume-weighted RSI over the trailing `period` bars.
 * Mirror of `analysis/volume.py::mfi`: raw money flow is the typical price
 * `(high + low + close) / 3` times volume; `MFI = 100 * positive / (positive +
 * negative)` where a bar's flow is positive/negative as its typical price rose /
 * fell from the prior bar. `None`/skip for `i < period` and for a wholly flat
 * typical-price window (no directional flow). Default 14.
 */
export function computeMfi(bars: ReadonlyArray<Bar>, period = MFI_PERIOD): LineData[] {
  if (period < 1 || bars.length <= period) return []
  const tp = bars.map((b) => (b.high + b.low + b.close) / 3)
  const raw = bars.map((b, i) => tp[i] * b.volume)
  const out: LineData[] = []
  for (let i = period; i < bars.length; i++) {
    let positive = 0
    let negative = 0
    for (let j = i - period + 1; j <= i; j++) {
      if (tp[j] > tp[j - 1]) positive += raw[j]
      else if (tp[j] < tp[j - 1]) negative += raw[j]
    }
    const denom = positive + negative
    if (denom === 0) continue
    out.push({ time: tsOf(bars[i]), value: (100 * positive) / denom })
  }
  return out
}
