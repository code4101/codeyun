export const DEFAULT_PAGE_SIZES = [20, 50, 100, 200] as const

export function paginationPageCount(total: number, pageSize: number, explicit?: number) {
  const count = explicit ?? Math.ceil(Math.max(total, 0) / Math.max(pageSize, 1))
  return Number.isFinite(count) ? Math.max(1, Math.floor(count)) : 1
}

export function clampPaginationPage(value: number, count: number) {
  return Number.isFinite(value) ? Math.min(count, Math.max(1, Math.floor(value))) : 1
}

export function normalizePageSizes(options: readonly number[]) {
  const values = options.length ? options : DEFAULT_PAGE_SIZES
  return [...new Set(values.map(Number).filter(value => Number.isFinite(value) && value > 0))].sort((a, b) => a - b)
}
