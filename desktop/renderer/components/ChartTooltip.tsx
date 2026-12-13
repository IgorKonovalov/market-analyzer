/**
 * Floating hover tooltip for the chart: renders the content the chart computed
 * from the crosshair, placed edge-aware so it never overflows the chart area.
 */
import { useLayoutEffect, useRef, useState } from 'react'

import { type TooltipContent, tooltipPosition } from '../lib/tooltip'
import styles from './ChartTooltip.module.css'

export interface ChartTooltipProps {
  content: TooltipContent
  x: number
  y: number
  containerWidth: number
  containerHeight: number
}

export function ChartTooltip({
  content,
  x,
  y,
  containerWidth,
  containerHeight,
}: ChartTooltipProps): JSX.Element {
  const ref = useRef<HTMLDivElement>(null)
  // Measured after render so placement can flip near an edge.
  const [size, setSize] = useState({ width: 0, height: 0 })
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const { offsetWidth, offsetHeight } = el
    setSize((prev) =>
      prev.width === offsetWidth && prev.height === offsetHeight
        ? prev
        : { width: offsetWidth, height: offsetHeight },
    )
  }, [content, x, y])

  const { left, top } = tooltipPosition({ x, y, ...size, containerWidth, containerHeight })

  return (
    <div
      ref={ref}
      className={styles.tooltip}
      data-testid="chart-tooltip"
      role="tooltip"
      style={{ left, top }}
    >
      {content.lines.map((line, i) => (
        <div key={i} className={styles.line} data-testid="tooltip-line">
          {line}
        </div>
      ))}
      {content.readings.map((reading) => (
        <div key={reading.label} className={styles.overlay} data-testid="tooltip-overlay">
          <span>{reading.label}</span>
          <span className={styles.overlayValue}>{reading.value.toFixed(2)}</span>
        </div>
      ))}
    </div>
  )
}
