import type { FanxiuActivityItem, FanxiuActivityListSnapshot } from '@/api/fanxiu/activities'

export const activityCrossCounts = [0, 1, 2, 4, 8, 16, 32, 64] as const
const crossCounts = new Set<number>(activityCrossCounts)
const datePattern = /^(\d{4})-(\d{2})-(\d{2})$/
const weekdays = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

export function activityDate(date = new Date()): string {
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${date.getFullYear()}-${month}-${day}`
}

function normalizeDate(value?: string | null, fallback = activityDate()): string {
  const text = String(value ?? '').trim()
  return datePattern.test(text) ? text : fallback
}

export function weekdayLabel(value: string): string {
  const match = datePattern.exec(value.trim())
  if (!match) return '-'
  const [, year, month, day] = match
  return weekdays[new Date(Number(year), Number(month) - 1, Number(day)).getDay()] ?? '-'
}

export function activityStartTimestamp(date: string) {
  return new Date(`${normalizeDate(date)}T00:00:00`).getTime()
}

function parseCrossCount(value: unknown): number | null {
  const text = String(value ?? '').trim().replace(/跨$/, '').trim()
  const count = Number(text)
  return text && crossCounts.has(count) ? count : null
}

export function normalizeActivityName(name: string, crossCount: unknown) {
  const text = name.trim()
  const match = /^(.*?)\s*(?<!\d)(64|32|16|8|4|2|1|0)\s*跨$/.exec(text)
  return {
    name: match ? match[1].trim() : text,
    cross_count: parseCrossCount(match?.[2]) ?? parseCrossCount(crossCount) ?? 0,
  }
}

function buildRowId() {
  return globalThis.crypto?.randomUUID?.() ?? `activity-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`
}

export function newActivityRow(today: string): FanxiuActivityItem {
  return { id: buildRowId(), name: '', cross_count: 0, start_date: today, end_date: today, note_id: null }
}

type LegacyActivityRow = Partial<FanxiuActivityItem> & { crossCount?: unknown; cross?: unknown }

export function normalizeActivitySnapshot(snapshot: FanxiuActivityListSnapshot, today: string): FanxiuActivityListSnapshot {
  const normalize = (item?: LegacyActivityRow | null): FanxiuActivityItem => {
    const start = normalizeDate(item?.start_date, today)
    return {
      id: String(item?.id || buildRowId()),
      ...normalizeActivityName(String(item?.name || ''), item?.cross_count ?? item?.crossCount ?? item?.cross),
      start_date: start,
      end_date: normalizeDate(item?.end_date, start),
      note_id: item?.note_id ? String(item.note_id) : null,
    }
  }
  return { items: sortActivityRows(Array.isArray(snapshot?.items) ? snapshot.items.map(normalize) : [], today) }
}

export function activityEnded(row: FanxiuActivityItem, today: string) {
  return normalizeDate(row.end_date, row.start_date) < today
}

export function sortActivityRows(items: FanxiuActivityItem[], today: string): FanxiuActivityItem[] {
  return [...items].sort((left, right) => (
    Number(activityEnded(left, today)) - Number(activityEnded(right, today))
    || right.start_date.localeCompare(left.start_date)
    || right.end_date.localeCompare(left.end_date)
    || left.id.localeCompare(right.id)
  ))
}

export function activityDatePatch(row: FanxiuActivityItem, field: 'start_date' | 'end_date', value: string) {
  let start = normalizeDate(field === 'start_date' ? value : row.start_date)
  let end = normalizeDate(field === 'end_date' ? value : row.end_date, start)
  if (start > end) {
    if (field === 'start_date') end = start
    else start = end
  }
  return { start_date: start, end_date: end }
}

export function activityRequestError(reason: unknown, fallback: string): string {
  const error = reason as { response?: { data?: { detail?: unknown } }; message?: unknown } | null
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  return typeof error?.message === 'string' && error.message ? error.message : fallback
}
