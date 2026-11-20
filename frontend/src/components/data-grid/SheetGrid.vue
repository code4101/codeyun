<script setup lang="ts">
/**
 * 通用在线表格（Handsontable 封装，迁自 CodeYun 表格能力的通用部分）。
 *
 * v-model 为行数组 [{列名: 文本}]，v-model:col-widths 为 {列名: px}（拖动列宽后回写）。
 * 列结构在挂载后视为固定，列变化时请用 :key 重建组件。
 * minRows 让表格至少显示这么多行（不足补空行）；发出的行数组会去掉末尾的空行，补出来的空行不进数据。
 * 支持区域选择、复制粘贴（含与 Excel 互贴）、拖拽填充、撤销重做、右键插入/删除行、列头下拉筛选；Handsontable 按需懒加载。
 * 只读展示数据也用它（readOnly），链接列用 linkColumns 显示成可点的链接（格子写成 `[文字](地址)` 时显示自己的文字）；表头菜单里升序、降序排（展示文字里的万/亿、百分比、GB 按数值比），点表头只选中列不排序；headerTips 给表头加悬浮解释；downloadXlsx() 按当前排序和筛选结果下载 xlsx。
 * 拖表头调列顺序、表头菜单隐藏列，布局按 layoutKey（默认页面路径 + 列名）存在本机浏览器里；导出 xlsx 按看到的列。
 * 列宽按内容自适应（见 fittedWidths），不用调用方猜列宽；高度撑到可视区底部（窗口、版面变化时跟着调）。
 * 单元格默认只显示一行；双击行头（只读表双击任意格）把这一行撑高、自动换行显示全文，再双击收回。
 */
