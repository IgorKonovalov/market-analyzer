/**
 * The chart route. **Controlled** — the parent (App.tsx) owns symbol,
 * timeframe, range, and overlays, so SSE envelopes from `useEventStream` can
 * mutate the chart context without remounting (Plan 0007 phase 4).
 *
 * The view still owns the four async states (loading / error / empty /
 * populated), the Refresh button, and the owner's position overlay for the
 * symbol on screen.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { CandlestickChart } from '../components/CandlestickChart'
import { SymbolPicker } from '../components/SymbolPicker'
import { Toast } from '../components/Toast'
import type { Timeframe } from '../lib/timeframes'
import { useAnnotationsPoll } from '../hooks/useAnnotationsPoll'
import { useBackfillState } from '../hooks/useBackfillState'
import { useOhlcvHistory } from '../hooks/useOhlcvHistory'
import { usePositionOverlay } from '../hooks/usePositionOverlay'
import type { Divergence, DrawingSpec, OverlaySpec, TrendlineSpec } from '../types/events'
import type { Bar } from '../types/sidecar/bar'
import styles from './OhlcvView.module.css'

export interface OhlcvViewProps {
  symbol: string
  timeframe: Timeframe
  /** ISO 8601 UTC, inclusive. */
  range_start: string
  /** ISO 8601 UTC, inclusive. */
  range_end: string
  /** The agent's overlays (`chart.show` / `chart.update`). */
  overlays: ReadonlyArray<OverlaySpec>
  /** Pattern trendlines from `chart.trendlines`. */
  trendlines?: ReadonlyArray<TrendlineSpec>
  /** Price↔oscillator divergences from `chart.divergences`. */
  divergences?: ReadonlyArray<Divergence>
  /** The agent's drawings from `chart.annotations`; a replaced set also refreshes
   * the position overlay, since `position_risk` publishes one. */
  agentDrawings?: ReadonlyArray<DrawingSpec>
  onSymbolChange: (symbol: string) => void
  onTimeframeChange: (timeframe: Timeframe) => void
  onRefresh: () => void
}

