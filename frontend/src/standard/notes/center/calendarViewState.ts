import type { CalendarScale } from './calendarWeightStyle'
import { calendarLayoutModes, type CalendarLayout } from './calendarWorkspaceModel'

type DateTuple = [year: number, month: number, day: number]
interface CalendarVolume {
  id: string
  label: string
  start: DateTuple
  endExclusive: DateTuple
}

export const dateFromTuple = ([year, month, day]: DateTuple) => new Date(year, month - 1, day)

const volumes: CalendarVolume[] = [
  { id: 'v1', label: '卷一 开辟鸿蒙~2008.7', start: [1992, 1, 1], endExclusive: [2008, 8, 1] },
  { id: 'v2', label: '卷二 高中学涯~2011.7', start: [2008, 8, 1], endExclusive: [2011, 8, 1] },
  { id: 'v3', label: '卷三 大学编程~2015.7，CODE', start: [2011, 8, 1], endExclusive: [2015, 8, 1] },
  { id: 'v4', label: '卷四 模式识别~2017.7，XLPR', start: [2015, 8, 1], endExclusive: [2017, 8, 1] },
  { id: 'v5', label: '卷五 快乐学习~2020.6，KLXX', start: [2017, 8, 1], endExclusive: [2020, 7, 1] },
  { id: 'v6', label: '卷六 人工智能~2023.7，RGZN', start: [2020, 7, 1], endExclusive: [2023, 8, 1] },
  { id: 'v7', label: '卷七 北京商汤~2024.12，ST', start: [2023, 8, 1], endExclusive: [2025, 1, 1] },
  { id: 'v8', label: '卷八', start: [2025, 1, 1], endExclusive: [2027, 1, 1] },
]
const withBounds = (volume: CalendarVolume) => ({
  ...volume, startTs: dateFromTuple(volume.start).getTime(), endTs: dateFromTuple(volume.endExclusive).getTime(),
})
export const calendarVolumeRanges = volumes.map(withBounds)
export const calendarEraStart = calendarVolumeRanges[0]!.startTs
export const calendarEraEnd = calendarVolumeRanges[calendarVolumeRanges.length - 1]!.endTs

function volumeForMonth(month: Date) {
  const ts = month.getTime()
  const match = calendarVolumeRanges.find(volume => ts >= volume.startTs && ts < volume.endTs)
  if (match) return match
  const year = Math.floor(month.getFullYear() / 4) * 4
  return withBounds({ id: `fallback-${year}`, label: `${year}-${year + 3}年`, start: [year, 1, 1], endExclusive: [year + 4, 1, 1] })
}

const limitDefaults = { yearMonthVisibleLimit: 15, volumeMonthVisibleLimit: 4, eraYearVisibleLimit: 4 }
const normalizeLimit = (value: unknown, fallback: number) => {
  const limit = Number(value)
  return Number.isFinite(limit) ? Math.min(24, Math.max(1, Math.round(limit))) : fallback
}
const limitKey = (scale: CalendarScale): keyof typeof limitDefaults => {
  if (scale === 'era') return 'eraYearVisibleLimit'
  return scale === 'volume' ? 'volumeMonthVisibleLimit' : 'yearMonthVisibleLimit'
}
const normalizeScale = (scale: unknown): CalendarScale => {
  if (scale === 'overview' || scale === 'era') return 'era'
  return scale === 'year' || scale === 'volume' ? scale : 'month'
}

const layoutKey = 'codeyun.notes.calendar-layout.v1'
const compactKey = 'codeyun.notes.calendar-compact.v1'
type StorageAccess = Pick<Storage, 'getItem' | 'setItem'>
interface ViewOptions {
  owner: string
  saved: Record<string, unknown>
  persistTab: (patch: Record<string, unknown>) => void
  onNavigate: () => void
  storage?: StorageAccess
  today?: () => Date
}

