import type { CodexQuotaPoint, CodexQuotaWindowHistory } from '../../../lib/lingnet/quota/types.ts'
import type { LineChartPace } from '../../../lib/lingnet/quota/chartTypes.ts'
import { percentWindowToChart } from '../../../lib/lingnet/quota/view.ts'

export const CODEX_FIVE_HOUR_MINUTES = 300
export const DEFAULT_CODEX_FIVE_HOUR_SHARE = 20

interface Cycle {
  startAt: string
  endAt: string
}

interface IntervalUsage {
  used: number
}

function cycleRange(cycle: { start_at?: string; reset_at?: string }): [number, number] | null {
  const start = Date.parse(cycle.start_at ?? '')
  const end = Date.parse(cycle.reset_at ?? '')
  return Number.isFinite(start) && Number.isFinite(end) && end > start ? [start, end] : null
}

function historyCycles(history: CodexQuotaWindowHistory | null | undefined) {
  return (history?.periods ?? []).flatMap(period => {
    const range = cycleRange(period)
    return range ? [{ period, range }] : []
  })
}

/** Usage inside one measured cycle. Boundary reset markers are ignored, while
 *  a reset or upward jump inside the interval invalidates the sample. */
function intervalUsage(
  points: CodexQuotaPoint[] | null | undefined,
  start: number,
  end: number,
): IntervalUsage | null {
  const values = new Map<number, number>()
  for (const point of points ?? []) {
    const time = Date.parse(point.at)
    if (!Number.isFinite(time) || time < start || time >= end) continue
    if (point.remaining_percent == null) {
      if (time > start) return null
      continue
    }
    values.set(time, Math.max(0, Math.min(100, point.remaining_percent)))
  }
  const readings = [...values.entries()].sort((left, right) => left[0] - right[0])
  if (readings.length < 2) return null
  for (let index = 1; index < readings.length; index += 1) {
    if (readings[index]![1] > readings[index - 1]![1]) return null
  }
  return { used: readings[0]![1] - readings[readings.length - 1]![1] }
}

function collectShares(
  fiveHour: CodexQuotaWindowHistory,
  reference: CodexQuotaWindowHistory,
  minimumFiveHourUsage: number,
) {
  const shares: number[] = []
  for (const { range } of historyCycles(fiveHour)) {
    const five = intervalUsage(fiveHour.points, range[0], range[1])
    const total = intervalUsage(reference.points, range[0], range[1])
    if (!five || !total || five.used < minimumFiveHourUsage || total.used <= 0) continue
    const share = total.used / five.used
    if (Number.isFinite(share) && share >= 0.01 && share <= 1) shares.push(share)
  }
  return shares
}

function median(values: number[]) {
  const sorted = [...values].sort((left, right) => left - right)
  const middle = Math.floor(sorted.length / 2)
  return sorted.length % 2 === 1
    ? sorted[middle]!
    : (sorted[middle - 1]! + sorted[middle]!) / 2
}

/**
 * Estimate the 5-hour allowance as a percentage of the longest reference quota.
 *
 * During a 5-hour cycle the same tokens reduce both counters, so the ratio of
 * their percentage drops equals the ratio of their capacities:
 * `reference drop / 5-hour drop = 5-hour quota / reference quota`.
 * Median across valid cycles rejects one-off sampling noise; the result is
 * rounded to a whole percentage for display. Invalid or insufficient history
 * falls back to a conservative 20% estimate instead of hiding the reference.
 */
export function estimateCodexFiveHourShare(
  fiveHour: CodexQuotaWindowHistory | null | undefined,
  reference: CodexQuotaWindowHistory | null | undefined,
): number {
  if (!fiveHour || !reference) return DEFAULT_CODEX_FIVE_HOUR_SHARE
  let shares = collectShares(fiveHour, reference, 10)
  if (!shares.length) shares = collectShares(fiveHour, reference, 1)
  if (!shares.length) return DEFAULT_CODEX_FIVE_HOUR_SHARE
  return Math.max(1, Math.min(100, Math.round(median(shares) * 100)))
}

function currentCycle(history: CodexQuotaWindowHistory | null | undefined): Cycle | null {
  if (!history) return null
  const last = history.periods?.[history.periods.length - 1]
  if (last?.start_at && last.reset_at && Date.parse(last.reset_at) > Date.parse(last.start_at)) {
    return { startAt: last.start_at, endAt: last.reset_at }
  }
  const end = Date.parse(history.reset_at ?? '')
  if (Number.isFinite(end) && history.period_minutes > 0) {
    return { startAt: new Date(end - history.period_minutes * 60_000).toISOString(),
      endAt: history.reset_at }
  }
  return null
}

/** Split readings at reset breaks, keeping the last value at a duplicated
 *  boundary timestamp so a new cycle starts from its restored reading. */
function measuredSegments(points: CodexQuotaPoint[] | null | undefined): [number, number][][] {
  const segments: [number, number][][] = []
  let current: [number, number][] = []
  const flush = () => {
    if (current.length) segments.push(current)
    current = []
  }
  for (const point of points ?? []) {
    const time = Date.parse(point.at)
    if (!Number.isFinite(time)) continue
    if (point.remaining_percent == null) {
      flush()
      continue
    }
    const value = Math.max(0, Math.min(100, point.remaining_percent))
    const previous = current[current.length - 1]
    if (previous && previous[0] === time) current[current.length - 1] = [time, value]
    else current.push([time, value])
  }
  flush()
  return segments
}

function valueAt(segments: [number, number][][], at: string) {
  const time = Date.parse(at)
  if (!Number.isFinite(time) || !segments.length) return null
  let segment = segments[0]!
  for (const candidate of segments) {
    if (candidate[0]![0] <= time) segment = candidate
    else break
  }
  if (time <= segment[0]![0]) return segment[0]![1]
  const last = segment[segment.length - 1]!
  if (time >= last[0]) return last[1]
  for (let index = 1; index < segment.length; index += 1) {
    const right = segment[index]!
    if (right[0] < time) continue
    const left = segment[index - 1]!
    const width = right[0] - left[0]
    return width > 0 ? left[1] + (right[1] - left[1]) * (time - left[0]) / width : right[1]
  }
  return last[1]
}

function round(value: number) {
  return Math.round(value * 100) / 100
}

export interface CodexFiveHourPaceOptions {
  fiveHour?: CodexQuotaWindowHistory | null
  reference?: CodexQuotaWindowHistory | null
  sharePercent: number
  label: string
  referenceLabel: string
  group: string
  color?: string
}

/** Project the current 5-hour cycle onto the shared reference axis: start on
 *  the measured reference line, then fall by the estimated 5-hour share. */
export function codexFiveHourPaces(options: CodexFiveHourPaceOptions): LineChartPace[] {
  const cycle = currentCycle(options.fiveHour)
  if (!cycle) return []
  const reference = options.reference
  const chart = percentWindowToChart(reference)
  if (!chart) return []
  const anchor = valueAt(measuredSegments(reference?.points), cycle.startAt)
  if (anchor == null) return []
  const startValue = round(anchor)
  const endValue = round(Math.max(0, startValue - options.sharePercent))
  return [{
    startAt: cycle.startAt,
    endAt: cycle.endAt,
    startValue,
    endValue,
    label: `${options.label}匀速消耗基准（约占${options.referenceLabel} ${options.sharePercent}%）`,
    group: options.group,
    color: options.color,
    showFloor: true,
  }]
}
