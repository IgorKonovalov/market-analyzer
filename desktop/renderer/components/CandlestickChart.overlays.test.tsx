/**
 * Plan 0007 phase 4.5 done-when: the `overlays` prop on the chart drives
 * the renderer's `__test_chart_render__` hook:
 *   - Supported kind (ema/sma): one line per overlay with its period reflected,
 *     on top of the defaults (candles, volume, the SMA 50/200 pair, the RSI pane).
 *   - A kind the chart does not draw: no entry, `console.warn` fired.
 *
 * jsdom has no canvas; we mock `lightweight-charts` so the component never
 * touches a real `IChartApi`. The hook is populated from the component's
 * own ref tracking, not from the chart instance, so the mock only needs to
 * stand in for the API surface (`createChart`, `addCandlestickSeries`,
 * `addLineSeries`, `removeSeries`, `remove`, `timeScale`).
 *
 * Strictly co-located with the component under test rather than at the
 * `OhlcvView` level as the plan literally listed — `desktop/tests/views/`
 * is not in jest.config.ts's `roots`, and the rendering claim is owned by
 * `CandlestickChart` regardless of which view composes it. The plan
 * permits "or equivalent" for exactly this kind of layout reconciliation.
 */
import { render } from '@testing-library/react'

import { CandlestickChart } from './CandlestickChart'
import type { Bar } from '../types/sidecar/bar'
import type { OverlayKind } from '../types/events'

// A kind the chart does not draw — the log-and-skip probe.
const UNSUPPORTED = 'unsupported_test_kind' as OverlayKind

// ---------- lightweight-charts mock --------------------------------------- //

interface FakeLineSeries {
  setData: jest.Mock
  applyOptions: jest.Mock
  _opts: { priceScaleId?: string } & Record<string, unknown>
}

interface FakeHistogramSeries {
  setData: jest.Mock
  applyOptions: jest.Mock
  _opts: unknown
}

interface FakeChart {
  // v5: one unified addSeries(SeriesDefinition, opts) (Plan 0095).
  addSeries: jest.Mock
  priceScale: jest.Mock<{ applyOptions: jest.Mock }, [string]>
  removeSeries: jest.Mock<void, [unknown]>
  remove: jest.Mock<void, []>
  applyOptions: jest.Mock<void, [unknown]>
  timeScale: () => {
    fitContent: jest.Mock
    subscribeVisibleLogicalRangeChange: jest.Mock
    unsubscribeVisibleLogicalRangeChange: jest.Mock
  }
  // Plan 0014: the component subscribes to clicks for the bar-click gesture.
  subscribeClick: jest.Mock<void, [unknown]>
  unsubscribeClick: jest.Mock<void, [unknown]>
  // Plan 0047 phase 8: the component subscribes to crosshair moves for the tooltip.
  subscribeCrosshairMove: jest.Mock<void, [unknown]>
  unsubscribeCrosshairMove: jest.Mock<void, [unknown]>
}

let createdLineSeries: FakeLineSeries[] = []
let createdHistogramSeries: FakeHistogramSeries[] = []
let removedLineSeries: FakeLineSeries[] = []
let fakeChart: FakeChart

jest.mock('lightweight-charts', () => ({
  ...jest.requireActual('../tests/chartMockShared').seriesDefs,
  createSeriesMarkers: jest.requireActual('../tests/chartMockShared').createSeriesMarkers,
  ColorType: { Solid: 'solid' },
  LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 },
  createChart: jest.fn(() => fakeChart),
}))

