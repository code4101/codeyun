export interface ResumeEntry {
  id: string
  startDate: string
  endDate?: string
  title: string
  context: string
  paragraphs: string[]
  highlights?: string[]
  tags: string[]
}

/** A missing month or day uses the first of the period for plotting only. */
export function resumeDateCoordinate(date: string): number {
  const [year, month = 1, day = 1] = date.split('/').map(Number)
  return Date.UTC(year!, month - 1, day)
}

export function resumeDateLabel({ startDate, endDate }: ResumeEntry): string {
  return endDate ? `${startDate} — ${endDate}` : startDate
}

export interface ResumeLane {
  key: 'experience' | 'thought'
  label: string
  entries: ResumeEntry[]
}

export type ResumeOrder = 'asc' | 'desc'

/** One row per calendar date, including range ends with no card of their own. */
export function buildResumeTimeline(lanes: ResumeLane[], order: ResumeOrder = 'asc') {
  const direction = order === 'asc' ? 1 : -1
  const entries = lanes.flatMap(lane => lane.entries.map(entry => ({
    lane: lane.key,
    entry,
    start: resumeDateCoordinate(entry.startDate),
    end: entry.endDate ? resumeDateCoordinate(entry.endDate) : undefined,
  })).sort((a, b) => direction * (a.start - b.start)).map((item, index) => ({ ...item, index })))
  const dates = new Map<number, {
    date: number
    starts: typeof entries
    labels: { item: typeof entries[number]; text: string; endpoint: 'start' | 'end' }[]
  }>()
  function rowAt(date: number) {
    const row = dates.get(date) ?? { date, starts: [], labels: [] }
    dates.set(date, row)
    return row
  }
  for (const item of entries) {
    const row = rowAt(item.start)
    row.starts.push(item)
    row.labels.push({ item, text: item.entry.startDate, endpoint: 'start' })
    if (item.end !== undefined && item.entry.endDate && item.end !== item.start) {
      rowAt(item.end).labels.push({ item, text: item.entry.endDate, endpoint: 'end' })
    }
  }
  const rows = [...dates.values()].sort((a, b) => direction * (a.date - b.date))
  const rowIndex = new Map(rows.map((row, index) => [row.date, index + 1]))
  const ranges = entries.flatMap(item => {
    const start = rowIndex.get(item.start)
    const end = item.end === undefined ? undefined : rowIndex.get(item.end)
    if (start === undefined || end === undefined || start === end) return []
    return [{ item, top: Math.min(start, end), bottom: Math.max(start, end) }]
  })
  return { rows, ranges }
}
