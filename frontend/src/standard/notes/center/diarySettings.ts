import { DEFAULT_COMPACT_DAY_ROWS, normalizeCompactDayRows } from './compactCalendarLayout'
import { defaultCalendarDaySort, normalizeCalendarDaySort, type CalendarDaySortRule } from './calendarDaySort'
import { normalizeCalendarWeightStyleStarts, type CalendarScale } from './calendarWeightStyle'

export const nodeStyleOptions = [
  { key: 'category', label: '分类' }, { key: 'form', label: '形态' }, { key: 'progress', label: '进度' },
] as const

export interface DiarySettings {
  compactDayRows: number
  nodeStyles: Record<typeof nodeStyleOptions[number]['key'], boolean>
  weightStyleStarts: Record<CalendarScale, number>
  daySortRules: CalendarDaySortRule[]
}

const names = {
  compactDayRows: 'compact-day-rows', nodeStyles: 'node-styles',
  weightStyleStarts: 'weight-style-starts', daySortRules: 'day-sort',
} as const

function key(owner: string, field: keyof DiarySettings) {
  return `codeyun.notes-center.${names[field]}.v1:${owner}`
}

export function restoreDiarySettings(owner: string): DiarySettings {
  function read(field: keyof DiarySettings) {
    try { return JSON.parse(localStorage.getItem(key(owner, field)) ?? 'null') }
    catch { return null }
  }
  const rows = read('compactDayRows')
  const nodeStyles = read('nodeStyles')
  const sort = read('daySortRules')
  return {
    compactDayRows: typeof rows === 'number' ? normalizeCompactDayRows(rows) : DEFAULT_COMPACT_DAY_ROWS,
    nodeStyles: { category: nodeStyles?.category !== false, form: nodeStyles?.form !== false, progress: nodeStyles?.progress !== false },
    weightStyleStarts: normalizeCalendarWeightStyleStarts(read('weightStyleStarts')),
    daySortRules: sort == null ? defaultCalendarDaySort() : normalizeCalendarDaySort(sort),
  }
}

export function storeDiarySetting<K extends keyof DiarySettings>(owner: string, field: K, value: DiarySettings[K]) {
  try { localStorage.setItem(key(owner, field), JSON.stringify(value)) }
  catch { /* Keep the preference for the current visit. */ }
}