function buildFakeChart(): FakeChart {
  return {
    ...jest.requireActual('../tests/chartMockShared').paneStubs,
    addSeries: jest.requireActual('../tests/chartMockShared').dispatchAddSeries({
      candle: () => ({
        setData: jest.fn(),
        setMarkers: jest.fn(),
        applyOptions: jest.fn(),
        attachPrimitive: jest.fn(),
        detachPrimitive: jest.fn(),
      }),
      line: (opts: unknown) => {
        const s: FakeLineSeries = {
          setData: jest.fn(),
          applyOptions: jest.fn(),
          _opts: (opts ?? {}) as FakeLineSeries['_opts'],
        }
        createdLineSeries.push(s)
        return s
      },
      histogram: (opts: unknown) => {
        const s: FakeHistogramSeries = { setData: jest.fn(), applyOptions: jest.fn(), _opts: opts }
        createdHistogramSeries.push(s)
        return s
      },
    }),
    priceScale: jest.fn((_id: string) => ({ applyOptions: jest.fn() })),
    removeSeries: jest.fn((s: unknown) => {
      removedLineSeries.push(s as FakeLineSeries)
    }),
    remove: jest.fn(),
    applyOptions: jest.fn(),
    timeScale: () => ({
      fitContent: jest.fn(),
      // Plan 0030: the chart subscribes to the visible range for lazy paging.
      subscribeVisibleLogicalRangeChange: jest.fn(),
      unsubscribeVisibleLogicalRangeChange: jest.fn(),
    }),
    subscribeClick: jest.fn(),
    unsubscribeClick: jest.fn(),
    subscribeCrosshairMove: jest.fn(),
    unsubscribeCrosshairMove: jest.fn(),
  }
}

// The defaults drawn with no agent overlays: candles, volume, the SMA 50/200 pair
// and the RSI pane. Agent MA lines join after the pair, before the oscillators.
function kinds(...lines: Array<{ kind: string; period: number }>) {
  return [
    { kind: 'candlestick' },
    { kind: 'volume' },
    { kind: 'sma', period: 50 },
    { kind: 'sma', period: 200 },
    ...lines,
    { kind: 'rsi' },
  ]
}
const BASE_COUNT = kinds().length

beforeEach(() => {
  window.localStorage.clear()
  createdLineSeries = []
  createdHistogramSeries = []
  removedLineSeries = []
  fakeChart = buildFakeChart()
  delete (window as { __test_chart_render__?: unknown }).__test_chart_render__
})

// ---------- fixtures ----------------------------------------------------- //

function bar(eventTs: string, close: number): Bar {
  return {
    symbol: 'AAPL',
    timeframe: '1d',
    event_ts: eventTs,
    open: close,
    high: close,
    low: close,
    close,
    volume: 1000,
    source: 'test',
  }
}

const FIXTURE_BARS: Bar[] = Array.from({ length: 30 }, (_, i) => {
  const d = new Date('2026-04-01T00:00:00+00:00')
  d.setUTCDate(d.getUTCDate() + i)
  return bar(d.toISOString(), 100 + i)
})

// ---------- specs --------------------------------------------------------- //

