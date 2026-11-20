// 表头点击排序的比较规则：格子里是展示用的文字（“1.763万”“22.11亿”“12.5%”“5.481 TB”），先认成数值再比，
// 认不出的按中文排序规则比文字；数值排在文字前面。空格子由 Handsontable 固定放在最后（sortEmptyCells: false）。

const UNITS: Record<string, number> = { 万: 1e4, 亿: 1e8, '%': 1, kb: 1e3, mb: 1e6, gb: 1e9, tb: 1e12, pb: 1e15 }
const NUMBER_RE = /^([-+]?\d+(?:\.\d+)?)\s*(万|亿|%|kb|mb|gb|tb|pb)?$/i

/** 展示文字里的数值；不是数值返回 null。 */
export function sortValue(cell: unknown): number | null {
  if (typeof cell === 'number') return Number.isFinite(cell) ? cell : null
  const m = String(cell ?? '').trim().replace(/,/g, '').match(NUMBER_RE)
  return m ? Number(m[1]) * (m[2] ? UNITS[m[2].toLowerCase()]! : 1) : null
}

const collator = new Intl.Collator('zh-CN', { numeric: true })

export function compareCells(a: unknown, b: unknown): number {
  const x = sortValue(a), y = sortValue(b)
  if (x !== null && y !== null) return x - y
  if (x !== null) return -1
  if (y !== null) return 1
  return collator.compare(String(a ?? ''), String(b ?? ''))
}

/** Handsontable columnSorting 的 compareFunctionFactory。 */
export const sortCompareFactory = (order: 'asc' | 'desc') => (a: unknown, b: unknown) => {
  const r = Math.sign(compareCells(a, b))
  return order === 'asc' ? r : -r
}
