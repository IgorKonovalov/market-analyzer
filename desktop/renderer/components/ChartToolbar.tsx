/**
 * The controls row above the chart: the opt-in layers (MA 50/200 pair, the
 * oscillator pane, swing structure) and the agent-mode range-select toggle. The
 * layer choice persists in `localStorage['ma.chartLayers']` (the `ma.*`
 * presentation-pref convention); storage failures degrade to session-only.
 */
import { useState } from 'react'

import styles from './CandlestickChart.module.css'

export interface ChartLayers {
  ma: boolean
  oscillator: boolean
  structure: boolean
}

const STORAGE_KEY = 'ma.chartLayers'
const DEFAULT_LAYERS: ChartLayers = { ma: true, oscillator: true, structure: true }
const LAYER_LABELS: Record<keyof ChartLayers, string> = {
  ma: 'MA 50/200',
  oscillator: 'Oscillator',
  structure: 'Structure',
}

function readLayers(): ChartLayers {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (raw !== null) return { ...DEFAULT_LAYERS, ...(JSON.parse(raw) as Partial<ChartLayers>) }
  } catch {
    /* blocked or malformed storage → defaults */
  }
  return DEFAULT_LAYERS
}

export function useChartLayers(): [ChartLayers, (key: keyof ChartLayers) => void] {
  const [layers, setLayers] = useState(readLayers)
  const toggle = (key: keyof ChartLayers): void =>
    setLayers((prev) => {
      const next = { ...prev, [key]: !prev[key] }
      try {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
      } catch {
        /* session-only */
      }
      return next
    })
  return [layers, toggle]
}

interface ChartToolbarProps {
  layers: ChartLayers
  onToggleLayer: (key: keyof ChartLayers) => void
  selectRangeMode: boolean
  toggleSelectRange: () => void
}

export function ChartToolbar({
  layers,
  onToggleLayer,
  selectRangeMode,
  toggleSelectRange,
}: ChartToolbarProps): JSX.Element {
  return (
    <div className={styles.controls}>
      {(Object.keys(LAYER_LABELS) as Array<keyof ChartLayers>).map((key) => (
        <button
          key={key}
          type="button"
          data-testid={`layer-toggle-${key}`}
          aria-pressed={layers[key]}
          className={styles.selectRangeButton}
          onClick={() => onToggleLayer(key)}
        >
          {LAYER_LABELS[key]}
        </button>
      ))}
      <button
        type="button"
        data-testid="select-range-toggle"
        aria-pressed={selectRangeMode}
        className={styles.selectRangeButton}
        onClick={toggleSelectRange}
      >
        {selectRangeMode ? 'Selecting range… (Esc to cancel)' : 'Select range'}
      </button>
    </div>
  )
}