describe('CandlestickChart — overlays prop (Plan 0007 phase 4.5)', () => {
  it('renders the defaults and no agent line series when no overlays are passed', () => {
    render(<CandlestickChart bars={FIXTURE_BARS} />)
    const hook = window.__test_chart_render__
    expect(hook).toBeDefined()
    expect(hook!.seriesCount).toBe(BASE_COUNT)
    expect(hook!.seriesKinds).toEqual(kinds())
    // The volume histogram; three lines: the MA pair and the RSI pane.
    expect(createdHistogramSeries).toHaveLength(1)
    expect(createdLineSeries).toHaveLength(3)
  })

  it('renders one EMA line series per supported overlay with the period reflected in the hook', () => {
    render(<CandlestickChart bars={FIXTURE_BARS} overlays={[{ kind: 'ema', period: 20 }]} />)
    const hook = window.__test_chart_render__
    expect(hook).toBeDefined()
    expect(hook!.seriesCount).toBe(BASE_COUNT + 1)
    expect(hook!.seriesKinds).toEqual(kinds({ kind: 'ema', period: 20 }))
    expect(createdLineSeries).toHaveLength(4)
    for (const line of createdLineSeries) expect(line.setData).toHaveBeenCalled()
  })

  it('renders two EMA series when the overlays prop contains two different periods', () => {
    render(
      <CandlestickChart
        bars={FIXTURE_BARS}
        overlays={[
          { kind: 'ema', period: 20 },
          { kind: 'ema', period: 50 },
        ]}
      />,
    )
    const hook = window.__test_chart_render__
    expect(hook).toBeDefined()
    expect(hook!.seriesKinds.filter((s) => s.kind === 'ema')).toHaveLength(2)
    expect(hook!.seriesCount).toBe(BASE_COUNT + 2) // base + ema20 + ema50
  })

  it('logs a warning and renders no overlay series when the overlay kind is unregistered', () => {
    const warnSpy = jest.spyOn(console, 'warn').mockImplementation(() => undefined)
    try {
      render(<CandlestickChart bars={FIXTURE_BARS} overlays={[{ kind: UNSUPPORTED }]} />)
      const hook = window.__test_chart_render__
      expect(hook).toBeDefined()
      expect(hook!.seriesCount).toBe(BASE_COUNT) // base volume block only
      expect(hook!.seriesKinds).toEqual(kinds())
      expect(warnSpy).toHaveBeenCalledWith(expect.stringContaining(UNSUPPORTED))
    } finally {
      warnSpy.mockRestore()
    }
  })

  it('renders supported overlays alongside unsupported ones — logs the skip, draws the rest', () => {
    const warnSpy = jest.spyOn(console, 'warn').mockImplementation(() => undefined)
    try {
      render(
        <CandlestickChart
          bars={FIXTURE_BARS}
          overlays={[
            { kind: 'ema', period: 20 },
            { kind: UNSUPPORTED },
            { kind: 'sma', period: 50 },
          ]}
        />,
      )
      const hook = window.__test_chart_render__
      expect(hook).toBeDefined()
      // sma 50 is already drawn by the default pair, so only the ema joins.
      expect(hook!.seriesKinds).toEqual(kinds({ kind: 'ema', period: 20 }))
      expect(warnSpy).toHaveBeenCalledWith(expect.stringContaining(UNSUPPORTED))
    } finally {
      warnSpy.mockRestore()
    }
  })

  it('removes the line series when the overlay is dropped on a re-render', () => {
    const { rerender } = render(
      <CandlestickChart bars={FIXTURE_BARS} overlays={[{ kind: 'ema', period: 20 }]} />,
    )
    expect(window.__test_chart_render__!.seriesCount).toBe(BASE_COUNT + 1)
    // Created after the pair (sma 50, sma 200), before the RSI pane.
    const overlaySeries = createdLineSeries[2]

    rerender(<CandlestickChart bars={FIXTURE_BARS} overlays={[]} />)
    expect(window.__test_chart_render__!.seriesCount).toBe(BASE_COUNT)
    expect(fakeChart.removeSeries).toHaveBeenCalledTimes(1)
    expect(removedLineSeries[0]).toBe(overlaySeries)
  })

  it('draws a bbands overlay as three line series and removes all three when dropped', () => {
    const { rerender } = render(
      <CandlestickChart bars={FIXTURE_BARS} overlays={[{ kind: 'bbands', period: 20 }]} />,
    )
    const hook = window.__test_chart_render__!
    expect(hook.seriesKinds).toEqual([...kinds(), { kind: 'bbands', period: 20 }].sort(rsiLast))
    // The MA pair, the RSI pane, and the upper/middle/lower bands.
    expect(createdLineSeries).toHaveLength(6)

    rerender(<CandlestickChart bars={FIXTURE_BARS} overlays={[]} />)
    expect(window.__test_chart_render__!.seriesKinds).toEqual(kinds())
    expect(fakeChart.removeSeries).toHaveBeenCalledTimes(3)
  })
})

function rsiLast(a: { kind: string }, b: { kind: string }): number {
  return Number(a.kind === 'rsi') - Number(b.kind === 'rsi')
}
