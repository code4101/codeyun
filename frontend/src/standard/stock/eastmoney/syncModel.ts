import { formatDate } from './batchProfileFormat'

export const syncSheetTabs = [
  { key: 'local-history', label: '成交明细', emptyText: '暂无成交数据' },
  { key: 'operation-history', label: '操作明细', emptyText: '暂无操作流水' },
  { key: 'positions', label: '持仓', emptyText: '暂无持仓数据' },
  { key: 'sync-runs', label: '同步记录', emptyText: '暂无同步记录' },
] as const

export type SyncSheetKey = typeof syncSheetTabs[number]['key']

export function defaultSyncDateParams() {
  const end = new Date()
  const start = new Date(end)
  start.setDate(end.getDate() - 100)
  return { start_date: formatDate(start), end_date: formatDate(end) }
}

export function extractClipboardImage(event: ClipboardEvent) {
  for (const item of Array.from(event.clipboardData?.items ?? [])) {
    if (item.type.startsWith('image/')) return item.getAsFile()
  }
  return null
}
