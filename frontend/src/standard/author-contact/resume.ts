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

/** Extra whitespace after the content row; adjacent dates stay readable while years compress. */
function resumeDateGap(from: number, to: number): number {
  const days = Math.abs(to - from) / 86_400_000
  return Math.round(8 + 16 * Math.log2(1 + days / 30))
}

/**
 * Both lanes share calendar rows. Overlapping entries on one side use separate
 * columns only within their overlap group, so long ranges never cover a point.
 */
export function buildResumeTimeline(lanes: ResumeLane[], order: ResumeOrder = 'asc') {
  const direction = order === 'asc' ? 1 : -1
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
  const calendar = [...dates].sort((a, b) => direction * (a - b))
  const calendarIndex = new Map(calendar.map((date, index) => [date, index]))
  const items = groups.flatMap(({ lane, entries }) => {
    const ordered = entries.map(({ entry, start, end }) => {
      const startRow = calendarIndex.get(start)!
      const endRow = calendarIndex.get(end)!
      return {
        entry, lane, start, duration: end - start, top: Math.min(startRow, endRow), bottom: Math.max(startRow, endRow),
        firstDate: startRow <= endRow ? entry.startDate : entry.endDate,
        lastDate: entry.startDate === entry.endDate ? null : startRow <= endRow ? entry.endDate : entry.startDate,
        rangeSpace: Math.max(0, resumeDateGap(start, end) - 20),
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
    gaps: calendar.map((date, i) => i + 1 < calendar.length ? resumeDateGap(date, calendar[i + 1]!) : 0),
  }
}
