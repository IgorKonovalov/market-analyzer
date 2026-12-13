/**
 * The chart's toolbar (lifted out of `CandlestickChart` in the Plan 0072 phase 8
 * decomposition). Presentational: the agent-mode range-select toggle. State is
 * owned upstream (`useChartGestures`) and passed in. Reuses the parent chart
 * stylesheet; the `data-testid` is a behavioural anchor.
 *
 * Plan 0118 removed the "Candlesticks" / "Chart patterns" scan buttons: the
 * `/scan_patterns` and `/scan_chart_patterns` routes are gone, and chart-pattern
 * trendlines now arrive only over SSE from the agent's tool.
 */
import { t } from '../lib/i18n'
import styles from './CandlestickChart.module.css'

interface ChartToolbarProps {
  selectRangeMode: boolean
  toggleSelectRange: () => void
}

export function ChartToolbar({
  selectRangeMode,
  toggleSelectRange,
}: ChartToolbarProps): JSX.Element {
  return (
    <div className={styles.controls}>
      <button
        type="button"
        data-testid="select-range-toggle"
        aria-pressed={selectRangeMode}
        className={styles.selectRangeButton}
        onClick={toggleSelectRange}
      >
        {selectRangeMode ? t('chart.selectingRange') : t('chart.selectRange')}
      </button>
    </div>
  )
}
