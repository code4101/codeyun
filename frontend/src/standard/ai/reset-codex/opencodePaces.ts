import type { LineChartPace } from './chartTypes.ts'

// All lines share the original monthly percentage axis. OpenCode Go defines
// the 5-hour cap as 20% of the monthly cap and the weekly cap as 50%:
// https://opencode.ai/docs/console/go/#usage-limits
const WINDOWS: Record<string, { label: string; color: string; capacity: number; hours: number }> = {
  rolling: { label: '5 小时', color: '#0891b2', capacity: 20, hours: 5 },
  weekly: { label: '每周', color: '#d97706', capacity: 50, hours: 7 * 24 },
}

/** Fixed full-cycle reference, exactly like the monthly 100 -> 0 baseline.
 * Measurements never change its origin, capacity or slope. */
export function opencodeBaselinePace(id: string, history: {
  reset_at?: string
  periods?: { start_at: string; reset_at: string }[]
}): LineChartPace | null {
  const meta = WINDOWS[id]
  if (!meta) return null
  const resetAt = history.reset_at || history.periods?.[0]?.reset_at || ''
  const reset = Date.parse(resetAt)
  if (!Number.isFinite(reset)) return null
  const startAt = new Date(reset - meta.hours * 3_600_000).toISOString()
  return {
    startAt, endAt: resetAt, startValue: meta.capacity,
    endValue: 0, label: meta.label, color: meta.color, group: id,
  }
}
