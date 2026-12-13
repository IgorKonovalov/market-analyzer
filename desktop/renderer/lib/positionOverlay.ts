/**
 * The owner's open positions drawn on the chart, after TradingView's conventions
 * (research §5): an entry line, the stop labelled `−1R`, dashed target lines
 * labelled in R, a dotted liquidation line only in isolated margin (a cross
 * position's liquidation depends on the whole wallet, so there is no honest single
 * price), and translucent risk / reward zones that start at the position's open
 * time instead of spanning the chart. Lines are native price lines so each gets an
 * axis label; the zones are one series primitive, modelled on the official
 * Rectangle and Partial Price Line plugin examples. Advisory read-out only.
 */
import { LineStyle } from 'lightweight-charts'
import type {
  IPriceLine,
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesApi,
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  Time,
  UTCTimestamp,
} from 'lightweight-charts'

import { POSITION_LIQUIDATION_COLOR, POSITION_STOP_COLOR, POSITION_TARGET_COLOR } from './drawings'
import { toUtcSeconds } from './markers'
import { barTimesFromSeries, resolveTimeX } from './trendlines'
import type { Position } from '../types/sidecar/position'
import type { PositionRisk } from '../types/sidecar/position-risk'

export interface PositionOverlaySpec {
  id: number
  entry: number
  openedAt: UTCTimestamp
  stop: number | null
  targets: ReadonlyArray<{ price: number; r: number | null }>
  /** Isolated margin with a known price only; null otherwise. */
  liquidation: { price: number; estimate: boolean } | null
}

/** Owner targets when set, else the nearest structural target the risk read found. */
export function overlaySpecFor(position: Position, risk: PositionRisk): PositionOverlaySpec {
  const targets =
    risk.targets.length > 0
      ? risk.targets
      : risk.nearest_structural_target !== null
        ? [risk.nearest_structural_target]
        : []
  const liq = risk.liquidation
  return {
    id: position.id,
    entry: risk.entry,
    openedAt: toUtcSeconds(position.opened_at),
    stop: risk.stop,
    targets: targets.map((t) => ({ price: t.price, r: t.r })),
    liquidation:
      risk.margin_mode === 'isolated' && liq.price !== null
        ? { price: liq.price, estimate: liq.basis === 'estimate' }
        : null,
  }
}

/** `+2.0R` / `−0.5R`, with a real minus sign so the label never reads as a dash. */
export function formatR(r: number): string {
  return `${r < 0 ? '−' : '+'}${Math.abs(r).toFixed(1)}R`
}

/** Create the price lines for `specs` on `series`; the caller removes them. */
export function createPositionLines(
  series: ISeriesApi<'Candlestick'>,
  specs: ReadonlyArray<PositionOverlaySpec>,
  entryColor: string,
): IPriceLine[] {
  const line = (price: number, color: string, title: string, lineStyle: LineStyle): IPriceLine =>
    series.createPriceLine({ price, color, title, lineStyle, lineWidth: 1, axisLabelVisible: true })
  const lines: IPriceLine[] = []
  for (const spec of specs) {
    lines.push(line(spec.entry, entryColor, 'Entry', LineStyle.Solid))
    if (spec.stop !== null) lines.push(line(spec.stop, POSITION_STOP_COLOR, '−1R', LineStyle.Solid))
    for (const t of spec.targets) {
      const title = t.r !== null ? formatR(t.r) : 'Target'
      lines.push(line(t.price, POSITION_TARGET_COLOR, title, LineStyle.Dashed))
    }
    if (spec.liquidation !== null) {
      const title = spec.liquidation.estimate ? 'Liq. (estimate)' : 'Liq.'
      lines.push(line(spec.liquidation.price, POSITION_LIQUIDATION_COLOR, title, LineStyle.Dotted))
    }
  }
  return lines
}

interface Zone {
  from: UTCTimestamp
  top: number
  bottom: number
  color: string
}

const ZONE_ALPHA = 0.12

interface MediaScope {
  context: CanvasRenderingContext2D
  mediaSize: { width: number; height: number }
}
interface DrawTarget {
  useMediaCoordinateSpace(callback: (scope: MediaScope) => void): void
}

interface ZoneRect {
  x: number
  y1: number
  y2: number
  color: string
}

class ZonesRenderer implements IPrimitivePaneRenderer {
  constructor(private readonly rects: ZoneRect[]) {}

  draw(target: DrawTarget): void {
    target.useMediaCoordinateSpace(({ context, mediaSize }) => {
      context.save()
      context.globalAlpha = ZONE_ALPHA
      for (const r of this.rects) {
        const x = Math.max(0, r.x)
        if (x >= mediaSize.width) continue
        context.fillStyle = r.color
        context.fillRect(x, Math.min(r.y1, r.y2), mediaSize.width - x, Math.abs(r.y2 - r.y1))
      }
      context.restore()
    })
  }
}

/** Risk (entry↔stop) and reward (entry↔furthest target) zones from the open time
 * to the right edge, behind the candles. */
export class PositionZonesPrimitive implements ISeriesPrimitive<Time> {
  private zones: Zone[] = []
  private param: SeriesAttachedParameter<Time> | null = null

  attached(param: SeriesAttachedParameter<Time>): void {
    this.param = param
  }

  detached(): void {
    this.param = null
  }

  setPositions(specs: ReadonlyArray<PositionOverlaySpec>): void {
    this.zones = []
    for (const s of specs) {
      if (s.stop !== null) {
        this.zones.push({
          from: s.openedAt,
          top: s.entry,
          bottom: s.stop,
          color: POSITION_STOP_COLOR,
        })
      }
      const far = s.targets.reduce<number | null>(
        (acc, t) =>
          acc === null || Math.abs(t.price - s.entry) > Math.abs(acc - s.entry) ? t.price : acc,
        null,
      )
      if (far !== null) {
        this.zones.push({
          from: s.openedAt,
          top: s.entry,
          bottom: far,
          color: POSITION_TARGET_COLOR,
        })
      }
    }
    this.param?.requestUpdate()
  }

  private rects(): ZoneRect[] {
    if (this.param === null) return []
    const { chart, series } = this.param
    const timeScale = chart.timeScale()
    const barTimes = barTimesFromSeries(series.data())
    const out: ZoneRect[] = []
    for (const z of this.zones) {
      const x = resolveTimeX(
        z.from,
        (t) => timeScale.timeToCoordinate(t),
        barTimes,
        (logical) => timeScale.logicalToCoordinate(logical as Logical),
      )
      const y1 = series.priceToCoordinate(z.top)
      const y2 = series.priceToCoordinate(z.bottom)
      if (x === null || y1 === null || y2 === null) continue
      out.push({ x, y1, y2, color: z.color })
    }
    return out
  }

  paneViews(): readonly IPrimitivePaneView[] {
    if (this.zones.length === 0) return []
    return [{ zOrder: () => 'bottom', renderer: () => new ZonesRenderer(this.rects()) }]
  }
}
