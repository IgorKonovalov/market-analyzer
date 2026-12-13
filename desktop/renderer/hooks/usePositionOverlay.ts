/**
 * The owner's open positions on `symbol`, each with its risk read, shaped for the
 * chart overlay. Refetched on a symbol change and whenever `refreshKey` changes:
 * the caller passes the agent's drawing set for the symbol, which a
 * `position_risk` call replaces via `chart.annotations`, so the overlay follows
 * the call. Best-effort: the chart works without it, so a failed read logs and
 * draws nothing for that position rather than blocking the chart.
 */
import { useEffect, useState } from 'react'

import { api } from '../api/client'
import { overlaySpecFor, type PositionOverlaySpec } from '../lib/positionOverlay'

const NONE: PositionOverlaySpec[] = []

export function usePositionOverlay(symbol: string, refreshKey: unknown): PositionOverlaySpec[] {
  const [loaded, setLoaded] = useState<{ symbol: string; specs: PositionOverlaySpec[] } | null>(
    null,
  )
  useEffect(() => {
    let alive = true
    api
      .getPositions('open')
      .then((positions) =>
        Promise.allSettled(
          positions
            .filter((p) => p.symbol.toUpperCase() === symbol.toUpperCase())
            .map((p) => api.getPositionRisk(p.id).then((risk) => overlaySpecFor(p, risk))),
        ),
      )
      .then((results) => {
        if (!alive) return
        const specs: PositionOverlaySpec[] = []
        for (const r of results) {
          if (r.status === 'fulfilled') specs.push(r.value)
          else console.warn('[usePositionOverlay] risk read failed', r.reason)
        }
        setLoaded({ symbol, specs })
      })
      .catch((err: unknown) => {
        console.warn('[usePositionOverlay] positions read failed', err)
      })
    return () => {
      alive = false
    }
  }, [symbol, refreshKey])
  // Never draw the previous symbol's positions while the new symbol loads.
  return loaded !== null && loaded.symbol === symbol ? loaded.specs : NONE
}
