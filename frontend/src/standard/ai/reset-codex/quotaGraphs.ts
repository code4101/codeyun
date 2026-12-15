import { balanceWindowToChart, percentWindowToChart, quotaView } from '../../../lib/lingnet/quota/view.ts'
import type {
  BalancePoint, BalanceWindow, CodexQuotaWindowHistory, QuotaData,
} from '../../../lib/lingnet/quota/types.ts'
import type { LineChartData, LineChartPace } from './chartTypes.ts'
import { assignPaceColors, NEUTRAL_PACE_COLOR } from './chartPaces.ts'
import {
  CODEX_FIVE_HOUR_MINUTES, codexFiveHourPaces, estimateCodexFiveHourShare,
} from './codexPaces.ts'
import { opencodeMonthlyChart } from './opencodePaces.ts'

/** 卡片与灵网供应详情共用同一份图表构建，避免两边窗口或基准线不一致。 */

export const ACTUAL_LINE_COLOR = '#22c55e'

type ChartPaceNote = { label: string; color: string; durationMs: number }
export type ChartNotes = { actual?: string; actualColor: string; paces: ChartPaceNote[]; series: ChartPaceNote[]; resetAt?: string }
export type TooltipLine = { text: string; color?: string }

export function formatClock(value: string | number) {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return String(value)
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getMonth() + 1}/${date.getDate()} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function pacePeriod(minutes?: number) {
  if (!minutes || minutes === 10080) return '每周'
  if (minutes === 43200) return '每月'
  if (minutes === 300) return '5 小时'
  if (minutes % 1440 === 0) return `${minutes / 1440} 天`
  if (minutes % 60 === 0) return `${minutes / 60} 小时`
  return `${minutes} 分钟`
}

export function chartNotes(chart: LineChartData | null): ChartNotes {
  const paces = new Map<string, ChartPaceNote>()
  for (const pace of chart?.paces ?? []) {
    if (!paces.has(pace.label)) paces.set(pace.label, {
      label: pace.label,
      color: pace.color || NEUTRAL_PACE_COLOR,
      durationMs: Date.parse(pace.endAt) - Date.parse(pace.startAt),
    })
  }
  const series = (chart?.series ?? []).map(line => ({
    label: line.label,
    color: line.color,
    durationMs: 0,
  }))
  return { actual: chart?.actualLabel, actualColor: ACTUAL_LINE_COLOR,
    paces: [...paces.values()].sort((left, right) => right.durationMs - left.durationMs),
    series,
    resetAt: chart?.resetAt }
}

export function notesLines(notes: ChartNotes, resetAt?: string): TooltipLine[] {
  // Colored series identity lives in the external reading labels, so the
  // hover tooltip only carries the reset moment.
  const reset = resetAt || notes.resetAt
  return reset ? [{ text: `重置 ${formatClock(reset)}` }] : []
}

/** Window readings take only their reference-line color; the green actual
 *  consumption line is never a window legend color. */
export function windowPaceColor(label: string | undefined, notes: ChartNotes) {
  const key = label?.trim()
  if (!key) return undefined
  return notes.paces.find(pace => pace.label.startsWith(key))?.color
    ?? notes.series.find(line => line.label.startsWith(key))?.color
}

function pricePeriodLines(chart: LineChartData, label: string): LineChartData {
  return { ...chart, actualLabel: '实际额度',
    paces: chart.paces?.map(pace => ({ ...pace, label })) }
}

type CodexGraphValue = {
  general_window?: CodexQuotaWindowHistory | null
  window_histories?: Record<string, CodexQuotaWindowHistory>
}

function codexWindowMinutes(key: string) {
  const minutes = Number(key.slice(key.lastIndexOf(':') + 1))
  return Number.isFinite(minutes) ? minutes : 0
}

function codexWindowEntries(value?: CodexGraphValue | null): [string, CodexQuotaWindowHistory][] {
  const entries = new Map<string, CodexQuotaWindowHistory>()
  for (const [key, history] of Object.entries(value?.window_histories ?? {})) {
    if (history) entries.set(key, history)
  }
  const general = value?.general_window
  if (general) {
    const key = `codex:${general.period_minutes || 10080}`
    if (!entries.has(key)) entries.set(key, general)
  }
  return [...entries].sort((left, right) =>
    codexWindowMinutes(left[0]) - codexWindowMinutes(right[0]))
}

/** The longest window is the shared reference, just like OpenCode Go's monthly
 *  line. Shorter Codex windows stay on their own chart when selected directly;
 *  on the shared chart their capacity is projected from measured history. */
export function defaultCodexWindowKey(value?: CodexGraphValue | null): string | null {
  const entries = codexWindowEntries(value)
  const weekly = entries.find(([key]) => codexWindowMinutes(key) === 10080)
  return (weekly ?? entries[entries.length - 1])?.[0] ?? null
}

