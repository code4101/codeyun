import type { ReactRouteLocation } from '@/router/reactRoute'

function positiveInteger(value: unknown): number | null {
  const number = Number(value)
  return Number.isInteger(number) && number > 0 ? number : null
}

export function normalizeWorkbookView(value: unknown): 'lookup' | 'sheet' | null {
  const raw = Array.isArray(value) ? value[0] : value
  const text = String(raw ?? '').trim().toLowerCase()
  if (['lookup', 'quick', 'search', '速查'].includes(text)) return 'lookup'
  if (['sheet', 'table', 'grid', '表格'].includes(text)) return 'sheet'
  return null
}

/** A historical, authenticated entry forwards only workbook window options. */
export function legacyWorkbookTarget({ params, query }: Pick<ReactRouteLocation, 'params' | 'query'>): string {
  const workbook = positiveInteger(params.workbookId)
  if (workbook === null) return '/notes/sheets'
  const sheet = positiveInteger(query.sheet)
  const view = normalizeWorkbookView(query.view ?? query.mode ?? query.sheetView)
  const next = new URLSearchParams()
  if (sheet !== null) next.set('sheet', String(sheet))
  if (view) next.set('view', view)
  return `/workbook/${workbook}${next.size ? `?${next}` : ''}`
}
