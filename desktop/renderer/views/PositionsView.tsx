/**
 * Positions — the owner's recorded positions (written by the agent through the
 * `positions` MCP tool) with a per-row risk card read from
 * `GET /positions/{id}/risk`. Advisory read-out only: nothing here places,
 * changes or closes an order.
 *
 * Clicking a row expands its risk card and points the chart at the symbol;
 * "Show on chart" also switches to the Chart tab.
 */
import { useEffect, useState } from 'react'

import { api } from '../api/client'
import { formatDateTime, formatNum, formatPercent } from '../lib/format'
import { formatR } from '../lib/positionOverlay'
import type { Position } from '../types/sidecar/position'
import type { PositionRisk } from '../types/sidecar/position-risk'
import styles from './PositionsView.module.css'

type Load<T> = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; data: T }

const VENUES: Record<Position['venue'], string> = {
  binance_usdm: 'Binance USDⓈ-M',
  bybit_uta: 'Bybit',
  spot: 'Spot',
}

const FLAG_TEXT: Record<PositionRisk['flags'][number], string> = {
  stop_breached: 'Price is through the stop.',
  stop_wide: 'The stop is more than 3 ATR from entry.',
  rr_below_2: 'The nearest structural target pays less than 2R.',
  oversized: 'Size is above the risk budget.',
  liquidation_before_stop:
    'Liquidation comes before the stop: the venue would close the position first.',
  no_stop: 'No stop is set, so 1R is undefined.',
  against_htf_trend: 'The position runs against the higher-timeframe trend.',
}

const BASIS_TEXT: Record<NonNullable<PositionRisk['liquidation']['basis']>, string> = {
  exchange_reported: 'reported by the exchange',
  exact: 'exact, from the exchange tier table',
  estimate: 'estimate, from bundled tiers',
}