import { computed, defineAsyncComponent, markRaw, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type Handsontable from 'handsontable/base'
import type { CellChange, ChangeSource } from 'handsontable/common'
import { useRouter } from 'vue-router'

import { loadLayout, saveLayout, type ColumnLayout } from './columnLayout'
import { sortCompareFactory, sortValue } from './sheetSort'
import { downloadXlsx as writeXlsx } from './xlsxExport'

export type SheetRow = Record<string, string>

const props = withDefaults(defineProps<{
  columns: string[]
  modelValue: SheetRow[]
  colWidths?: Record<string, number>
  readOnly?: boolean
  /** 表格高度（px 或 CSS 长度），内部滚动；不给则撑到可视区底部。 */
  height?: number | string
  minRows?: number
  /** 行头文字（按行下标）；不给则显示 1、2、3… */
  rowLabel?: (index: number) => string
  /** 给部分列头加 class（如区分自有扩展列），样式由使用方用 :deep 定义 */
  headerClass?: (column: string) => string
  /** 给格子加 class（按物理行下标、列名），样式由使用方用 :deep 定义 */
  cellClass?: (row: number, column: string) => string
  /** 值为网址的列，显示成链接：{列名: 链接文字}，文字为空则直接显示网址。站内路径（/开头）在本页跳转，cmd/ctrl 点或中键新标签。 */
  linkColumns?: Record<string, string>
  /** 表头悬浮解释：{列名: 说明} */
  headerTips?: Record<string, string>
  /** 数值列画条形：格子底下一条淡色条，本列最大值占满格宽，其余按比例（展示文字里的万/亿、TB 等按数值算） */
  barColumns?: string[]
  /** 列布局（顺序、隐藏）存在本机时用的键；不给则用页面路径 + 列名 */
  layoutKey?: string
}>(), {
  colWidths: () => ({}),
  readOnly: false,
  minRows: 0,
  linkColumns: () => ({}),
  barColumns: () => [],
  headerTips: () => ({}),
})

const emit = defineEmits<{
  'update:modelValue': [rows: SheetRow[]]
  'update:colWidths': [widths: Record<string, number>]
}>()

const HotTable = defineAsyncComponent({
  loader: async () => {
    const [{ HotTable: component }, { registerSheetHandsontableModules }] = await Promise.all([
      import('@handsontable/vue3'),
      import('./sheetHandsontableSetup'),
      import('handsontable/styles/handsontable.css'),
      import('handsontable/styles/ht-theme-main.css'),
    ])
    registerSheetHandsontableModules()
    return component
  },
  suspensible: false,
})

const hotRef = ref<{ hotInstance: Handsontable | null } | null>(null)
const hot = () => hotRef.value?.hotInstance ?? null

// 列布局：Handsontable 的 hook 给的是可见列号，取列名、列宽都先换成原始列号。
const layoutKey = props.layoutKey ?? `${location.pathname}|${props.columns.join(',')}`
// 初始布局只交给 Handsontable 一次；之后拖动、隐藏由插件自己维护，layout 只是记录，变了不回灌设置
const initialLayout = loadLayout(layoutKey, props.columns)
const layout = ref<ColumnLayout>(initialLayout)
const physicalOf = (visual: number) => hot()?.toPhysicalColumn(visual) ?? props.columns.indexOf(layout.value.order[visual]!)
const nameAt = (visual: number) => props.columns[physicalOf(visual)]
function syncLayout() {
  const instance = hot()
  if (!instance) return
  const order = Array.from({ length: instance.countCols() }, (_, v) => props.columns[instance.toPhysicalColumn(v)]!)
  const hiddenPlugin = instance.getPlugin('hiddenColumns')
  const hidden = hiddenPlugin.getHiddenColumns().map(v => props.columns[instance.toPhysicalColumn(v)]!)
  layout.value = { order, hidden }
  saveLayout(layoutKey, props.columns, layout.value)
}
function sortSelected(order?: 'asc' | 'desc') {
  const instance = hot()
  const range = instance?.getSelectedRangeLast()
  if (!instance || !range) return
  const plugin = instance.getPlugin('columnSorting')
  if (order) plugin.sort({ column: range.highlight.col, sortOrder: order })
  else plugin.clearSort()
}
function hideSelectedColumns() {
  const instance = hot()
  const range = instance?.getSelectedRangeLast()
  if (!instance || !range) return
  const from = Math.min(range.from.col, range.to.col), to = Math.max(range.from.col, range.to.col)
  instance.getPlugin('hiddenColumns').hideColumns(Array.from({ length: to - from + 1 }, (_, i) => from + i))
  instance.render()
  syncLayout()
}
function showAllColumns() {
  const instance = hot()
  if (!instance) return
  const plugin = instance.getPlugin('hiddenColumns')
  plugin.showColumns(plugin.getHiddenColumns())
  instance.render()
  syncLayout()
}
function resetColumns() {
  const instance = hot()
  if (!instance) return
  instance.getPlugin('hiddenColumns').showColumns(instance.getPlugin('hiddenColumns').getHiddenColumns())
  instance.columnIndexMapper.setIndexesSequence(props.columns.map((_, i) => i))
  instance.render()
  syncLayout()
}

// Handsontable 直接改写传入的二维数组，故内部持有一份非响应式副本，变化时再整理成行对象发出去。
const toGrid = (rows: SheetRow[]) => {
  const cells = rows.map(row => props.columns.map(c => row[c] ?? ''))
  while (cells.length < props.minRows) cells.push(props.columns.map(() => ''))
  return markRaw(cells)
}
let grid = toGrid(props.modelValue)
let lastEmitted = JSON.stringify(props.modelValue)

function emitRows() {
  const source = hot()?.getSourceData() as unknown[][] | undefined ?? grid
  const rows = source.map(cells => Object.fromEntries(props.columns.map((c, i) => [c, cells[i] == null ? '' : String(cells[i])])))
  while (rows.length && Object.values(rows[rows.length - 1]!).every(v => !v.trim())) rows.pop()
  lastEmitted = JSON.stringify(rows)
  emit('update:modelValue', rows)
}

// 外部改了行（如重新加载、批量补行）才整表重载；自己发出的变化不回灌，免得打断编辑和撤销记录。
watch(() => props.modelValue, rows => {
  if (JSON.stringify(rows) === lastEmitted) return
  lastEmitted = JSON.stringify(rows)
  grid = toGrid(rows)
  hot()?.loadData(grid)
}, { deep: true })

// 列宽按内容自适应：每列取表头和单元格文字里最宽的那个（链接列按链接文字量）。
// 合计放得下就按内容宽，表格不拉伸、不留大片空白；放不下就从最宽的列往下压（长文本列省略号截断，双击行看全文），
// 每列都压到 MIN_SQUEEZE 也放不下时，反正要横向滚动（Handsontable 只渲染看得见的行列，列多也不卡），就不压了：
// 各列按内容宽，只有超长文本列封顶 SCROLL_MAX。拖动过的列（colWidths 里有的）按拖动的宽度。
// 内容宽看全部行而不只是开头几百行：表格滚动时才渲染下面的行，只量开头的话，往下翻、排序或筛选后长内容会被截断。
const measureCtx = document.createElement('canvas').getContext('2d')
// 与 ht-theme-main 的单元格字体一致（14px Inter，左右各 8px 内边距）。
const FONT = '14px Inter, -apple-system, system-ui, "Segoe UI", "PingFang SC", sans-serif'
const textWidth = (text: string, font: string) => {
  if (!measureCtx) return text.length * 13
  measureCtx.font = font
  return measureCtx.measureText(text).width
}
// 表头右边留出排序箭头和下拉按钮的位置，排序后也不截断列名
const headerFit = (c: string) => Math.ceil(textWidth(c, `600 ${FONT}`)) + 72
// 每列先按字数（全角算 2）挑出最长的几格，只量这几格，几万行也不慢
const MEASURE_TOP = 8
const roughLength = (text: string) => {
  let n = text.length
  for (const ch of text) if (ch.charCodeAt(0) > 0x2e80) n += 1
  return n
}
const ROW_HEADER_WIDTH = 50
const SCROLLBAR_WIDTH = 18
// ht-theme-main 的行高、表头高；用来判断要不要竖向滚动，以及把表格高度收到内容为止（不留空白）
const ROW_HEIGHT = 29
const HEADER_HEIGHT = 30
const MIN_SQUEEZE = 120
const SCROLL_MAX = 480
const naturalWidths = computed(() => props.columns.map(c => {
  const link = props.linkColumns[c]
  const longest: { len: number; text: string }[] = []
  for (const row of props.modelValue) {
    const value = String(row[c] ?? '')
    if (!value) continue
    const text = link !== undefined ? linkCell(value, link).text : value.split('\n')[0]!
    const len = roughLength(text)
    if (longest.length >= MEASURE_TOP && len <= longest[longest.length - 1]!.len) continue
    const at = longest.findIndex(x => x.len < len)
    longest.splice(at < 0 ? longest.length : at, 0, { len, text })
    if (longest.length > MEASURE_TOP) longest.pop()
  }
  const widest = Math.max(0, ...longest.map(x => textWidth(x.text, FONT)))
  return Math.max(headerFit(c), Math.ceil(widest) + 24, props.colWidths[c] ? 0 : 48)
}))
const availableWidth = ref(0)
const fittedWidths = computed(() => {
  const natural = naturalWidths.value
  const fixed = props.columns.map(c => props.colWidths[c])
  const room = availableWidth.value - ROW_HEADER_WIDTH - 2 - (bodyHeight(false) > (boxHeight.value ?? Infinity) || boxHeight.value == null ? SCROLLBAR_WIDTH : 0)
  const total = (cap: number) => natural.reduce((sum, w, i) => sum + (fixed[i] ?? Math.min(w, Math.max(cap, headerFit(props.columns[i]!)))), 0)
  let cap = Math.max(...natural)
  if (room > 0 && total(MIN_SQUEEZE) > room) {
    cap = SCROLL_MAX
  } else if (room > 0 && total(cap) > room) {
    // 二分找压缩上限：所有列不超过 cap 时合计正好放得下。
    let lo = MIN_SQUEEZE, hi = cap
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (total(mid) > room) hi = mid; else lo = mid }
    cap = lo
  }
  return natural.map((w, i) => fixed[i] ?? Math.min(w, Math.max(cap, headerFit(props.columns[i]!))))
})
const widthOf = (c: string) => fittedWidths.value[props.columns.indexOf(c)] ?? headerFit(c)
const contentWidth = computed(() => fittedWidths.value.reduce((a, b, i) => a + (layout.value.hidden.includes(props.columns[i]!) ? 0 : b), 0) + ROW_HEADER_WIDTH + 2)
const hScroll = computed(() => availableWidth.value > 0 && contentWidth.value > availableWidth.value)
const bodyHeight = (withHScroll: boolean) =>
  HEADER_HEIGHT + ROW_HEIGHT * Math.max(props.modelValue.length, props.minRows, 1) + 3 + (withHScroll ? SCROLLBAR_WIDTH : 0)
