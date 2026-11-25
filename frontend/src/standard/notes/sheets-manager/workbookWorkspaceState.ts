import type { NoteSheetResourceRole, WorkbookSummary } from '@/api/noteSheets'

export const workbookFilters = [
  { value: 'all', label: '全部' },
  { value: 'mine', label: '我创建的' },
  { value: 'other', label: '其他可访问' },
] as const
export type WorkbookFilter = typeof workbookFilters[number]['value']
export type WorkbookSelection = { active?: string; workbook?: number | null; sheets?: Record<number, string | undefined> }

export function readPreference(key: string): unknown {
  try { return JSON.parse(localStorage.getItem(key) || 'null') }
  catch { return null }
}

export function writePreference(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)) }
  catch { /* 私密浏览模式仍可在当前页面操作。 */ }
}

export function positiveId(value: unknown) {
  const raw = Array.isArray(value) ? value[0] : value
  const number = Number(raw)
  return Number.isInteger(number) && number > 0 ? number : null
}

export function matchesWorkbook(book: WorkbookSummary, userId: number | null, filter: WorkbookFilter, search: string) {
  const mine = userId != null && userId === book.owner_user_id
  if (filter === 'mine' && !mine || filter === 'other' && mine) return false
  const query = search.trim().toLowerCase()
  return [book.title, String(book.id), accessRoleLabel(book.access?.role)]
    .some(value => value.toLowerCase().includes(query))
}

export function canManageWorkbook(book?: WorkbookSummary | null) {
  return book?.access?.capabilities.can_manage_access === true
}

export function accessRoleLabel(role?: NoteSheetResourceRole | null) {
  switch (role) {
    case 'manager': return '可管理'
    case 'editor': return '可编辑'
    case 'viewer': return '只读'
    case 'deny':
    case 'none': return '无权限'
    default: return '未知'
  }
}

export function formatWorkbookDate(timestamp: number) {
  if (!timestamp) return '-'
  const date = new Date(timestamp * 1000)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

export function workbookHref(workbook: number, sheet?: number | null) {
  return `/workbook/${workbook}${sheet == null ? '' : `?sheet=${sheet}`}`
}
