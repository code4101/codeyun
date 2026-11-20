// 表格列布局（顺序、隐藏）按表存在本机浏览器里：拖表头调顺序、表头菜单隐藏后，下次打开照旧。
// 存的是列名，列有增减时：新列按原位置插回去，已删的列丢掉。

export interface ColumnLayout {
  /** 当前从左到右的列名 */
  order: string[]
  hidden: string[]
}

const PREFIX = 'sheet-columns:'

/** 把存下的布局对齐到当前列：去掉已不存在的列，新列插在它在原始列里前一列的后面。 */
export function normalizeLayout(columns: string[], saved: Partial<ColumnLayout> | null): ColumnLayout {
  const known = new Set(columns)
  const order = (saved?.order ?? []).filter(c => known.has(c))
  for (const [i, c] of columns.entries()) {
    if (order.includes(c)) continue
    const before = columns.slice(0, i).reverse().find(p => order.includes(p))
    order.splice(before ? order.indexOf(before) + 1 : 0, 0, c)
  }
  return { order, hidden: (saved?.hidden ?? []).filter(c => known.has(c)) }
}

export function loadLayout(key: string, columns: string[]): ColumnLayout {
  let saved: Partial<ColumnLayout> | null = null
  try {
    saved = JSON.parse(localStorage.getItem(PREFIX + key) ?? 'null')
  } catch {
    saved = null
  }
  return normalizeLayout(columns, saved)
}

export function saveLayout(key: string, columns: string[], layout: ColumnLayout) {
  try {
    const isDefault = !layout.hidden.length && layout.order.every((c, i) => c === columns[i])
    if (isDefault) localStorage.removeItem(PREFIX + key)
    else localStorage.setItem(PREFIX + key, JSON.stringify(layout))
  } catch {
    // 无痕窗口等存不了就只在本次生效
  }
}
