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
        entry, lane, top: Math.min(startRow, endRow), bottom: Math.max(startRow, endRow),
        firstDate: startRow <= endRow ? entry.startDate : entry.endDate,
        lastDate: entry.startDate === entry.endDate ? null : startRow <= endRow ? entry.endDate : entry.startDate,
        rangeSpace: Math.max(0, resumeDateGap(start, end) - 20),
        slot: 0, slots: 1,
      }
    }).sort((a, b) => a.top - b.top || b.bottom - a.bottom)
    let groupStart = 0
    let slotEnds: number[] = []
    function finishGroup(until: number) {
      for (let i = groupStart; i < until; i++) {
        const item = ordered[i]!
        item.slots = slotEnds.length
        // The first available track is reused. Put long enclosing intervals
        // on the outside, leaving the inner tracks closer to the main axis.
        item.slot = item.slots - 1 - item.slot
      }
      groupStart = until
      slotEnds = []
    }
    ordered.forEach((item, index) => {
      const free = slotEnds.findIndex(end => end < item.top)
      if (free < 0) item.slot = slotEnds.length
      else if (slotEnds.every(end => end < item.top)) finishGroup(index)
      else item.slot = free
      slotEnds[item.slot] = item.bottom
    })
    finishGroup(ordered.length)
    return ordered
  })
  return {
    items: items.sort((a, b) => a.top - b.top || a.slot - b.slot),
    gaps: calendar.map((date, i) => i + 1 < calendar.length ? resumeDateGap(date, calendar[i + 1]!) : 0),
  }
}