function message(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

export interface PositionsViewProps {
  /** Point the chart at a symbol without leaving this view. */
  onSelectSymbol: (symbol: string) => void
  /** Point the chart at a symbol and switch to it. */
  onShowChart: (symbol: string) => void
}

export function PositionsView({ onSelectSymbol, onShowChart }: PositionsViewProps): JSX.Element {
  const [showClosed, setShowClosed] = useState(false)
  const [reload, setReload] = useState(0)
  const [list, setList] = useState<Load<Position[]>>({ kind: 'loading' })
  const [expanded, setExpanded] = useState<number | null>(null)

  useEffect(() => {
    let alive = true
    setList({ kind: 'loading' })
    api
      .getPositions(showClosed ? 'all' : 'open')
      .then((data) => alive && setList({ kind: 'ready', data }))
      .catch((err: unknown) => alive && setList({ kind: 'error', message: message(err) }))
    return () => {
      alive = false
    }
  }, [showClosed, reload])

  const select = (p: Position): void => {
    setExpanded((prev) => (prev === p.id ? null : p.id))
    onSelectSymbol(p.symbol)
  }

  return (
    <section className={styles.view} aria-labelledby="positions-heading">
      <header className={styles.header}>
        <h2 id="positions-heading" className={styles.title}>
          Positions
        </h2>
        <label className={styles.toggle}>
          <input
            type="checkbox"
            checked={showClosed}
            onChange={(e) => setShowClosed(e.target.checked)}
            data-testid="positions-show-closed"
          />
          Show closed
        </label>
      </header>
      <p className={styles.muted}>
        Advisory read-out of the positions you recorded through the agent. Facts and risk arithmetic
        only; nothing here places or changes an order.
      </p>

      {list.kind === 'loading' && (
        <p className={styles.muted} role="status">
          Loading positions…
        </p>
      )}
      {list.kind === 'error' && (
        <div className={styles.error} role="alert">
          <span>Failed to load positions: {list.message}</span>
          <button type="button" onClick={() => setReload((n) => n + 1)}>
            Retry
          </button>
        </div>
      )}
      {list.kind === 'ready' && list.data.length === 0 && (
        <p className={styles.muted} role="status" data-testid="positions-empty">
          {showClosed ? 'No positions recorded.' : 'No open positions.'} Ask the agent to record one
          with the positions tool.
        </p>
      )}
      {list.kind === 'ready' && list.data.length > 0 && (
        <table className={styles.table} data-testid="positions-table">
          <thead>
            <tr>
              <th scope="col">Symbol</th>
              <th scope="col">Side</th>
              <th scope="col">Venue</th>
              <th scope="col">Entry</th>
              <th scope="col">Size</th>
              <th scope="col">Leverage</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {list.data.map((p) => (
              <PositionRow
                key={p.id}
                position={p}
                expanded={expanded === p.id}
                onSelect={() => select(p)}
                onShowChart={() => onShowChart(p.symbol)}
              />
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

interface PositionRowProps {
  position: Position
  expanded: boolean
  onSelect: () => void
  onShowChart: () => void
}

function PositionRow({
  position: p,
  expanded,
  onSelect,
  onShowChart,
}: PositionRowProps): JSX.Element {
  const cardId = `position-risk-${p.id}`
  return (
    <>
      <tr className={styles.row} data-expanded={expanded} onClick={onSelect}>
        <td>
          <button
            type="button"
            className={styles.symbol}
            aria-expanded={expanded}
            aria-controls={cardId}
            onClick={(e) => {
              e.stopPropagation()
              onSelect()
            }}
            data-testid={`position-row-${p.id}`}
          >
            {p.symbol}
          </button>
        </td>
        <td className={p.side === 'long' ? styles.long : styles.short}>{p.side}</td>
        <td>{VENUES[p.venue]}</td>
        <td className={styles.num}>{formatNum(p.entry, 8)}</td>
        <td className={styles.num}>{formatNum(p.size, 8)}</td>
        <td className={styles.num}>
          {p.venue === 'spot' ? '—' : `${formatNum(p.leverage ?? 1)}×`}
        </td>
        <td>{p.status ?? 'open'}</td>
      </tr>
      {expanded && (
        <tr id={cardId}>
          <td colSpan={7} className={styles.cardCell}>
            <RiskCard position={p} onShowChart={onShowChart} />
          </td>
        </tr>
      )}
    </>
  )
}

function RiskCard({
  position,
  onShowChart,
}: {
  position: Position
  onShowChart: () => void
}): JSX.Element {
  const [reload, setReload] = useState(0)
  const [state, setState] = useState<Load<PositionRisk>>({ kind: 'loading' })
  useEffect(() => {
    let alive = true
    setState({ kind: 'loading' })
    api
      .getPositionRisk(position.id)
      .then((data) => alive && setState({ kind: 'ready', data }))
      .catch((err: unknown) => alive && setState({ kind: 'error', message: message(err) }))
    return () => {
      alive = false
    }
  }, [position.id, reload])

  if (state.kind === 'loading') {
    return (
      <p className={styles.muted} role="status">
        Reading risk for {position.symbol}…
      </p>
    )
  }
  if (state.kind === 'error') {
    return (
      <div className={styles.error} role="alert">
        <span>Failed to read risk: {state.message}</span>
        <button type="button" onClick={() => setReload((n) => n + 1)}>
          Retry
        </button>
      </div>
    )
  }
  const r = state.data
  return (
    <div className={styles.card} data-testid={`position-risk-card-${position.id}`}>
      <dl className={styles.facts}>
        <dt>1R</dt>
        <dd>
          {r.one_r === null
            ? 'Undefined without a stop'
            : `${formatNum(r.one_r)} quote · ${r.one_r_pct_equity === null ? 'set account equity for % of equity' : `${formatPercent(r.one_r_pct_equity)} of equity`}`}
        </dd>
        <dt>Current</dt>
        <dd>
          {r.current_r === null ? '—' : formatR(r.current_r)} at mark {formatNum(r.mark, 8)}
        </dd>
        <dt>Stop</dt>
        <dd>
          {r.stop === null
            ? 'No stop'
            : `${formatNum(r.stop, 8)} (${r.stop_source === 'owner' ? 'yours' : r.stop_rule}) · ${r.current_r === null ? '—' : `${(r.current_r + 1).toFixed(2)}R`} away · ${formatPercent((Math.abs(r.mark - r.stop) / r.mark) * 100)} from mark`}
        </dd>
        <dt>Liquidation</dt>
        <dd data-testid="risk-liquidation">
          <Liquidation risk={r} />
        </dd>
        <dt>Funding carry</dt>
        <dd>
          {r.funding === null
            ? 'No funding read (spot, or no stored funding print).'
            : `${r.funding.cost_per_day >= 0 ? 'Pays' : 'Receives'} ${formatNum(Math.abs(r.funding.cost_per_day))} per day${r.funding.cost_per_day_pct_equity === null ? '' : ` (${formatPercent(Math.abs(r.funding.cost_per_day_pct_equity), 4)} of equity)`} · ${formatPercent(r.funding.rate_annualised * 100)} annualised${r.funding.note ? ` · ${r.funding.note}` : ''}`}
        </dd>
        <dt>Targets</dt>
        <dd>
          {r.targets.length > 0
            ? r.targets
                .map((t) => `${formatNum(t.price, 8)} (${t.r === null ? '—' : formatR(t.r)})`)
                .join(', ')
            : r.nearest_structural_target !== null
              ? `None set; nearest structure ${formatNum(r.nearest_structural_target.price, 8)} (${r.nearest_structural_target.r === null ? '—' : formatR(r.nearest_structural_target.r)})`
              : 'None set'}
        </dd>
      </dl>
      {(r.flags.length > 0 || r.notes.length > 0) && (
        <ul className={styles.flags}>
          {r.flags.map((f) => (
            <li key={f} className={styles.flag}>
              {FLAG_TEXT[f]}
            </li>
          ))}
          {r.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      <footer className={styles.cardFooter}>
        <span className={styles.muted}>As of {formatDateTime(r.as_of)} UTC</span>
        <button type="button" onClick={onShowChart}>
          Show on chart
        </button>
      </footer>
    </div>
  )
}

function Liquidation({ risk }: { risk: PositionRisk }): JSX.Element {
  const liq = risk.liquidation
  if (risk.margin_mode === 'cross' || liq.price === null) {
    return <>{liq.note ?? (risk.venue === 'spot' ? 'None (spot)' : '—')}</>
  }
  return (
    <>
      {formatNum(liq.price, 8)} · {formatPercent(liq.distance_pct)} from mark ·{' '}
      {liq.basis === 'estimate' ? (
        <strong className={styles.estimate}>{BASIS_TEXT.estimate}</strong>
      ) : (
        liq.basis !== null && BASIS_TEXT[liq.basis]
      )}
    </>
  )
}
