import type { LineChartPace } from './chartTypes.ts'

// All lines share the original monthly percentage axis. OpenCode Go defines
// the 5-hour cap as 20% of the monthly cap and the weekly cap as 50%:
// https://opencode.ai/docs/console/go/#usage-limits
const WINDOWS: Record<string, { label: string; color: string; monthlyShare: number }> = {
  rolling: { label: '5 小时', color: '#0891b2', monthlyShare: 0.2 },
  weekly: { label: '每周', color: '#d97706', monthlyShare: 0.5 },
}

export function opencodeRemainingPace(id: string, history: {
  points?: { at: string; remaining_percent: number | null }[]
  reset_at?: string
  periods?: { reset_at: string }[]
}): LineChartPace | null {
  const meta = WINDOWS[id]
  if (!meta) return null
  const latest = [...(history.points ?? [])]
    .filter((point): point is { at: string; remaining_percent: number } => (
      Number.isFinite(Date.parse(point.at)) && Number.isFinite(point.remaining_percent)
    ))
    .sort((a, b) => Date.parse(a.at) - Date.parse(b.at)).slice(-1)[0]
  const resetAt = history.reset_at || history.periods?.[0]?.reset_at || ''
  if (!latest || !Number.isFinite(Date.parse(resetAt)) || Date.parse(latest.at) >= Date.parse(resetAt)) return null
  return {
    startAt: latest.at, endAt: resetAt,
    startValue: Math.max(0, Math.min(100, latest.remaining_percent)) * meta.monthlyShare,
    endValue: 0, label: meta.label, color: meta.color, group: id,
  }
}
