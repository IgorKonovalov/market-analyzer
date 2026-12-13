/**
 * Client-side Fibonacci grid for a `fibonacci` overlay, a mirror of
 * `analysis/fibonacci.py`. Anchors come from the overlay's explicit swing (all
 * four `*_anchor_*` fields) or, when absent, the dominant recent swing. The
 * controller draws each level and the two anchor boundaries as price lines.
 */
import { dominantSwing } from './swings'
import type { OverlaySpec } from '../types/events'
import type { Bar } from '../types/sidecar/bar'

export const RETRACEMENT_RATIOS = [0.236, 0.382, 0.5, 0.618, 0.786] as const
export const EXTENSION_RATIOS = [1.272, 1.618, 2.0, 2.618] as const

/** Per-level colours, graded shallow to deep: warm shallow pullbacks, green/teal
 * at the watched 0.5/0.618 pair, cool deep, extensions violet to magenta. Static
 * mid-saturation hues that read on both themes. */
const FIB_LEVEL_COLORS: Record<string, string> = {
  '0.236': '#ef5350',
  '0.382': '#f59e0b',
  '0.5': '#16a34a',
  '0.618': '#0d9488',
  '0.786': '#3b82f6',
  '1.272': '#a855f7',
  '1.618': '#7c3aed',
  '2.0': '#c026d3',
  '2.618': '#e11d48',
}
const FIB_FALLBACK_COLOR = '#c084fc'
/** The 0/1 anchor boundaries in neutral slate, so they read as the grid's frame. */
export const FIB_ANCHOR_COLOR = '#94a3b8'

export function fibLevelColor(ratio: string): string {
  return FIB_LEVEL_COLORS[ratio] ?? FIB_FALLBACK_COLOR
}

export interface FibLevel {
  ratio: string
  price: number
}

export interface FibAnchors {
  highTs: string
  highPrice: number
  lowTs: string
  lowPrice: number
}

export interface FibGrid {
  kind: 'retracement' | 'extension'
  direction: 'bullish' | 'bearish'
  levels: FibLevel[]
  anchors: FibAnchors
}

/** The ratio's key as the Python `str(ratio)` prints it (`2.0`, not `2`). */
function ratioKey(ratio: number): string {
  return Number.isInteger(ratio) ? ratio.toFixed(1) : String(ratio)
}

function resolveAnchors(bars: Bar[], spec: OverlaySpec): FibAnchors | null {
  if (
    spec.high_anchor_ts != null &&
    spec.high_anchor_price != null &&
    spec.low_anchor_ts != null &&
    spec.low_anchor_price != null
  ) {
    return {
      highTs: spec.high_anchor_ts,
      highPrice: spec.high_anchor_price,
      lowTs: spec.low_anchor_ts,
      lowPrice: spec.low_anchor_price,
    }
  }
  const swing = dominantSwing(bars)
  if (swing === null) return null
  return {
    highTs: swing.high.ts,
    highPrice: swing.high.price,
    lowTs: swing.low.ts,
    lowPrice: swing.low.price,
  }
}

/** The grid for a `fibonacci` overlay, or `null` with no swing to anchor to.
 * `retracement` (default) places levels inside the swing; `extension` projects
 * them off the last close. */
export function fibonacciGrid(bars: Bar[], spec: OverlaySpec): FibGrid | null {
  const anchors = resolveAnchors(bars, spec)
  if (anchors === null) return null
  // Bullish when the low printed at or before the high (ISO strings compare
  // chronologically), as the Python `_direction`.
  const direction = anchors.lowTs <= anchors.highTs ? 'bullish' : 'bearish'
  const { highPrice, lowPrice } = anchors
  const span = highPrice - lowPrice
  const kind = spec.fib_kind ?? 'retracement'
  const levels: FibLevel[] = []
  if (kind === 'extension') {
    const base = bars.length > 0 ? bars[bars.length - 1].close : highPrice
    for (const r of EXTENSION_RATIOS) {
      levels.push({
        ratio: ratioKey(r),
        price: direction === 'bullish' ? base + r * span : base - r * span,
      })
    }
  } else {
    for (const r of RETRACEMENT_RATIOS) {
      levels.push({
        ratio: ratioKey(r),
        price: direction === 'bullish' ? highPrice - r * span : lowPrice + r * span,
      })
    }
  }
  return { kind, direction, levels, anchors }
}

export interface FibAnchorLine {
  key: 'anchor0' | 'anchor1'
  price: number
  title: string
}

/**
 * The two swing-anchor boundary lines, which disclose the leg the grid measures.
 * Ratio 0 sits where the leg ends (the high of a bullish leg, the low of a
 * bearish one), ratio 1 at its origin. An extension projects off the last close,
 * so its anchors are titled as the source swing rather than 0/1.
 */
export function fibAnchorLines(grid: FibGrid): FibAnchorLine[] {
  const { anchors, direction, kind } = grid
  const leg = `${direction} leg`
  const end =
    direction === 'bullish'
      ? { price: anchors.highPrice, side: 'high' }
      : { price: anchors.lowPrice, side: 'low' }
  const origin =
    direction === 'bullish'
      ? { price: anchors.lowPrice, side: 'low' }
      : { price: anchors.highPrice, side: 'high' }
  const [t0, t1] = kind === 'extension' ? ['Fib anchor', 'Fib anchor'] : ['Fib 0', 'Fib 1']
  return [
    { key: 'anchor0', price: end.price, title: `${t0} — ${leg} ${end.side}` },
    { key: 'anchor1', price: origin.price, title: `${t1} — ${leg} ${origin.side}` },
  ]
}
