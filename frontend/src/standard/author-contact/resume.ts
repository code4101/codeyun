export interface ResumeEntry {
  id: string
  startDate: string
  endDate?: string
  title: string
  paragraphs: string[]
}

/** A missing month or day uses the first of the period for plotting only. */
export function resumeDateCoordinate(date: string): number {
  const [year, month = 1, day = 1] = date.split('/').map(Number)
  return Date.UTC(year!, month - 1, day)
}

export function resumeDateLabel({ startDate, endDate }: ResumeEntry): string {
  return endDate ? `${detailDate(startDate)} — ${detailDate(endDate)}` : detailDate(startDate)
}

function detailDate(date: string): string {
  const [year, month = '??', day = '??'] = date.split('/')
  return `${year}/${month}/${day}`
}

export function resumeAxisDateLabel(date: string): string {
  return date.split('/').slice(0, 2).join('/')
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
  })).sort((a, b) => direction * (a.start - b.start)))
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
  return {
    rows: rows.map(row => {
      const groups = new Map<string, typeof row.labels>()
      for (const label of row.labels) {
        const group = groups.get(label.text) ?? []
        group.push(label)
        groups.set(label.text, group)
      }
      // Compare the source date, not its month label or plotting coordinate.
      const shared = [...groups].filter(([, labels]) => new Set(labels.map(label => label.item.lane)).size > 1)
      const sharedDates = new Set(shared.map(([text]) => text))
      return {
        ...row,
        labels: row.labels.filter(label => !sharedDates.has(label.text)),
        shared: shared.map(([text, labels]) => ({ text, labels })),
      }
    }),
    ranges,
  }
}
