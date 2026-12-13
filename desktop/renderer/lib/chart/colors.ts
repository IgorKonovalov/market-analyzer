/**
 * The chart palette, read off the themed DOM tokens in `styles.css`.
 * lightweight-charts hands colours to canvas APIs that can't resolve `var()`, so
 * every drawn colour is resolved to a concrete string here and re-read on a theme
 * flip. The fallbacks are the light-theme values (jsdom tests load no CSS).
 */
export interface ChartColors {
  text: string
  border: string
  up: string
  down: string
  maFast: string
  maSlow: string
  obv: string
  bullish: string
  bearish: string
  accent: string
}

const TOKENS: Record<keyof ChartColors, [token: string, fallback: string]> = {
  text: ['--color-fg', '#1a1a1a'],
  border: ['--color-border', '#e5e5e5'],
  up: ['--chart-up', '#15803d'],
  down: ['--chart-down', '#b42318'],
  maFast: ['--overlay-ema', '#2563eb'],
  maSlow: ['--overlay-sma', '#f97316'],
  obv: ['--overlay-obv', '#0891b2'],
  bullish: ['--marker-bullish', '#10b981'],
  bearish: ['--marker-bearish', '#f43f5e'],
  accent: ['--marker-clicked', '#2563eb'],
}

export function readChartColors(el: HTMLElement): ChartColors {
  const computed = getComputedStyle(el)
  const colors = {} as ChartColors
  for (const [key, [token, fallback]] of Object.entries(TOKENS)) {
    colors[key as keyof ChartColors] = computed.getPropertyValue(token).trim() || fallback
  }
  return colors
}