// 给的高度（数字或 px）与撑到底的高度；超出内容高度的部分不要
const boxHeight = computed(() => {
  const h = props.height ?? fillHeight.value
  return typeof h === 'number' ? h : /^\d+(\.\d+)?px$/.test(h) ? parseFloat(h) : null
})
const vScroll = computed(() => boxHeight.value == null || bodyHeight(hScroll.value) > boxHeight.value)
const tableHeight = computed(() => boxHeight.value == null ? props.height! : Math.min(boxHeight.value, bodyHeight(hScroll.value)))
const tableWidth = computed(() => {
  const content = contentWidth.value + (vScroll.value ? SCROLLBAR_WIDTH : 0)
  return availableWidth.value > 0 ? Math.min(content, availableWidth.value) : content
})

// Cmd/Ctrl+方向键按 Excel 规则跳：在连续内容里走到这段的尽头，否则跳到下一个有内容的格，都没有就到表边；加 Shift 则扩展选区。
// Handsontable 默认是直接跳到整列/整行的首尾格，这里替换掉。
const isEmptyCell = (instance: Handsontable, row: number, col: number) => String(instance.getDataAtCell(row, col) ?? '').trim() === ''

function dataEdge(instance: Handsontable, row: number, col: number, dRow: number, dCol: number): [number, number] {
  const rows = instance.countRows()
  const cols = instance.countCols()
  const inside = (r: number, c: number) => r >= 0 && r < rows && c >= 0 && c < cols
  let r = row + dRow
  let c = col + dCol
  if (!inside(r, c)) return [row, col]
  if (!isEmptyCell(instance, row, col) && !isEmptyCell(instance, r, c)) {
    while (inside(r + dRow, c + dCol) && !isEmptyCell(instance, r + dRow, c + dCol)) { r += dRow; c += dCol }
    return [r, c]
  }
  while (inside(r + dRow, c + dCol) && isEmptyCell(instance, r, c)) { r += dRow; c += dCol }
  return [r, c]
}

