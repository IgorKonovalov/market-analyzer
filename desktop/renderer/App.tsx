/**
 * Three views: OHLCV chart (default), Alerts, Settings (Plan 0118 cut the
 * rest). Plain top-bar tabs, no grouped menu.
 *
 * Plan 0007 phase 4 lifts the chart-context state (symbol/timeframe/range/
 * overlays) out of OhlcvView so the SSE event handlers can mutate it without
 * remounting the chart. The reducer + handlers live in
 * `renderer/handlers/chartHandlers.ts`; `useEventStream` is mounted at this
 * top level so the subscription survives view switches.
 */
import { useEffect, useReducer, useState } from 'react'

import { notifyAlert } from './handlers/alertBus'
import { notifyBackfill } from './handlers/backfillBus'
import { chartReducer, initialChartState, DEFAULT_LOOKBACK_DAYS } from './handlers/chartHandlers'
import { useEventStream } from './hooks/useEventStream'
import { useLocale } from './hooks/useLocalePref'
import styles from './App.module.css'
import { AlertToaster } from './components/AlertToaster'
import { ThemeToggle } from './components/ThemeToggle'
import { t } from './lib/i18n'
import type { Timeframe } from './lib/timeframes'
import { AlertsView } from './views/AlertsView'
import { OhlcvView } from './views/OhlcvView'
import { SettingsView } from './views/SettingsView'

type View = 'chart' | 'alerts' | 'settings'

const NAV_TABS: ReadonlyArray<{ view: View; labelKey: string; testid: string }> = [
  { view: 'chart', labelKey: 'app.nav.chart', testid: 'nav-chart' },
  { view: 'alerts', labelKey: 'app.nav.alerts', testid: 'nav-alerts' },
  { view: 'settings', labelKey: 'app.nav.settings', testid: 'nav-settings' },
]

/**
 * Test-only window-attached snapshot of the chart state. The Playwright
 * e2e in `tests/live-chart.spec.ts` asserts against this rather than
 * canvas pixels (per Plan 0007 phase 4's done-when, which calls out
 * `window.__test_chart_state__.overlays` explicitly). Contains no secrets
 * — bearer is held only in the api/client.ts module closure — so leaving
 * the hook attached in production is acceptable.
 */
declare global {
  interface Window {
    __test_chart_state__?: {
      symbol: string
      timeframe: string
      range_start: string
      range_end: string
      overlays: ReadonlyArray<{ kind: string; period?: number | null }>
    }
  }
}

export function App(): JSX.Element {
  // Subscribe to the locale at the root so any `setLocale` re-renders the whole
  // tree and every `t()`-keyed surface flips on the spot (Plan 0069 phase 3).
  const locale = useLocale()
  const [view, setView] = useState<View>('chart')
  const [chartState, dispatch] = useReducer(chartReducer, undefined, () =>
    initialChartState(new Date().toISOString()),
  )

  useEventStream({
    onChartShow: (payload) => dispatch({ kind: 'event/chart.show', payload }),
    onChartUpdate: (payload) => dispatch({ kind: 'event/chart.update', payload }),
    onChartTrendlines: (payload) => dispatch({ kind: 'event/chart.trendlines', payload }),
    onChartDivergences: (payload) => dispatch({ kind: 'event/chart.divergences', payload }),
    onChartAnnotations: (payload) => dispatch({ kind: 'event/chart.annotations', payload }),
    onOhlcvBackfillStarted: (payload) => notifyBackfill({ kind: 'started', payload }),
    onOhlcvBackfilled: (payload) => notifyBackfill({ kind: 'backfilled', payload }),
    onOhlcvBackfillFailed: (payload) => notifyBackfill({ kind: 'failed', payload }),
    // Plan 0060: validated alert payloads fan out on the alertBus — the
    // AlertToaster (any view) and AlertsView's live-prepend both subscribe.
    onAlertTriggered: (payload) => notifyAlert(payload),
    onUpdateDropped: () => {
      console.warn('[App] chart.update_dropped — sidecar queue was full')
    },
  })

  // Mirror chart state onto a window-attached snapshot for the e2e test
  // hook. Re-runs on every reducer transition so Playwright sees the live
  // shape, not a stale capture.
  useEffect(() => {
    window.__test_chart_state__ = {
      symbol: chartState.symbol,
      timeframe: chartState.timeframe,
      range_start: chartState.range_start,
      range_end: chartState.range_end,
      overlays: chartState.overlays,
    }
  }, [chartState])

  const onSymbolChange = (symbol: string): void => dispatch({ kind: 'ui/set-symbol', symbol })
  const onTimeframeChange = (timeframe: Timeframe): void =>
    dispatch({ kind: 'ui/set-timeframe', timeframe })
  const onRefresh = (): void =>
    dispatch({
      kind: 'ui/refresh',
      nowIso: new Date().toISOString(),
      lookbackDays: DEFAULT_LOOKBACK_DAYS,
    })

  return (
    <main className="appShell" lang={locale}>
      <header className="appHeader">
        <h1>market-analyser</h1>
        <nav className={styles.nav} aria-label={t('app.nav.primaryLabel')}>
          {NAV_TABS.map((tab) => (
            <button
              key={tab.view}
              type="button"
              className={styles.tab}
              aria-current={view === tab.view ? 'page' : undefined}
              onClick={() => setView(tab.view)}
              data-testid={tab.testid}
            >
              {t(tab.labelKey)}
            </button>
          ))}
        </nav>
        <ThemeToggle />
      </header>
      {view === 'chart' && (
        <OhlcvView
          symbol={chartState.symbol}
          timeframe={chartState.timeframe}
          range_start={chartState.range_start}
          range_end={chartState.range_end}
          overlays={chartState.overlays}
          trendlines={chartState.trendlines}
          divergences={chartState.divergences}
          agentDrawings={chartState.agentDrawings}
          onSymbolChange={onSymbolChange}
          onTimeframeChange={onTimeframeChange}
          onRefresh={onRefresh}
        />
      )}
      {view === 'alerts' && <AlertsView />}
      {view === 'settings' && <SettingsView />}
      <AlertToaster />
    </main>
  )
}
