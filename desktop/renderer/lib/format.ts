/**
 * Display formatters. Fixed `en-US` so output never depends on the host locale.
 */

/** Thousands-separated number; `—` for null or non-finite. */
export function formatNum(value: number | null | undefined, maxDigits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  return value.toLocaleString('en-US', { maximumFractionDigits: maxDigits })
}

/** A value already in percent, e.g. `1.25` → `1.25%`. */
export function formatPercent(value: number | null | undefined, maxDigits = 2): string {
  const n = formatNum(value, maxDigits)
  return n === '—' ? n : `${n}%`
}

/** `YYYY-MM-DD HH:mm` straight off the ISO string, so it renders in UTC rather than
 * the user's timezone. */
export function formatDateTime(iso: string): string {
  return `${iso.slice(0, 10)} ${iso.slice(11, 16)}`
}