function installExcelJumps(instance: Handsontable) {
  const context = instance.getShortcutManager().getContext('grid')
  if (!context) return
  const directions: [string, number, number][] = [['ArrowUp', -1, 0], ['ArrowDown', 1, 0], ['ArrowLeft', 0, -1], ['ArrowRight', 0, 1]]
  for (const [key, dRow, dCol] of directions) {
    const jump = [key, 'Control/Meta']
    const extend = [key, 'Shift', 'Control/Meta']
    context.removeShortcutsByKeys(jump)
    context.removeShortcutsByKeys(extend)
    context.addShortcut({
      keys: [jump], group: 'sheetExcelJump', captureCtrl: true,
      runOnlyIf: () => { const h = instance.getSelectedRangeActive()?.highlight; return !!h && h.row >= 0 && h.col >= 0 },
      callback: () => {
        const { highlight } = instance.getSelectedRangeActive()!
        const [r, c] = dataEdge(instance, highlight.row, highlight.col, dRow, dCol)
        instance.selectCell(r, c)
      },
    })
    context.addShortcut({
      keys: [extend], group: 'sheetExcelJump', captureCtrl: true,
      runOnlyIf: () => { const h = instance.getSelectedRangeActive()?.highlight; return !!h && h.row >= 0 && h.col >= 0 },
      callback: () => {
        const { from, to } = instance.getSelectedRangeActive()!
        const [r, c] = dataEdge(instance, to.row, to.col, dRow, dCol)
        instance.selectCell(from.row, from.col, r, c, false)
        instance.scrollViewportTo({ row: r, col: c })
      },
    })
  }
}

