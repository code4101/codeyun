import type { LineChartData } from './chartTypes'

/** Visibility is scoped per card so equal labels in unrelated charts stay independent. */
export function paceVisibilityKey(card: string, label: string) {
  return `${card}\u0000${label.trim()}`
}

export function togglePaceVisibility(hidden: ReadonlySet<string>, card: string, label: string) {
  const key = paceVisibilityKey(card, label)
  const next = new Set(hidden)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  return next
}

/** Window labels are prefixes of their chart pace labels, e.g. `5 小时` and
 *  `5 小时匀速消耗基准（占月 20%）`. Hiding a window removes both its dashed
 *  reference and the horizontal floor built from it. */
export function withoutHiddenWindowPaces(data: LineChartData | null,
  hiddenLabels: ReadonlySet<string>): LineChartData | null {
  if (!data?.paces?.length || hiddenLabels.size === 0) return data
  const labels = [...hiddenLabels].map(label => label.trim()).filter(Boolean)
  if (!labels.length) return data
  const paces = data.paces.filter(pace => !labels.some(label =>
    pace.label.startsWith(label) && pace.showFloor))
  return paces.length === data.paces.length ? data : { ...data, paces }
}

export function hiddenWindowLabels(hidden: ReadonlySet<string>, card: string) {
  const prefix = `${card}\u0000`
  return new Set([...hidden].filter(key => key.startsWith(prefix)).map(key => key.slice(prefix.length)))
}
