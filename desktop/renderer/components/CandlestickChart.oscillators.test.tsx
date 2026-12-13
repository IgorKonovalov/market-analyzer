/**
 * Oscillators draw in their OWN v5 sub-panes (`addSeries(def, opts, paneIndex)`):
 * RSI by default, plus any agent oscillator overlay, and the toolbar toggle hides
 * and re-creates the stack.
 *
 * Drives the REAL component with a mocked `lightweight-charts` that captures the
 * `paneIndex` each series is placed on.
 */
import '@testing-library/jest-dom'
import { fireEvent, render, screen } from '@testing-library/react'

import { CandlestickChart } from './CandlestickChart'
import type { Bar } from '../types/sidecar/bar'

interface FakeSeries {
  _opts: Record<string, unknown>
  _paneIndex: number | undefined
  _type: string
  setData: jest.Mock
  applyOptions: jest.Mock
}

let allSeries: FakeSeries[] = []
let removedSeries: FakeSeries[] = []
let addPaneCount = 0
let removePaneCalls: number[] = []

function reset(): void {
  allSeries = []
  removedSeries = []
  addPaneCount = 0
  removePaneCalls = []
}

function makeSeries(type: string, opts: unknown, paneIndex: number | undefined): FakeSeries {
  const s = {
    _opts: (opts ?? {}) as Record<string, unknown>,
    _paneIndex: paneIndex,
    _type: type,
    setData: jest.fn(),
    applyOptions: jest.fn(),
    attachPrimitive: jest.fn(),
    detachPrimitive: jest.fn(),
    setMarkers: jest.fn(),
    createPriceLine: jest.fn(() => ({ applyOptions: jest.fn() })),
    removePriceLine: jest.fn(),
  } as FakeSeries
  allSeries.push(s)
  return s
}

jest.mock('lightweight-charts', () => ({
  ...jest.requireActual('../tests/chartMockShared').seriesDefs,
  createSeriesMarkers: jest.requireActual('../tests/chartMockShared').createSeriesMarkers,
  ColorType: { Solid: 'solid' },
  createChart: jest.fn(() => ({
    addSeries: jest.fn((def: { seriesType?: string }, opts: unknown, paneIndex?: number) =>
      makeSeries(def?.seriesType ?? 'Line', opts, paneIndex),
    ),
    addPane: jest.fn(() => {
      addPaneCount += 1
      return { setHeight: jest.fn(), getHeight: jest.fn(() => 0) }
    }),
    removePane: jest.fn((i: number) => removePaneCalls.push(i)),
    panes: jest.fn(() =>
      Array.from({ length: addPaneCount + 1 }, () => ({
        setHeight: jest.fn(),
        getHeight: jest.fn(() => 0),
      })),
    ),
    removeSeries: jest.fn((s: FakeSeries) => removedSeries.push(s)),
    priceScale: jest.fn(() => ({ applyOptions: jest.fn() })),
    remove: jest.fn(),
    applyOptions: jest.fn(),
    timeScale: () => ({
      fitContent: jest.fn(),
      getVisibleLogicalRange: jest.fn(() => null),
      setVisibleLogicalRange: jest.fn(),
      subscribeVisibleLogicalRangeChange: jest.fn(),
      unsubscribeVisibleLogicalRangeChange: jest.fn(),
    }),
    subscribeClick: jest.fn(),
    unsubscribeClick: jest.fn(),
    subscribeCrosshairMove: jest.fn(),
    unsubscribeCrosshairMove: jest.fn(),
  })),
}))

// A rising/varying 30-bar series so the oscillators are well-defined at defaults.
const BARS: Bar[] = Array.from({ length: 30 }, (_, i) => ({
  symbol: 'BTC-USD',
  timeframe: '1d',
  event_ts: `2026-04-${String(i + 1).padStart(2, '0')}T00:00:00+00:00`,
  open: 100 + i,
  high: 102 + i + (i % 3),
  low: 98 + i - (i % 2),
  close: 100 + i + (i % 4),
  volume: 1_000_000,
  source: 'fixture',
}))

/** Line series drawn below the price pane (paneIndex >= 1). */
function oscillatorPaneSeries(): FakeSeries[] {
  return allSeries.filter((s) => s._type === 'Line' && (s._paneIndex ?? 0) >= 1)
}

beforeEach(() => {
  reset()
  window.localStorage.clear()
})

describe('oscillator sub-panes', () => {
  it('draws the default RSI on its own pane', () => {
    render(<CandlestickChart bars={BARS} />)
    const panes = oscillatorPaneSeries()
    expect(panes).toHaveLength(1)
    expect(panes[0]._paneIndex).toBe(1)
    expect(panes[0].setData).toHaveBeenCalled()
  })

  it('adds an agent oscillator overlay (mfi) on the next pane', () => {
    render(<CandlestickChart bars={BARS} overlays={[{ kind: 'mfi' }]} />)
    expect(oscillatorPaneSeries().map((s) => s._paneIndex)).toEqual([1, 2])
  })

  it('the toolbar toggle removes the oscillator series and re-creates them', () => {
    render(<CandlestickChart bars={BARS} overlays={[{ kind: 'macd' }]} />)
    const drawn = oscillatorPaneSeries()
    expect(drawn).toHaveLength(2)

    fireEvent.click(screen.getByTestId('layer-toggle-oscillator'))
    for (const s of drawn) expect(removedSeries).toContain(s)

    fireEvent.click(screen.getByTestId('layer-toggle-oscillator'))
    expect(oscillatorPaneSeries().filter((s) => !removedSeries.includes(s))).toHaveLength(2)
  })

  it('does not draw an oscillator on the price pane (no double-draw)', () => {
    render(<CandlestickChart bars={BARS} overlays={[{ kind: 'rsi' }]} />)
    expect(oscillatorPaneSeries()).toHaveLength(1)
    // The price-pane lines are the MA pair only.
    const pricePaneLines = allSeries.filter((s) => s._type === 'Line' && (s._paneIndex ?? 0) === 0)
    expect(pricePaneLines).toHaveLength(2)
  })
})