// 链接列：只认 http(s) 网址和站内路径，用 DOM 生成 <a>，不拼 HTML。格子是 `[文字](地址)` 时用它自己的文字，否则用列上给的文字。
function linkCell(value: string, columnText: string) {
  const m = /^\[(.*)\]\((.*)\)$/s.exec(value)
  return m ? { text: m[1]!, url: m[2]!.trim() } : { text: columnText || value, url: value }
}
const barMax = computed(() => Object.fromEntries(props.barColumns.map(c => [c, Math.max(0, ...props.modelValue.map(r => sortValue(r[c]) ?? 0))])))
function barRenderer(this: unknown, _instance: Handsontable, td: HTMLTableCellElement, _row: number, col: number, _prop: unknown, value: unknown) {
  // 条形放在子元素里：格子滚动时会被别的列复用，别的渲染器重写内容时会一并清掉，不留在 td 的样式上
  td.textContent = ''
  const max = barMax.value[nameAt(col)!] ?? 0
  const share = max > 0 ? Math.max(0, Math.min(1, (sortValue(value) ?? 0) / max)) : 0
  const bar = Object.assign(document.createElement('span'), { className: 'sheet-bar' })
  bar.style.width = `${share * 100}%`
  td.append(bar, Object.assign(document.createElement('span'), { className: 'sheet-bar-text', textContent: String(value ?? '') }))
  return td
}
const router = useRouter()
function linkRenderer(this: unknown, _instance: Handsontable, td: HTMLTableCellElement, _row: number, col: number, _prop: unknown, value: unknown) {
  td.textContent = ''
  const { text, url } = linkCell(String(value ?? '').trim(), props.linkColumns[nameAt(col)!] ?? '')
  if (/^https?:\/\//i.test(url)) {
    td.appendChild(Object.assign(document.createElement('a'), { href: url, target: '_blank', rel: 'noopener', textContent: text }))
  } else if (/^\/(?!\/)/.test(url)) {
    const a = Object.assign(document.createElement('a'), { href: url, textContent: text })
    a.addEventListener('click', e => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return
      e.preventDefault()
      void router.push(url)
    })
    td.appendChild(a)
  } else {
    td.textContent = String(value ?? '').trim() === url ? url : text
  }
  return td
}

// 撑高的行（物理行号）：这些行的格子自动换行，行高随内容。同一时间只撑高一行，点别的格子即折回。
const expandedRows = new Set<number>()
let expandedCell: Element | null = null

function installRowExpand(instance: Handsontable) {
  instance.addHook('beforeOnCellMouseDown', (_e: MouseEvent, _coords: unknown, cell: HTMLTableCellElement) => {
    if (!expandedRows.size || cell === expandedCell) return
    expandedRows.clear()
    expandedCell = null
    instance.render()
  })
  instance.rootElement.addEventListener('dblclick', (e) => {
    const cell = (e.target as HTMLElement).closest('td, th')
    if (!cell || (e.target as HTMLElement).closest('a')) return
    const { row, col } = instance.getCoords(cell as HTMLTableCellElement) ?? {}
    if (row == null || row < 0 || (col! >= 0 && !props.readOnly)) return
    const physical = instance.toPhysicalRow(row)
    const wasExpanded = expandedRows.has(physical)
    expandedRows.clear()
    if (!wasExpanded) expandedRows.add(physical)
    instance.render()
    expandedCell = wasExpanded ? null : instance.getCell(row, col!, true) ?? (col! < 0 ? cell : null)
  })
}

// 撑满高度：从表格顶到滚动区域底部，留出底边距；表格本身已在首屏以下时，按滚动区域整屏高。
const rootRef = ref<HTMLElement | null>(null)
const fillHeight = ref(480)
const scrollParentOf = (el: HTMLElement) => {
  for (let p = el.parentElement; p; p = p.parentElement) {
    if (/(auto|scroll)/.test(getComputedStyle(p).overflowY) && p.scrollHeight > p.clientHeight) return p
  }
  return null
}
function measureFill() {
  const el = rootRef.value
  if (!el) return
  // 父元素的内容区宽度（clientWidth 含内边距，要扣掉）
  const box = el.parentElement
  const style = box ? getComputedStyle(box) : null
  const width = box && style ? box.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) : 0
  if (width && Math.abs(width - availableWidth.value) > 2) availableWidth.value = width
  if (props.height != null) return
  const parent = scrollParentOf(el)
  const viewTop = parent ? parent.getBoundingClientRect().top : 0
  const viewHeight = parent ? parent.clientHeight : window.innerHeight
  const top = el.getBoundingClientRect().top - viewTop + (parent ? parent.scrollTop : window.scrollY)
  const available = viewHeight - top - 16
  const next = Math.round(available >= 360 ? available : viewHeight - 32)
  if (Math.abs(next - fillHeight.value) > 2) fillHeight.value = next
}
let layoutObserver: ResizeObserver | null = null
onMounted(() => {
  measureFill()
  window.addEventListener('resize', measureFill)
  layoutObserver = new ResizeObserver(measureFill)
  layoutObserver.observe(document.body)
  if (rootRef.value?.parentElement) layoutObserver.observe(rootRef.value.parentElement)
})
const tipText = ref('')
const tipStyle = ref<Record<string, string>>({})
function onTipOver(e: MouseEvent) {
  const th = (e.target as HTMLElement | null)?.closest?.('th[data-tip]') as HTMLElement | null
  if (!th) { tipText.value = ''; return }
  const b = th.getBoundingClientRect()
  const width = Math.min(360, window.innerWidth - 32)
  tipStyle.value = { top: `${b.bottom + 6}px`, left: `${Math.max(16, Math.min(b.left, window.innerWidth - width - 16))}px`, maxWidth: `${width}px` }
  tipText.value = th.dataset.tip ?? ''
}
function hideTip() { tipText.value = '' }
onBeforeUnmount(() => {
  window.removeEventListener('resize', measureFill)
  layoutObserver?.disconnect()
})