export function resolveCodexWindowKey(
  value: CodexGraphValue | null | undefined,
  requested?: string | null,
): string | null {
  const entries = codexWindowEntries(value)
  if (requested && entries.some(([key]) => key === requested)) return requested
  return defaultCodexWindowKey(value)
}

export function buildCodexGraph(
  value?: CodexGraphValue | null,
  windowKey?: string | null,
): LineChartData | null {
  const key = resolveCodexWindowKey(value, windowKey)
  const entries = codexWindowEntries(value)
  const colors = assignPaceColors(entries.map(([entryKey, entry]) => ({
    key: entryKey,
    minutes: entry.period_minutes || codexWindowMinutes(entryKey),
  })))
  const history = entries.find(([entryKey]) => entryKey === key)?.[1] ?? value?.general_window
  const chart = percentWindowToChart(history)
  if (!chart) return null
  const minutes = history?.period_minutes || codexWindowMinutes(key ?? '')
  const label = pacePeriod(minutes)
  const color = colors.get(key ?? '') ?? NEUTRAL_PACE_COLOR
  const referencePaces: LineChartPace[] = (chart.paces ?? []).map(pace => ({
    ...pace,
    color,
    group: key ?? undefined,
    label: `${label}匀速消耗基准`,
  }))
  const groupKey = (key ?? '').slice(0, Math.max(0, (key ?? '').lastIndexOf(':')))
  const groupEntries = entries.filter(([entryKey]) =>
    entryKey.slice(0, Math.max(0, entryKey.lastIndexOf(':'))) === groupKey)
  const isLongestWindow = minutes >= Math.max(0, ...groupEntries.map(([entryKey, entry]) =>
    entry.period_minutes || codexWindowMinutes(entryKey)))
  const fiveHour = groupEntries.find(([entryKey, entry]) =>
    (entry.period_minutes || codexWindowMinutes(entryKey)) === CODEX_FIVE_HOUR_MINUTES
    && entryKey !== key)
  const estimatedPaces = isLongestWindow && fiveHour
    ? codexFiveHourPaces({
        fiveHour: fiveHour[1],
        reference: history,
        sharePercent: estimateCodexFiveHourShare(fiveHour[1], history),
        label: pacePeriod(fiveHour[1].period_minutes || CODEX_FIVE_HOUR_MINUTES),
        referenceLabel: label,
        group: fiveHour[0],
        color: colors.get(fiveHour[0]) ?? NEUTRAL_PACE_COLOR,
      })
    : []
  return {
    ...chart,
    actualLabel: `${label}余额`,
    max: 100,
    paces: [...estimatedPaces, ...referencePaces],
  }
}

export function buildOpenAiGraph(value?: QuotaData | null): LineChartData | null {
  if (!value) return null
  const chart = quotaView({ resource: 'openai', provider: 'openai', label: 'OpenAI API', data: value }).chart
  return chart ? pricePeriodLines(chart, '每月匀速消耗基准') : null
}

export function buildOpenCodeGraph(value?: Parameters<typeof opencodeMonthlyChart>[0]) {
  return opencodeMonthlyChart(value)
}

export function buildDeepSeekGraph(value?: { total_window?: BalanceWindow | null } | null): LineChartData | null {
  return balanceWindowToChart(value?.total_window)
}

export function buildOriginGraph(value?: {
  weekly_window?: (BalanceWindow & { previous_points?: BalancePoint[] }) | null
  weekly_allowance?: number
} | null): LineChartData | null {
  const window = value?.weekly_window
  const allowance = value?.weekly_allowance
  const chart = balanceWindowToChart(window)
  if (!chart || !window || allowance == null || allowance <= 0) return null
  const start = Date.parse(window.window_start)
  const end = Date.parse(window.window_end)
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return null
  // 与 Codex 通用额度图一致：两周匀速基准，右侧多留一天，坐标向外取整。
  const week = 7 * 24 * 60 * 60 * 1000
  const day = 24 * 60 * 60 * 1000
  const weeklyPaces: LineChartPace[] = [0, 1].map(index => {
    const paceStart = start - week + index * week
    return { startAt: new Date(paceStart).toISOString(),
      endAt: new Date(paceStart + week).toISOString(),
      startValue: allowance, endValue: 0, label: '每周匀速消耗基准',
      color: NEUTRAL_PACE_COLOR }
  })
  const previous = window.previous_points ?? []
  const points = [
    ...previous,
    ...(previous.length && window.points.length ? [{ at: window.window_start, value: null }] : []),
    ...window.points,
  ]
  return {
    ...chart, windowStart: new Date(start - week).toISOString(),
    points,
    windowEnd: new Date(end + day).toISOString(), actualLabel: '理论预算',
    unit: '$', max: Math.max(allowance, ...points.map(point => point.value ?? 0)),
    resetAt: window.window_end,
    paces: weeklyPaces,
  }
}
