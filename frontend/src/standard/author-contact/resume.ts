export interface ResumeEntry {
  id: string
  startDate: string
  endDate: string
  title: string
  paragraphs: string[]
}

/** A missing month or day uses the first of the period for plotting only. */
export function resumeDateCoordinate(date: string): number {
  const [year, month = 1, day = 1] = date.split('/').map(Number)
  return Date.UTC(year!, month - 1, day)
}

function endCoordinate(entry: ResumeEntry, start: number): number {
  const end = resumeDateCoordinate(entry.endDate)
  if (end >= start) return end
  // An imprecise end can be in the same month/year as the precise start.
  const [year, month = 12] = entry.endDate.split('/').map(Number)
  return Date.UTC(year!, month, 0)
}

export interface ResumeLane {
  key: 'experience' | 'thought'
  label: string
  entries: ResumeEntry[]
}

export type ResumeOrder = 'asc' | 'desc'

export const RESUME_NODE_MIN_HEIGHT = 10
export const RESUME_NODE_MAX_HEIGHT = 48

/** Extra whitespace after the content row; adjacent dates stay readable while years compress. */
function resumeDateGap(from: number, to: number): number {
  const days = Math.abs(to - from) / 86_400_000
  return Math.round(8 + 16 * Math.log2(1 + days / 30))
}

export interface ResumeTimeAxis {
  readonly dates: readonly number[]
  readonly gaps: readonly number[]
  readonly positions: readonly number[]
  at(date: number): number
}

/**
 * 与分支拓扑同一套全局分段局部对数时间模型：合并全部日期，相邻 Δt 各自
 * 按对数压缩后累加，所以同一时刻在两条泳道得到同一个纵坐标。
 */
export function buildResumeTimeAxis(dates: Iterable<number>, order: ResumeOrder = 'asc'): ResumeTimeAxis {
  const direction = order === 'asc' ? 1 : -1
  const sorted = [...new Set(dates)].sort((a, b) => direction * (a - b))
  const gaps = sorted.map((date, index) => index + 1 < sorted.length ? resumeDateGap(date, sorted[index + 1]!) : 0)
  const positions: number[] = []
  let cursor = 0
  for (const gap of gaps) {
    positions.push(cursor)
    cursor += gap
  }
  const byDate = new Map(sorted.map((date, index) => [date, positions[index]!]))
  return { dates: sorted, gaps, positions, at: date => byDate.get(date) ?? positions[positions.length - 1] ?? 0 }
}

function resumeNodeHeight(start: number, end: number) {
  if (!(end > start)) return RESUME_NODE_MIN_HEIGHT
  return Math.min(RESUME_NODE_MAX_HEIGHT, Math.max(RESUME_NODE_MIN_HEIGHT, resumeDateGap(start, end)))
}

/**
 * Both lanes share calendar rows. Overlapping entries on one side use separate
 * columns only within their overlap group, so long ranges never cover a point.
 */
export function buildResumeTimeline(lanes: ResumeLane[], order: ResumeOrder = 'asc') {
  const dates = new Set<number>()
  const groups = lanes.map(lane => ({
    lane: lane.key,
    entries: lane.entries.map(entry => {
      const start = resumeDateCoordinate(entry.startDate)
      const end = endCoordinate(entry, start)
      dates.add(start)
      dates.add(end)
      return { entry, start, end }
    }),
  }))
  const axis = buildResumeTimeAxis(dates, order)
  const calendarIndex = new Map(axis.dates.map((date, index) => [date, index]))
  const items = groups.flatMap(({ lane, entries }) => {
    const ordered = entries.map(({ entry, start, end }) => {
      const startRow = calendarIndex.get(start)!
      const endRow = calendarIndex.get(end)!
      return {
        entry, lane, start, duration: end - start, top: Math.min(startRow, endRow), bottom: Math.max(startRow, endRow),
        firstDate: startRow <= endRow ? entry.startDate : entry.endDate,
        lastDate: entry.startDate === entry.endDate ? null : startRow <= endRow ? entry.endDate : entry.startDate,
        rangeSpace: Math.max(0, resumeDateGap(start, end) - 20),
        barHeight: resumeNodeHeight(start, end),
        slot: 0, slots: 1,
      }
    }).sort((a, b) => a.top - b.top || b.bottom - a.bottom)
    let groupStart = 0
    let groupEnd = -1
    function finishGroup(until: number) {
      const priority = ordered.slice(groupStart, until).sort((a, b) =>
        b.duration - a.duration || a.start - b.start || a.entry.id.localeCompare(b.entry.id))
      let slots = 1
      for (const [index, item] of priority.entries()) {
        // Every higher-priority interval it touches must be closer to the axis.
        // Disjoint intervals may reuse a slot even within the same group.
        for (let i = 0; i < index; i++) {
          const previous = priority[i]!
          if (previous.top <= item.bottom && item.top <= previous.bottom) {
            item.slot = Math.max(item.slot, previous.slot + 1)
          }
        }
        slots = Math.max(slots, item.slot + 1)
      }
      for (const item of priority) item.slots = slots
      groupStart = until
      groupEnd = -1
    }
    ordered.forEach((item, index) => {
      if (item.top > groupEnd) finishGroup(index)
      groupEnd = Math.max(groupEnd, item.bottom)
    })
    finishGroup(ordered.length)
    return ordered
  })
  return {
    items: items.sort((a, b) => a.top - b.top || a.slot - b.slot),
    gaps: axis.gaps,
    axis,
  }
}