const settings = computed(() => {
  // 先读一次 fittedWidths，内容变了才会重新下发设置
  const widths = fittedWidths.value
  return {
    data: grid,
    // 表头按原始列号取（Handsontable 自己换算），列宽回调给的是可见列号
    colHeaders: props.columns,
    colWidths: (visual: number) => widths[physicalOf(visual)] ?? headerFit(nameAt(visual) ?? ''),
    // 初始列顺序（原始列号按可见顺序排）与隐藏列，之后由拖动、菜单改，syncLayout 记下
    manualColumnMove: initialLayout.order.map(c => props.columns.indexOf(c)),
    hiddenColumns: { columns: initialLayout.hidden.map(c => props.columns.indexOf(c)), indicators: true },
    // 筛选后可见行号和数据行号不再一致，行头按数据行号取，免得「示例」之类的标签跑到别的行上。
    rowHeaders: props.rowLabel ? (row: number) => props.rowLabel!(hot()?.toPhysicalRow(row) ?? row) : true,
    readOnly: props.readOnly,
    height: tableHeight.value,
    width: tableWidth.value,
    stretchH: 'none' as const,
    language: 'zh-CN',
    licenseKey: 'non-commercial-and-evaluation',
    themeName: 'ht-theme-main',
    manualColumnResize: true,
    manualRowResize: true,
    autoColumnSize: false,
    autoWrapRow: false,
    autoWrapCol: false,
    copyPaste: true,
    undo: true,
    fillHandle: !props.readOnly,
    outsideClickDeselects: false,
    // 列头下拉：按条件（含「为空 / 不为空」）或按值筛选；只影响显示，不改数据。
    filters: true,
    // 排序放在表头下拉菜单里（点表头只选中列）；“1.2万”“5 TB”这类展示文字按数值比，空格子总在最后。
    columnSorting: { sortEmptyCells: false, headerAction: false, indicator: true, compareFunctionFactory: sortCompareFactory },
    dropdownMenu: {
      items: {
        sort_asc: { name: '升序', callback: () => sortSelected('asc') },
      sort_desc: { name: '降序', callback: () => sortSelected('desc') },
      sort_clear: { name: '取消排序', hidden: () => !hot()?.getPlugin('columnSorting').isSorted(), callback: () => sortSelected() },
      sep_sort: '---------',
      hide: { name: '隐藏此列', callback: hideSelectedColumns },
        show_all: { name: '显示全部隐藏的列', hidden: () => !layout.value.hidden.length, callback: showAllColumns },
        reset: { name: '恢复默认列', hidden: () => !layout.value.hidden.length && layout.value.order.every((c, i) => c === props.columns[i]), callback: resetColumns },
        sep: '---------',
        filter_by_condition: {}, filter_operators: {}, filter_by_condition2: {}, filter_by_value: {}, filter_action_bar: {},
      },
    },
    afterColumnMove: () => syncLayout(),
    afterHideColumns: () => syncLayout(),
    afterUnhideColumns: () => syncLayout(),
    minSpareRows: 0,
    contextMenu: props.readOnly
      ? ['copy']
      : ['row_above', 'row_below', '---------', 'remove_row', '---------', 'undo', 'redo', '---------', 'copy', 'cut'],
    afterChange: (changes: CellChange[] | null, source: ChangeSource) => {
      if (changes && source !== 'loadData' && source !== 'updateData') emitRows()
    },
    cells: (row: number, col: number) => ({
      ...(props.columns[col]! in props.linkColumns ? { renderer: linkRenderer } : props.barColumns.includes(props.columns[col]!) ? { renderer: barRenderer } : {}),
      className: [expandedRows.has(row) ? 'sheet-row-expanded' : '', props.cellClass?.(row, props.columns[col]!) ?? ''].filter(Boolean).join(' '),
    }),
    afterInit(this: Handsontable) { installExcelJumps(this); installRowExpand(this) },
    afterCreateRow: emitRows,
    afterRemoveRow: emitRows,
    afterGetColHeader: (column: number, th: HTMLTableCellElement) => {
      const name = column >= 0 ? nameAt(column) : undefined
      const extra = name && props.headerClass ? props.headerClass(name) : ''
      // 说明放 data-tip，由 SheetGrid 自己的浮层显示：原生 title 会被表头重绘打断，且看不出哪列有说明
      const tip = (name && props.headerTips[name]) || ''
      th.removeAttribute('title')
      if (tip) th.dataset.tip = tip
      else delete th.dataset.tip
      th.classList.toggle('sheet-has-tip', !!tip)
      th.classList.remove('sheet-col-tagged')
      if (extra) th.classList.add('sheet-col-tagged', extra)
    },
    afterColumnResize: (newSize: number, column: number) => {
      const name = nameAt(column)
      if (name) emit('update:colWidths', { ...props.colWidths, [name]: Math.round(newSize) })
    },
  }
})