/** One snapshot per navigation keeps the query period and visible scale in sync. */
export function createCalendarViewState({ owner, saved, persistTab, onNavigate, storage, today = () => new Date() }: ViewOptions) {
  const widthKey = `codeyun.notes.month-label-width.v1:${owner}`
  const read = (key: string) => {
    try { return (storage ?? globalThis.localStorage).getItem(key) } catch { return null }
  }
  const write = (key: string, value: string) => {
    try { (storage ?? globalThis.localStorage).setItem(key, value) } catch { /* Preferences remain active in memory. */ }
  }
  const legacyLayout = read(layoutKey)
  const savedCompact = read(compactKey)
  const savedWidth = Number(read(widthKey))
  const value = saved.currentMonth
  const savedMonth = typeof value === 'string' || typeof value === 'number' ? new Date(value) : today()
  const start = Number.isFinite(savedMonth.getTime()) ? savedMonth : today()
  const listeners = new Set<() => void>()
  const layout: CalendarLayout = legacyLayout === 'compact' ? 'expanded'
    : calendarLayoutModes.find(item => item.value === legacyLayout)?.value ?? 'weighted'
  let state = {
    scale: normalizeScale(saved.calendarScale),
    month: new Date(start.getFullYear(), start.getMonth(), 1),
    layout,
    compact: savedCompact === null ? legacyLayout === 'compact' : savedCompact === 'true',
    width: savedWidth >= 80 && savedWidth <= 600 ? savedWidth : 118,
    yearMonthVisibleLimit: normalizeLimit(saved.yearMonthVisibleLimit, limitDefaults.yearMonthVisibleLimit),
    volumeMonthVisibleLimit: normalizeLimit(saved.volumeMonthVisibleLimit, limitDefaults.volumeMonthVisibleLimit),
    eraYearVisibleLimit: normalizeLimit(saved.eraYearVisibleLimit, limitDefaults.eraYearVisibleLimit),
  }

  function update(patch: Partial<typeof state>) {
    state = { ...state, ...patch }
    for (const listener of listeners) listener()
  }

  function navigate(month: Date, scale = state.scale) {
    if (!Number.isFinite(month.getTime())) return
    const anchor = new Date(month.getFullYear(), month.getMonth(), 1)
    if (state.month.getTime() !== anchor.getTime() || state.scale !== scale) {
      update({ month: anchor, scale })
      persistTab({ currentMonth: anchor.toISOString(), calendarScale: scale })
    }
    onNavigate()
  }

  function volumeOptions(month: Date) {
    const volume = volumeForMonth(month)
    return calendarVolumeRanges.includes(volume) ? calendarVolumeRanges : [...calendarVolumeRanges, volume]
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    volumeForMonth, volumeOptions,
    setScale: (scale: CalendarScale) => navigate(state.month, scale),
    setPeriod: (year: number, month: number) => navigate(new Date(year, month - 1, 1)),
    selectVolume(id: string, scale = state.scale) {
      const volume = volumeOptions(state.month).find(item => item.id === id)
      if (volume) navigate(dateFromTuple(volume.start), scale)
    },
    shiftPeriod(delta: -1 | 1) {
      const { scale, month } = state
      if (scale === 'era') return
      if (scale === 'volume') {
        const volume = volumeForMonth(month)
        navigate(new Date(delta < 0 ? volume.startTs - 1 : volume.endTs))
      } else if (scale === 'year') {
        navigate(new Date(month.getFullYear() + delta, 0, 1))
      } else {
        navigate(new Date(month.getFullYear(), month.getMonth() + delta, 1))
      }
    },
    shiftYear(delta: -1 | 1) {
      if (state.scale !== 'era') navigate(new Date(state.month.getFullYear() + delta, state.month.getMonth(), 1))
    },
    goToToday: () => navigate(today()),
    openMonth: (year: number, monthIndex: number) => navigate(new Date(year, monthIndex, 1), 'month'),
    openYear: (year: number) => navigate(new Date(year, 0, 1), 'year'),
    setLimit(value: number | undefined) {
      const key = limitKey(state.scale)
      const limit = normalizeLimit(value, limitDefaults[key])
      if (limit === state[key]) return
      update({ [key]: limit })
      persistTab({ [key]: limit })
    },
    setLayout(layout: CalendarLayout) {
      update({ layout })
      write(layoutKey, layout)
      write(compactKey, String(state.compact))
    },
    setCompact(compact: boolean) {
      update({ compact })
      write(layoutKey, state.layout)
      write(compactKey, String(compact))
    },
    setWidth(width: number) {
      if (!Number.isFinite(width) || width < 80 || width > 600) return
      update({ width })
      write(widthKey, String(width))
    },
  }
}
