import { formatChineseCompactNumber } from './numberFormat.ts'

/** Dollar text for quota headers.
 *
 * The sign always precedes the currency symbol, and a negative measured
 * balance keeps cents so it never looks like a sentinel integer. Non-negative
 * values keep the compact whole-dollar convention used across the page.
 */
export function formatUsd(value: number) {
  if (!Number.isFinite(value)) return '—'
  if (value < 0) return `-$${Math.abs(value).toFixed(2)}`
  return `$${formatChineseCompactNumber(Math.trunc(value))}`
}