/** 在末尾加一行空行并滚过去。 */
function appendRow() {
  const instance = hot()
  if (!instance) return
  const count = instance.countRows()
  if (count) instance.alter('insert_row_below', count - 1)
  else instance.alter('insert_row_above', 0)
  instance.scrollViewportTo({ row: instance.countRows() - 1, col: 0 })
}

/** 下载 xlsx：按列头筛选、排序后的当前可见行，列按看到的顺序（隐藏的不导出），列宽同网页。 */
function downloadXlsx(fileName: string, sheetName?: string) {
  const instance = hot()
  const cells = instance ? (instance.getData() as unknown[][]) : grid
  // getData 按可见列序（含隐藏列）；按列名取出要导出的列
  const visualNames = instance ? Array.from({ length: instance.countCols() }, (_, v) => nameAt(v)!) : props.columns
  const columns = layout.value.order.filter(c => !layout.value.hidden.includes(c))
  const at = columns.map(c => visualNames.indexOf(c))
  // `[文字](地址)` 的链接格导出成文字
  const rows = cells.map(r => at.map((i, k) => {
    const s = r[i] == null ? '' : String(r[i])
    return columns[k]! in props.linkColumns && /^\[.*\]\(.*\)$/s.test(s) ? linkCell(s, '').text : s
  })).filter(r => r.some(v => v.trim()))
  const colWidths = Object.fromEntries(columns.map(c => [c, widthOf(c)]))
  return writeXlsx(fileName, columns, rows, { sheetName, colWidths })
}

defineExpose({ appendRow, hot, downloadXlsx })
</script>

<template>
  <div ref="rootRef" class="sheet-grid" @mouseover="onTipOver" @mouseleave="hideTip" @scroll.capture="hideTip">
    <HotTable ref="hotRef" :settings="settings" />
    <Teleport to="body">
      <div v-if="tipText" class="sheet-tip" :style="tipStyle">{{ tipText }}</div>
    </Teleport>
  </div>
</template>

<style scoped>
.sheet-grid { width: fit-content; max-width: 100%; border: 1px solid #e5e5e5; font-size: 12.5px; }
.sheet-grid :deep(.handsontable td) { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sheet-grid :deep(.handsontable td:has(> .sheet-bar)) { position: relative; }
.sheet-grid :deep(.sheet-bar) { position: absolute; left: 0; top: 3px; bottom: 3px; background: #d6e6f5; border-radius: 0 2px 2px 0; }
.sheet-grid :deep(.sheet-bar-text) { position: relative; }
.sheet-grid :deep(th.sheet-has-tip .colHeader) { text-decoration: underline dotted #999; text-underline-offset: 3px; cursor: help; }
.sheet-tip { position: fixed; z-index: 3000; padding: 6px 10px; border-radius: 4px; background: #303133; color: #fff; font-size: 12.5px; line-height: 1.6; white-space: pre-wrap; pointer-events: none; box-shadow: 0 2px 8px rgba(0, 0, 0, .15); }
.sheet-grid :deep(.handsontable td.sheet-row-expanded) { white-space: pre-wrap; overflow-wrap: anywhere; vertical-align: top; }
</style>
