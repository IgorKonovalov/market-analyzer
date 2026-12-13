/**
 * The pure tooltip helpers: read-out text and edge-aware placement.
 */
import type { DrawingSpec, TrendlineSpec } from '../types/events'
import {
  drawingAdvisoryTooltip,
  structureTooltipText,
  tooltipPosition,
  trendlineTooltipText,
} from './tooltip'

describe('trendlineTooltipText (Plan 0067 phase 2)', () => {
  const line = (overrides: Partial<TrendlineSpec>): TrendlineSpec => ({
    points: [
      { ts: '2026-04-13T00:00:00+00:00', price: 100 },
      { ts: '2026-04-15T00:00:00+00:00', price: 104 },
    ],
    style: 'solid',
    ...overrides,
  })

  it('names the pattern and marks a solid line confirmed', () => {
    expect(trendlineTooltipText(line({ pattern: 'rising_wedge', style: 'solid' }))).toBe(
      'Rising wedge — confirmed',
    )
  })

  it('marks a dashed line forming', () => {
    expect(trendlineTooltipText(line({ pattern: 'head_shoulders', style: 'dashed' }))).toBe(
      'Head & shoulders — forming',
    )
  })

  it('falls back to "Trendline" for an unknown/absent pattern', () => {
    expect(trendlineTooltipText(line({ pattern: null, style: 'solid' }))).toBe(
      'Trendline — confirmed',
    )
    expect(trendlineTooltipText(line({ pattern: 'mystery', style: 'dashed' }))).toBe(
      'Trendline — forming',
    )
  })
})

describe('tooltipPosition (edge-aware placement, Plan 0049 phase 13)', () => {
  const CONTAINER = { containerWidth: 600, containerHeight: 400 }
  const SIZE = { width: 200, height: 100 }

  it('places down-right of the crosshair away from the edges', () => {
    const { left, top } = tooltipPosition({ x: 50, y: 40, ...SIZE, ...CONTAINER }, 12)
    expect(left).toBe(62) // x + offset
    expect(top).toBe(52)
  })

  it('flips LEFT near the right edge so it stays on-screen', () => {
    const x = 580 // within the tooltip width of the right edge
    const { left } = tooltipPosition({ x, y: 40, ...SIZE, ...CONTAINER }, 12)
    expect(left).toBe(x - 12 - SIZE.width) // flipped to the left of the crosshair
    expect(left + SIZE.width).toBeLessThanOrEqual(CONTAINER.containerWidth)
  })

  it('flips UP near the bottom edge', () => {
    const y = 390
    const { top } = tooltipPosition({ x: 50, y, ...SIZE, ...CONTAINER }, 12)
    expect(top).toBe(y - 12 - SIZE.height)
    expect(top + SIZE.height).toBeLessThanOrEqual(CONTAINER.containerHeight)
  })

  it('clamps fully inside even when the crosshair hugs the corner', () => {
    const { left, top } = tooltipPosition({ x: 599, y: 399, ...SIZE, ...CONTAINER }, 12)
    expect(left).toBeGreaterThanOrEqual(0)
    expect(top).toBeGreaterThanOrEqual(0)
    expect(left + SIZE.width).toBeLessThanOrEqual(CONTAINER.containerWidth)
    expect(top + SIZE.height).toBeLessThanOrEqual(CONTAINER.containerHeight)
  })
})

describe('structureTooltipText', () => {
  it('spells out the swing and event labels, and passes unknown labels through', () => {
    expect(structureTooltipText('HL')).toBe('Higher low')
    expect(structureTooltipText('CHoCH')).toBe('Change of character')
    expect(structureTooltipText('XX')).toBe('XX')
  })
})

describe('drawingAdvisoryTooltip (Plan 0104 phase 4, ADR-0029/0099)', () => {
  const agentPos = (rationale?: string): DrawingSpec => ({
    kind: 'short_position',
    points: [{ ts: '2026-05-01T00:00:00Z', price: 100 }],
    stop: 110,
    target: 90,
    rationale,
    provenance: 'agent',
    id: 'a1',
  })

  it('returns the Advisory line for an agent position carrying a rationale', () => {
    expect(drawingAdvisoryTooltip(agentPos('lost the range low'))).toBe(
      'Advisory — lost the range low',
    )
  })

  it('is null for an agent position with no (or blank) rationale', () => {
    expect(drawingAdvisoryTooltip(agentPos(undefined))).toBeNull()
    expect(drawingAdvisoryTooltip(agentPos('   '))).toBeNull()
  })

  it('is null for a USER position (a private note, never advisory)', () => {
    expect(drawingAdvisoryTooltip({ ...agentPos('mine'), provenance: 'user' })).toBeNull()
  })

  it('returns the Advisory line for a NON-position agent drawing carrying a rationale', () => {
    // A level/line's rationale is the "why it was placed" hover context.
    const line: DrawingSpec = {
      kind: 'hline',
      points: [{ ts: '2026-05-01T00:00:00Z', price: 100 }],
      rationale: 'resistance',
      provenance: 'agent',
      id: 'l1',
    }
    expect(drawingAdvisoryTooltip(line)).toBe('Advisory — resistance')
  })

  it('is null for a non-position agent drawing with no rationale', () => {
    const line: DrawingSpec = {
      kind: 'hline',
      points: [{ ts: '2026-05-01T00:00:00Z', price: 100 }],
      provenance: 'agent',
      id: 'l2',
    }
    expect(drawingAdvisoryTooltip(line)).toBeNull()
  })
})