export function OhlcvView({
  symbol,
  timeframe,
  range_start,
  range_end,
  overlays,
  trendlines,
  divergences,
  agentDrawings,
  onSymbolChange,
  onTimeframeChange,
  onRefresh,
}: OhlcvViewProps): JSX.Element {
  const start = useMemo(() => new Date(range_start), [range_start])
  const end = useMemo(() => new Date(range_end), [range_end])

  const {
    bars,
    isLoading,
    isRefetching,
    error,
    historyClampedDays,
    refetch,
    loadOlder,
    isLoadingOlder,
    olderError,
    reachedStart,
  } = useOhlcvHistory({ symbol, timeframe, start, end })
  // Lazy paging prepends bars older than the initial window; widen the
  // annotation poll to the buffer's earliest so markers cover prepended bars
  // (Plan 0030 phase 1). End stays the prop window; we never page right.
  const annStart = useMemo(
    () => (bars && bars.length > 0 ? new Date(bars[0].event_ts) : start),
    [bars, start],
  )
  const { annotations } = useAnnotationsPoll({ symbol, timeframe, start: annStart, end })
  const { isBackfilling, error: backfillError } = useBackfillState({ symbol, timeframe, refetch })
  const positions = usePositionOverlay(symbol, agentDrawings)

  // A fresh backfill failure re-shows the toast even if a prior one was dismissed.
  const [toastDismissed, setToastDismissed] = useState(false)
  useEffect(() => {
    if (backfillError) setToastDismissed(false)
  }, [backfillError])
  const showToast = backfillError !== null && !toastDismissed

  // Refresh = advance the window end to "now" (via the parent) AND force a
  // genuine reload of the series. Window-advance alone often takes the cheap
  // overlapping-edge path, which is a no-op when there are no newer bars (market
  // closed, same session) — so the button felt dead. The `refetch()` makes every
  // click a real, observable load that drives the in-flight/confirmation states.
  const handleRefresh = useCallback(() => {
    onRefresh()
    refetch()
  }, [onRefresh, refetch])

  // Brief "Updated ✓" confirmation on a successful refresh. A cached reload can
  // settle faster than the eye catches the spinner, so a short post-completion
  // flash is what actually makes the action feel like it did something.
  const [justRefreshed, setJustRefreshed] = useState(false)
  const wasRefetchingRef = useRef(false)
  useEffect(() => {
    const was = wasRefetchingRef.current
    wasRefetchingRef.current = isRefetching
    if (was && !isRefetching && !error) {
      setJustRefreshed(true)
      const timer = setTimeout(() => setJustRefreshed(false), 1400)
      return () => clearTimeout(timer)
    }
    return undefined
  }, [isRefetching, error])

  return (
    <section className={styles.root} aria-label={`OHLCV view for ${symbol} ${timeframe}`}>
      <header className={styles.toolbar}>
        <SymbolPicker
          symbol={symbol}
          timeframe={timeframe}
          onSymbolChange={onSymbolChange}
          onTimeframeChange={onTimeframeChange}
          disabled={isLoading}
        />
        <PriceHeader symbol={symbol} bars={bars ?? []} />
        <button
          type="button"
          className={styles.refresh}
          onClick={handleRefresh}
          disabled={isLoading || isRefetching}
          // Stable accessible name across the visual states below, so assistive
          // tech (and the e2e role lookup) always see the button as "Refresh".
          // `aria-busy` carries the in-flight state to screen readers.
          aria-label="Refresh"
          aria-busy={isRefetching}
          data-testid="ohlcv-refresh"
          data-state={isRefetching ? 'refreshing' : justRefreshed ? 'updated' : 'idle'}
        >
          {isRefetching ? (
            <>
              <span className={styles.spinnerDot} aria-hidden="true" />
              Refreshing…
            </>
          ) : justRefreshed ? (
            'Updated ✓'
          ) : (
            'Refresh'
          )}
        </button>
        {isBackfilling && (
          <span
            className={styles.backfillSpinner}
            role="status"
            data-testid="ohlcv-backfill-spinner"
            aria-label={`Backfilling ${symbol} ${timeframe}`}
          >
            <span className={styles.spinnerDot} aria-hidden="true" />
            Backfilling…
          </span>
        )}
      </header>

      <div className={styles.body}>
        {isLoading && (
          <div className={styles.skeleton} role="status" aria-label="Loading chart">
            {`Loading ${symbol} ${timeframe}…`}
          </div>
        )}
        {!isLoading && error && (
          <div className={styles.error} role="alert">
            <p>
              Failed to load <strong>{symbol}</strong> {timeframe}: {error.message}
            </p>
            <button type="button" onClick={refetch}>
              Retry
            </button>
          </div>
        )}
        {!isLoading && !error && bars && bars.length === 0 && (
          <div className={styles.empty} role="status" data-testid="ohlcv-empty">
            {`No bars for ${symbol} ${timeframe} in this window.`}
          </div>
        )}
        {!isLoading && !error && historyClampedDays !== null && (
          <div className={styles.historyNotice} role="status" data-testid="ohlcv-history-clamped">
            <span aria-hidden="true">ℹ</span>{' '}
            {`showing max available history (~${historyClampedDays}d) for ${timeframe}`}
          </div>
        )}
        {!isLoading && !error && bars && bars.length > 0 && (
          <CandlestickChart
            bars={bars}
            annotations={annotations}
            overlays={overlays}
            trendlines={trendlines}
            divergences={divergences}
            agentDrawings={agentDrawings}
            positions={positions}
            symbol={symbol}
            timeframe={timeframe}
            onReachLeftEdge={loadOlder}
            historyTriggerEnabled={!isLoadingOlder && !reachedStart}
            ariaLabel={`Candlestick chart for ${symbol} ${timeframe}, ${bars.length} bars`}
          />
        )}

        {/* Lazy-history affordances (Plan 0030), pinned to the chart's left
            edge. Neither shows once the start of available history is reached. */}
        {isLoadingOlder && !reachedStart && (
          <span
            className={styles.historyLoading}
            role="status"
            data-testid="ohlcv-history-loading"
            aria-label="Loading older bars"
          >
            <span className={styles.spinnerDot} aria-hidden="true" />
            Loading history…
          </span>
        )}
        {olderError && !reachedStart && (
          <div className={styles.historyError} role="alert" data-testid="ohlcv-history-error">
            <span>Couldn’t load older bars: {olderError.message}</span>
            <button type="button" onClick={loadOlder}>
              Retry
            </button>
          </div>
        )}
      </div>

      {showToast && backfillError && (
        <Toast
          tone="error"
          message={`Backfill failed (${backfillError.reason}): ${backfillError.message}`}
          onDismiss={() => setToastDismissed(true)}
        />
      )}
    </section>
  )
}

/** Fixed `en-US` formatting so the rendered price is deterministic regardless of
 * the host locale (and asserts cleanly in tests). Two decimals + thousands
 * separators. */
function formatPrice(price: number): string {
  return price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

export interface PriceHeaderProps {
  symbol: string
  /** The already-loaded OHLCV buffer; the header reads its last bar. */
  bars: ReadonlyArray<Bar>
}

/**
 * The current-price header. Shows the last loaded bar's close and its change
 * against the previous bar's close (Plan 0118: the live `/quote` poll is gone, so
 * the price comes from the OHLCV data the chart already holds — no extra fetch).
 * Shows an em dash until bars load. The change renders in the bullish/bearish
 * theme tokens.
 */
export function PriceHeader({ symbol, bars }: PriceHeaderProps): JSX.Element {
  const last = bars.length > 0 ? bars[bars.length - 1] : undefined
  const prev = bars.length > 1 ? bars[bars.length - 2] : undefined
  const change =
    last !== undefined && prev !== undefined && prev.close !== 0
      ? ((last.close - prev.close) / prev.close) * 100
      : null
  return (
    <div className={styles.priceHeader} aria-label={`Current price for ${symbol}`}>
      <span className={styles.priceValue} data-testid="price-value">
        {last !== undefined ? formatPrice(last.close) : '—'}
      </span>
      {change !== null && (
        <span
          className={styles.priceChange}
          data-direction={change >= 0 ? 'up' : 'down'}
          data-testid="price-change"
        >
          {change >= 0 ? '+' : ''}
          {change.toFixed(2)}%
        </span>
      )}
    </div>
  )
}
