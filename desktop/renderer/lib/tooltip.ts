/**
 * Hover tooltip content and placement. Pure: every input is already in the
 * renderer (the drawn markers, primitives' hit-tests, the MA series values), so
 * hovering never calls the sidecar.
 */
import type { Divergence, DrawingSpec, TrendlineSpec } from '../types/events'
import { divergenceLabel } from './divergences'
import { patternDisplayName, trendlineStateLabel } from './trendlines'

export interface OverlayReading {
  label: string
  value: number
}

export interface TooltipContent {
  /** One read-out per hovered thing: a trendline, divergence, structure marker,
   * agent advisory or annotation marker. */
  lines: string[]
  /** MA values at the hovered bar. */
  readings: OverlayReading[]
}

const STRUCTURE_NAMES: Record<string, string> = {
  HH: 'Higher high',
  HL: 'Higher low',
  LH: 'Lower high',
  LL: 'Lower low',
  BOS: 'Break of structure',
  CHoCH: 'Change of character',
}

export function structureTooltipText(label: string): string {
  return STRUCTURE_NAMES[label] ?? label
}

/** Pattern name + state, e.g. "Rising wedge — confirmed" (dashed = forming). */
export function trendlineTooltipText(spec: TrendlineSpec): string {
  return `${patternDisplayName(spec.pattern)} — ${trendlineStateLabel(spec.style)}`
}

export function divergenceTooltipText(divergence: Divergence): string {
  return `${divergenceLabel(divergence.kind)} (${divergence.oscillator})`
}

/** `Advisory — <rationale>` for an agent drawing that carries a rationale; null
 * for user drawings and rationale-less ones. */
export function drawingAdvisoryTooltip(spec: DrawingSpec): string | null {
  if (spec.provenance !== 'agent') return null
  const rationale = spec.rationale?.trim()
  return rationale ? `Advisory — ${rationale}` : null
}

const TOOLTIP_OFFSET = 12

export interface TooltipBox {
  x: number
  y: number
  width: number
  height: number
  containerWidth: number
  containerHeight: number
}

/** Down-right of the crosshair, flipped left / up when that would overflow the
 * container, then clamped inside it. */
export function tooltipPosition(
  box: TooltipBox,
  offset = TOOLTIP_OFFSET,
): { left: number; top: number } {
  const { x, y, width, height, containerWidth, containerHeight } = box
  let left = x + offset + width > containerWidth ? x - offset - width : x + offset
  let top = y + offset + height > containerHeight ? y - offset - height : y + offset
  left = Math.min(Math.max(left, 0), Math.max(0, containerWidth - width))
  top = Math.min(Math.max(top, 0), Math.max(0, containerHeight - height))
  return { left, top }
}
