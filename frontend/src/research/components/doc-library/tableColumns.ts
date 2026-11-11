/**
 * 笔记表格列宽：Markdown 表格存不了列宽，另存为 {第几个表格: [各列像素宽]}，随笔记保存。
 * 宽度以 CSS 变量挂在表格容器上（编辑器里是 Crepe 的 .milkdown-table-block，阅读时是 table 本身），
 * 不改单元格 DOM：编辑器单元格归 ProseMirror 管，改了会被重新解析。
 */
export type TableWidths = Record<string, number[]>

const MIN_WIDTH = 48
const EDGE = 6
const MAX_COLUMNS = 30

// 按列号生成宽度规则，整页只注入一次
function ensureStyle() {
  if (document.getElementById('note-table-columns')) return
  const sized = (n: number) =>
    `[data-col-sized] :is(th, td):nth-child(${n}), table[data-col-sized] :is(th, td):nth-child(${n}) { width: var(--col-${n - 1}); }`
  const style = document.createElement('style')
  style.id = 'note-table-columns'
  style.textContent = [
    '[data-col-sized] table, table[data-col-sized] { table-layout: fixed !important; width: var(--table-width) !important; max-width: none !important; }',
    '.note-tables :is(th, td) { overflow-wrap: anywhere; }',
    '.col-resize-hover, .col-resize-hover *, .col-resizing, .col-resizing * { cursor: col-resize !important; }',
    '.col-resizing { user-select: none; }',
    ...Array.from({ length: MAX_COLUMNS }, (_, i) => sized(i + 1)),
  ].join('\n')
  document.head.appendChild(style)
}

function setWidths(holder: HTMLElement, columns: number[] | undefined) {
  for (let i = 0; i < MAX_COLUMNS; i++) holder.style.removeProperty(`--col-${i}`)
  if (!columns?.length) {
    holder.removeAttribute('data-col-sized')
    holder.style.removeProperty('--table-width')
    return
  }
  columns.forEach((width, i) => holder.style.setProperty(`--col-${i}`, `${width}px`))
  holder.style.setProperty('--table-width', `${columns.reduce((sum, width) => sum + width, 0)}px`)
  holder.setAttribute('data-col-sized', '')
}

export function applyTableWidths(holders: HTMLElement[], widths: TableWidths) {
  ensureStyle()
  holders.forEach((holder, index) => setWidths(holder, widths[String(index)]))
}

/** 拖动单元格右边缘调整列宽；松手时回调新的全部列宽。返回解除监听的函数。 */
export function enableColumnResize(
  root: HTMLElement,
  holders: () => HTMLElement[],
  current: () => TableWidths,
  onChange: (widths: TableWidths) => void,
) {
  ensureStyle()
  const edgeCell = (event: MouseEvent) => {
    const cell = (event.target as Element | null)?.closest?.('th, td') as HTMLTableCellElement | null
    if (!cell || !root.contains(cell)) return null
    const right = cell.getBoundingClientRect().right
    return Math.abs(right - event.clientX) <= EDGE ? cell : null
  }
  const onHover = (event: MouseEvent) => {
    if (event.buttons) return
    root.classList.toggle('col-resize-hover', edgeCell(event) !== null)
  }
  // 捕获阶段先于编辑器处理，免得拖动变成选中单元格
  const onDown = (event: MouseEvent) => {
    const cell = edgeCell(event)
    if (!cell || event.button !== 0) return
    const list = holders()
    const holder = list.find(h => h.contains(cell))
    const row = cell.parentElement as HTMLTableRowElement | null
    if (!holder || !row) return
    event.preventDefault()
    event.stopPropagation()
    const key = String(list.indexOf(holder))
    const saved = current()[key]
    const columns = [...row.cells].map((c, i) => saved?.[i] ?? Math.round(c.getBoundingClientRect().width))
    const column = cell.cellIndex
    const startX = event.clientX
    const startWidth = columns[column]!
    root.classList.add('col-resizing')
    const onMove = (move: MouseEvent) => {
      columns[column] = Math.max(MIN_WIDTH, Math.round(startWidth + move.clientX - startX))
      setWidths(holder, columns)
    }
    const onUp = () => {
      root.classList.remove('col-resizing')
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
      onChange({ ...current(), [key]: [...columns] })
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }
  root.addEventListener('mousemove', onHover)
  root.addEventListener('mousedown', onDown, { capture: true })
  return () => {
    root.removeEventListener('mousemove', onHover)
    root.removeEventListener('mousedown', onDown, { capture: true })
  }
}
