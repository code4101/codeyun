<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Delete, Search, VideoPlay } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type Handsontable from 'handsontable/base'
import type { CellMeta, ColumnSettings } from 'handsontable/settings'
import { markBootPerf, markBootPerfAsync } from '@/utils/bootPerf'
import { normalizeOrderId } from './orderDrafts'

import {
  executeAttendanceOrder,
  type AttendanceConfigResponse,
  type AttendanceOrderRow,
} from '@/api/attendance'

type InputOrderRow = {
  订单号: string
  学员名称: string
}

type QueryOrderRow = {
  学员名称: string
  微信支付订单号: string
  商户订单号: string
  订单金额: string | number
  已返款: string | number
  剩余金额: string | number
  退款额度: string | number
  退款原因: string
}

type RefundResultRow = {
  学员名称: string
  微信支付订单号: string
  商户订单号: string
  订单金额: string | number
  已返款: string | number
  剩余金额: string | number
  处理结果: string
}

const INPUT_TABLE_COLUMNS = ['订单号', '学员名称'] as const
const QUERY_TABLE_COLUMNS = ['学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额', '退款额度', '退款原因'] as const
const REFUND_TABLE_COLUMNS = ['学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额', '处理结果'] as const

const INPUT_TABLE_HEADERS = ['订单号（必填，兼容微信支付单号/商户单号）', '学员名称（选填）']
const QUERY_TABLE_HEADERS = ['学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额', '退款额度(默认全退)', '退款原因（推荐填）']
const REFUND_TABLE_HEADERS = ['学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额', '处理结果']

const QUERY_READONLY_COLUMNS = new Set(['学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额'])
const REFUND_READONLY_COLUMNS = new Set<string>(REFUND_TABLE_COLUMNS)
const ORDER_DRAFT_STORAGE_KEY_PREFIX = 'attendance.orders.v2'
const HOT_TABLE_HEADER_HEIGHT = 42
const HOT_TABLE_ROW_HEIGHT = 28
const HOT_TABLE_MAX_VISIBLE_ROWS = 12
const INPUT_TABLE_MIN_VISIBLE_ROWS = 6
const QUERY_TABLE_MIN_VISIBLE_ROWS = 4
const props = defineProps<{
  userId: number | undefined
  username: string | undefined
  config: AttendanceConfigResponse | null
  configLoading: boolean
  active: boolean
  signal: AbortSignal
}>()
const emit = defineEmits<{ refreshHistory: [] }>()
const querying = ref(false)
const refunding = ref(false)
const confirmingRefund = ref(false)
const confirmingClear = ref(false)
const pageRootRef = ref<HTMLElement | null>(null)
const inputHotTableRef = ref<{ hotInstance: Handsontable } | null>(null)
const queryHotTableRef = ref<{ hotInstance: Handsontable } | null>(null)
const refundHotTableRef = ref<{ hotInstance: Handsontable } | null>(null)
const viewportWidth = ref(resolveInitialViewportWidth())
const inputMeasuredHeight = ref<number | null>(null)
const queryMeasuredHeight = ref<number | null>(null)
const inputRows = ref<InputOrderRow[]>([createEmptyInputRow()])
const queryRows = ref<QueryOrderRow[]>([])
const refundRows = ref<RefundResultRow[]>([])
const restoredInputDraftStorageKey = ref<string | null>(null)
const restoredQueryDraftStorageKey = ref<string | null>(null)
const restoredRefundDraftStorageKey = ref<string | null>(null)
const refundErrorMessage = ref('')
let orderResizeObserver: ResizeObserver | null = null
let hotTableComponentLoader: Promise<typeof import('@handsontable/vue3').HotTable> | null = null
let hotTableAssetsLoader: Promise<void> | null = null
let bootPerfInputRenderMarked = false

const loadHotTableAssets = async () => {
  if (!hotTableAssetsLoader) {
    hotTableAssetsLoader = markBootPerfAsync('attendance-orders.hot.assets', async () => {
      await Promise.all([
        import('handsontable/styles/handsontable.css'),
        import('handsontable/styles/ht-theme-main.css'),
      ])
    })
  }
  return hotTableAssetsLoader
}

const loadHotTableComponent = async () => {
  if (!hotTableComponentLoader) {
    hotTableComponentLoader = markBootPerfAsync('attendance-orders.hot.import', async () => {
      const [, { registerAttendanceOrderHandsontableModules }, handsontableVue3] = await Promise.all([
        loadHotTableAssets(),
        import('@/features/attendance/handsontableOrderSetup'),
        import('@handsontable/vue3'),
      ])
      markBootPerf('attendance-orders.hot.modules-loaded')
      registerAttendanceOrderHandsontableModules()
      markBootPerf('attendance-orders.hot.modules-registered')
      return handsontableVue3.HotTable
    })
  }
  return hotTableComponentLoader
}

const HotTable = defineAsyncComponent({
  loader: loadHotTableComponent,
  suspensible: false,
})

const orderContentWidth = computed(() => Math.max(280, Math.floor(viewportWidth.value || 0)))
const isCompactViewport = computed(() => orderContentWidth.value <= 640)
const tableRowHeaderWidth = computed(() => (isCompactViewport.value ? 36 : 50))
const inputTableStretchMode = computed<'none' | 'all'>(() => (isCompactViewport.value ? 'all' : 'none'))
const dataTableStretchMode = computed<'none'>(() => 'none')
const currentExecutionDevice = computed(() => props.config?.current_execution_device ?? null)
const currentOrderLookupMode = computed(() => props.config?.service.order_lookup_mode || 'browser_only')
const inputDraftStorageKey = computed(() => buildScopedStorageKey('input'))
const queryDraftStorageKey = computed(() => buildScopedStorageKey('query'))
const refundDraftStorageKey = computed(() => buildScopedStorageKey('refund'))
const hasQueryRows = computed(() => queryRows.value.some(isMeaningfulQueryRow))
const hasRefundRows = computed(() => refundRows.value.some(isMeaningfulRefundRow))
const hasOrderPageData = computed(() => (
  inputRows.value.some(isMeaningfulInputRow)
  || hasQueryRows.value
  || hasRefundRows.value
))
const inputFallbackTableHeight = computed(() => getAdaptiveTableHeight(inputRows.value.length, {
  minVisibleRows: INPUT_TABLE_MIN_VISIBLE_ROWS,
  maxVisibleRows: Number.POSITIVE_INFINITY,
  extraVisibleRows: 1,
}))
const queryFallbackTableHeight = computed(() => getAdaptiveTableHeight(queryRows.value.length, {
  minVisibleRows: QUERY_TABLE_MIN_VISIBLE_ROWS,
  maxVisibleRows: Number.POSITIVE_INFINITY,
}))
const inputTableHeight = computed(() => inputMeasuredHeight.value ?? inputFallbackTableHeight.value)
const queryTableHeight = computed(() => queryMeasuredHeight.value ?? queryFallbackTableHeight.value)
const refundTableHeight = computed(() => getAdaptiveTableHeight(refundRows.value.length))
const editableTableContentWidth = computed(() => Math.max(260, orderContentWidth.value - tableRowHeaderWidth.value - 2))
const inputColWidths = computed<number[] | undefined>(() => {
  if (!isCompactViewport.value) {
    return [320, 180]
  }

  const orderColumnWidth = Math.max(178, Math.floor(editableTableContentWidth.value * 0.66))
  return [orderColumnWidth, Math.max(82, editableTableContentWidth.value - orderColumnWidth)]
})
const queryColWidths = computed<number[] | undefined>(() => {
  if (!isCompactViewport.value) {
    return [120, 208, 188, 96, 96, 96, 110, 208]
  }

  const moneyWidth = orderContentWidth.value <= 430 ? 66 : 76
  return [
    92,
    172,
    142,
    moneyWidth,
    moneyWidth,
    moneyWidth,
    82,
    136,
  ]
})
const refundColWidths = computed<number[] | undefined>(() => {
  if (!isCompactViewport.value) {
    return [120, 208, 188, 96, 96, 96, 220]
  }

  const moneyWidth = orderContentWidth.value <= 430 ? 66 : 76
  return [
    92,
    172,
    142,
    moneyWidth,
    moneyWidth,
    moneyWidth,
    156,
  ]
})

const inputColumns: ColumnSettings[] = [
  { data: '订单号' },
  { data: '学员名称' },
]

const queryColumns: ColumnSettings[] = [
  { data: '学员名称' },
  { data: '微信支付订单号' },
  { data: '商户订单号' },
  { data: '订单金额' },
  { data: '已返款' },
  { data: '剩余金额' },
  { data: '退款额度' },
  { data: '退款原因' },
]

const refundColumns: ColumnSettings[] = [
  { data: '学员名称' },
  { data: '微信支付订单号' },
  { data: '商户订单号' },
  { data: '订单金额' },
  { data: '已返款' },
  { data: '剩余金额' },
  { data: '处理结果' },
]

function createEmptyInputRow(): InputOrderRow {
  return {
    订单号: '',
    学员名称: '',
  }
}

function createEmptyQueryRow(): QueryOrderRow {
  return {
    学员名称: '',
    微信支付订单号: '',
    商户订单号: '',
    订单金额: '',
    已返款: '',
    剩余金额: '',
    退款额度: '',
    退款原因: '',
  }
}

function createEmptyRefundRow(): RefundResultRow {
  return {
    学员名称: '',
    微信支付订单号: '',
    商户订单号: '',
    订单金额: '',
    已返款: '',
    剩余金额: '',
    处理结果: '',
  }
}

function getAdaptiveTableHeight(
  rowCount: number,
  options?: {
    minVisibleRows?: number
    maxVisibleRows?: number
    extraVisibleRows?: number
  },
): number {
  const minVisibleRows = options?.minVisibleRows ?? 1
  const maxVisibleRows = options?.maxVisibleRows ?? HOT_TABLE_MAX_VISIBLE_ROWS
  const extraVisibleRows = options?.extraVisibleRows ?? 0
  const visibleRows = Math.min(
    Math.max(rowCount + extraVisibleRows, minVisibleRows),
    maxVisibleRows,
  )
  return HOT_TABLE_HEADER_HEIGHT + visibleRows * HOT_TABLE_ROW_HEIGHT
}

function resolveInitialViewportWidth() {
  if (typeof window === 'undefined') return 0
  const visualWidth = window.visualViewport?.width ?? window.innerWidth
  return Math.max(0, Math.floor(visualWidth || 0))
}

function normalizeTextValue(value: unknown): string {
  return value == null ? '' : String(value)
}

function normalizeNumberLikeValue(value: unknown): string | number {
  if (value == null || value === '') return ''
  if (typeof value === 'number') return Number.isFinite(value) ? value : ''

  const text = String(value).trim()
  if (!text) return ''

  const numericValue = Number(text)
  return Number.isFinite(numericValue) ? numericValue : text
}

function toFiniteNumber(value: unknown): number | null {
  if (value == null || value === '') return null
  const numericValue = typeof value === 'number' ? value : Number(String(value).trim())
  return Number.isFinite(numericValue) ? numericValue : null
}

function resolveDefaultRefundAmount(refundAmount: unknown, remainingAmount: unknown): string | number {
  const normalizedRefundAmount = normalizeNumberLikeValue(refundAmount)
  const normalizedRemainingAmount = normalizeNumberLikeValue(remainingAmount)
  const remainingNumeric = toFiniteNumber(normalizedRemainingAmount)
  if (remainingNumeric == null) {
    return normalizedRefundAmount
  }

  const refundNumeric = toFiniteNumber(normalizedRefundAmount)
  if (normalizedRefundAmount === '' || refundNumeric === 0) {
    return normalizedRemainingAmount
  }

  return normalizedRefundAmount
}

function computeRemainingAmount(orderAmount: unknown, refundedAmount: unknown): string | number {
  const amount = toFiniteNumber(orderAmount)
  const refunded = toFiniteNumber(refundedAmount)
  if (amount == null || refunded == null) return ''
  return Math.max(amount - refunded, 0)
}

function isWechatFlowOrder(orderId: string): boolean {
  return /^\d{18,}$/.test(orderId)
}

function normalizeInputRow(row?: InputOrderRow | null): InputOrderRow {
  return {
    订单号: normalizeOrderId(row?.订单号),
    学员名称: normalizeTextValue(row?.学员名称).trim(),
  }
}

function normalizeQueryRow(row?: QueryOrderRow | null): QueryOrderRow {
  const normalized: QueryOrderRow = {
    学员名称: normalizeTextValue(row?.学员名称).trim(),
    微信支付订单号: normalizeOrderId(row?.微信支付订单号),
    商户订单号: normalizeOrderId(row?.商户订单号),
    订单金额: normalizeNumberLikeValue(row?.订单金额),
    已返款: normalizeNumberLikeValue(row?.已返款),
    剩余金额: '',
    退款额度: normalizeNumberLikeValue(row?.退款额度),
    退款原因: normalizeTextValue(row?.退款原因).trim(),
  }

  normalized.剩余金额 = computeRemainingAmount(normalized.订单金额, normalized.已返款)
  normalized.退款额度 = resolveDefaultRefundAmount(normalized.退款额度, normalized.剩余金额)
  return normalized
}

function normalizeRefundRow(row?: RefundResultRow | null): RefundResultRow {
  const normalized: RefundResultRow = {
    学员名称: normalizeTextValue(row?.学员名称).trim(),
    微信支付订单号: normalizeOrderId(row?.微信支付订单号),
    商户订单号: normalizeOrderId(row?.商户订单号),
    订单金额: normalizeNumberLikeValue(row?.订单金额),
    已返款: normalizeNumberLikeValue(row?.已返款),
    剩余金额: '',
    处理结果: normalizeTextValue(row?.处理结果).trim(),
  }

  normalized.剩余金额 = computeRemainingAmount(normalized.订单金额, normalized.已返款)
  return normalized
}

function hasNonEmptyCell(value: unknown): boolean {
  return String(value ?? '').trim() !== ''
}

function isMeaningfulInputRow(row: InputOrderRow): boolean {
  return INPUT_TABLE_COLUMNS.some((column) => hasNonEmptyCell(row[column]))
}

function isMeaningfulQueryRow(row: QueryOrderRow): boolean {
  return QUERY_TABLE_COLUMNS.some((column) => hasNonEmptyCell(row[column]))
}

function isMeaningfulRefundRow(row: RefundResultRow): boolean {
  return REFUND_TABLE_COLUMNS.some((column) => hasNonEmptyCell(row[column]))
}

function buildScopedStorageKey(scope: string): string | null {
  const prefix = ORDER_DRAFT_STORAGE_KEY_PREFIX
  const userId = props.userId
  if (typeof userId === 'number' && Number.isFinite(userId)) {
    return `${prefix}:${scope}:user:${userId}`
  }

  const username = (props.username || '').trim()
  if (username) {
    return `${prefix}:${scope}:username:${username}`
  }

  return null
}

function canUseLocalStorage() {
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined'
}

function clearDraftStorageKey(storageKey: string | null) {
  if (!storageKey || !canUseLocalStorage()) return
  window.localStorage.removeItem(storageKey)
}

function getInputHotInstance() {
  return inputHotTableRef.value?.hotInstance ?? null
}

function getQueryHotInstance() {
  return queryHotTableRef.value?.hotInstance ?? null
}

function getRefundHotInstance() {
  return refundHotTableRef.value?.hotInstance ?? null
}

function measureRenderedTableHeight(
  hot: Handsontable | null,
  options?: {
    minVisibleRows?: number
    extraVisibleRows?: number
  },
): number | null {
  if (!hot) return null

  const rowCount = hot.countRows()
  const minVisibleRows = options?.minVisibleRows ?? 1
  const extraVisibleRows = options?.extraVisibleRows ?? 0
  let totalHeight = HOT_TABLE_HEADER_HEIGHT + 2
  for (let rowIndex = 0; rowIndex < rowCount; rowIndex += 1) {
    totalHeight += hot.getRowHeight(rowIndex) ?? HOT_TABLE_ROW_HEIGHT
  }
  totalHeight += extraVisibleRows * HOT_TABLE_ROW_HEIGHT
  const minimumHeight = HOT_TABLE_HEADER_HEIGHT + 2 + minVisibleRows * HOT_TABLE_ROW_HEIGHT
  return Math.max(totalHeight, minimumHeight)
}

function refreshInputTableHeight() {
  requestAnimationFrame(() => {
    inputMeasuredHeight.value = measureRenderedTableHeight(getInputHotInstance(), {
      minVisibleRows: INPUT_TABLE_MIN_VISIBLE_ROWS,
      extraVisibleRows: 1,
    })
  })
}

function refreshQueryTableHeight() {
  requestAnimationFrame(() => {
    queryMeasuredHeight.value = measureRenderedTableHeight(getQueryHotInstance(), {
      minVisibleRows: QUERY_TABLE_MIN_VISIBLE_ROWS,
    })
  })
}

function updateOrderViewportWidth() {
  if (typeof window === 'undefined') return

  const elementWidth = pageRootRef.value?.clientWidth ?? 0
  const visualWidth = window.visualViewport?.width ?? window.innerWidth
  viewportWidth.value = Math.floor(elementWidth || visualWidth || 0)
}

function refreshOrderTableLayouts() {
  void nextTick(() => {
    requestAnimationFrame(() => {
      getInputHotInstance()?.render()
      getQueryHotInstance()?.render()
      getRefundHotInstance()?.render()
      refreshInputTableHeight()
      refreshQueryTableHeight()
    })
  })
}

function setupOrderViewportObserver() {
  if (typeof window === 'undefined') return

  updateOrderViewportWidth()
  window.addEventListener('resize', updateOrderViewportWidth, { passive: true })
  window.visualViewport?.addEventListener('resize', updateOrderViewportWidth, { passive: true })

  if (typeof ResizeObserver !== 'undefined' && pageRootRef.value) {
    orderResizeObserver = new ResizeObserver(updateOrderViewportWidth)
    orderResizeObserver.observe(pageRootRef.value)
  }
}

function cleanupOrderViewportObserver() {
  if (typeof window === 'undefined') return

  window.removeEventListener('resize', updateOrderViewportWidth)
  window.visualViewport?.removeEventListener('resize', updateOrderViewportWidth)
  orderResizeObserver?.disconnect()
  orderResizeObserver = null
}

function syncInputRowsFromGrid() {
  const hot = getInputHotInstance()
  if (!hot) return inputRows.value

  const sourceRows = hot.getSourceData() as InputOrderRow[]
  inputRows.value = sourceRows.map(normalizeInputRow)
  return inputRows.value
}

function syncQueryRowsFromGrid() {
  const hot = getQueryHotInstance()
  if (!hot) return queryRows.value

  const sourceRows = hot.getSourceData() as QueryOrderRow[]
  queryRows.value = sourceRows.map(normalizeQueryRow)
  return queryRows.value
}

function syncRefundRowsFromGrid() {
  const hot = getRefundHotInstance()
  if (!hot) return refundRows.value

  const sourceRows = hot.getSourceData() as RefundResultRow[]
  refundRows.value = sourceRows.map(normalizeRefundRow)
  return refundRows.value
}

function loadInputRowsToGrid(nextRows: InputOrderRow[]) {
  const normalizedRows = nextRows.length ? nextRows.map(normalizeInputRow) : [createEmptyInputRow()]
  inputRows.value = normalizedRows

  const hot = getInputHotInstance()
  if (hot) {
    hot.loadData(normalizedRows, 'external-update')
    hot.render()
  }
}

function loadQueryRowsToGrid(nextRows: QueryOrderRow[]) {
  const normalizedRows = nextRows.map(normalizeQueryRow)
  queryRows.value = normalizedRows

  const hot = getQueryHotInstance()
  if (hot) {
    hot.loadData(normalizedRows, 'external-update')
    hot.render()
  }
}

function loadRefundRowsToGrid(nextRows: RefundResultRow[]) {
  const normalizedRows = nextRows.map(normalizeRefundRow)
  refundRows.value = normalizedRows

  const hot = getRefundHotInstance()
  if (hot) {
    hot.loadData(normalizedRows, 'external-update')
    hot.render()
  }
}

function commitPendingInputEdit() {
  const hot = getInputHotInstance()
  if (!hot) return

  const editor = (hot as any).getActiveEditor?.()
  editor?.finishEditing?.(false)
  syncInputRowsFromGrid()
}

function commitPendingQueryEdit() {
  const hot = getQueryHotInstance()
  if (!hot) return

  const editor = (hot as any).getActiveEditor?.()
  editor?.finishEditing?.(false)
  syncQueryRowsFromGrid()
}

function persistInputDraftRows() {
  const storageKey = inputDraftStorageKey.value
  if (!storageKey || !canUseLocalStorage()) return

  const normalizedRows = inputRows.value.map(normalizeInputRow)
  if (!normalizedRows.some(isMeaningfulInputRow)) {
    window.localStorage.removeItem(storageKey)
    return
  }

  try {
    window.localStorage.setItem(storageKey, JSON.stringify(normalizedRows))
  } catch (error) {
    console.warn('Failed to persist attendance order input draft', error)
  }
}

function persistQueryDraftRows() {
  const storageKey = queryDraftStorageKey.value
  if (!storageKey || !canUseLocalStorage()) return

  const normalizedRows = queryRows.value.map(normalizeQueryRow)
  if (!normalizedRows.some(isMeaningfulQueryRow)) {
    window.localStorage.removeItem(storageKey)
    return
  }

  try {
    window.localStorage.setItem(storageKey, JSON.stringify(normalizedRows))
  } catch (error) {
    console.warn('Failed to persist attendance order query draft', error)
  }
}

function persistRefundDraftRows() {
  const storageKey = refundDraftStorageKey.value
  if (!storageKey || !canUseLocalStorage()) return

  const normalizedRows = refundRows.value.map(normalizeRefundRow)
  if (!normalizedRows.some(isMeaningfulRefundRow)) {
    window.localStorage.removeItem(storageKey)
    return
  }

  try {
    window.localStorage.setItem(storageKey, JSON.stringify(normalizedRows))
  } catch (error) {
    console.warn('Failed to persist attendance order refund draft', error)
  }
}

function restoreInputDraftRows(storageKey: string | null) {
  if (!storageKey || !canUseLocalStorage()) return
  if (restoredInputDraftStorageKey.value === storageKey) return

  try {
    const raw = window.localStorage.getItem(storageKey)
    if (!raw) {
      loadInputRowsToGrid([createEmptyInputRow()])
      restoredInputDraftStorageKey.value = storageKey
      return
    }

    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) {
      window.localStorage.removeItem(storageKey)
      loadInputRowsToGrid([createEmptyInputRow()])
      restoredInputDraftStorageKey.value = storageKey
      return
    }

    const normalizedRows = parsed
      .filter((item): item is InputOrderRow => !!item && typeof item === "object")
      .map(normalizeInputRow)
    loadInputRowsToGrid(normalizedRows.length ? normalizedRows : [createEmptyInputRow()])
  } catch (error) {
    console.warn('Failed to restore attendance order input draft', error)
    window.localStorage.removeItem(storageKey)
    loadInputRowsToGrid([createEmptyInputRow()])
  } finally {
    restoredInputDraftStorageKey.value = storageKey
  }
}

function restoreQueryDraftRows(storageKey: string | null) {
  if (!storageKey || !canUseLocalStorage()) return
  if (restoredQueryDraftStorageKey.value === storageKey) return

  try {
    const raw = window.localStorage.getItem(storageKey)
    if (!raw) {
      loadQueryRowsToGrid([])
      restoredQueryDraftStorageKey.value = storageKey
      return
    }

    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) {
      window.localStorage.removeItem(storageKey)
      loadQueryRowsToGrid([])
      restoredQueryDraftStorageKey.value = storageKey
      return
    }

    const normalizedRows = parsed
      .filter((item): item is QueryOrderRow => !!item && typeof item === "object")
      .map(normalizeQueryRow)
    loadQueryRowsToGrid(normalizedRows)
  } catch (error) {
    console.warn('Failed to restore attendance order query draft', error)
    window.localStorage.removeItem(storageKey)
    loadQueryRowsToGrid([])
  } finally {
    restoredQueryDraftStorageKey.value = storageKey
  }
}

function restoreRefundDraftRows(storageKey: string | null) {
  if (!storageKey || !canUseLocalStorage()) return
  if (restoredRefundDraftStorageKey.value === storageKey) return

  try {
    const raw = window.localStorage.getItem(storageKey)
    if (!raw) {
      loadRefundRowsToGrid([])
      restoredRefundDraftStorageKey.value = storageKey
      return
    }

    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) {
      window.localStorage.removeItem(storageKey)
      loadRefundRowsToGrid([])
      restoredRefundDraftStorageKey.value = storageKey
      return
    }

    const normalizedRows = parsed
      .filter((item): item is RefundResultRow => !!item && typeof item === "object")
      .map(normalizeRefundRow)
    loadRefundRowsToGrid(normalizedRows)
  } catch (error) {
    console.warn('Failed to restore attendance order refund draft', error)
    window.localStorage.removeItem(storageKey)
    loadRefundRowsToGrid([])
  } finally {
    restoredRefundDraftStorageKey.value = storageKey
  }
}

function mapInspectPayloadRow(row: InputOrderRow): AttendanceOrderRow {
  const orderId = normalizeOrderId(row.订单号)
  const isWechatId = isWechatFlowOrder(orderId)

  return {
    学员名称: row.学员名称,
    微信支付订单号: isWechatId ? orderId : '',
    商户订单号: isWechatId ? '' : orderId,
    订单金额: '',
    已返款: '',
    退款原因: '',
    退款额度: '',
    执行退款: '',
  }
}

function mapQueryRowFromBackend(row: AttendanceOrderRow): QueryOrderRow {
  return normalizeQueryRow({
    学员名称: normalizeTextValue(row.学员名称),
    微信支付订单号: normalizeTextValue(row.微信支付订单号),
    商户订单号: normalizeTextValue(row.商户订单号),
    订单金额: normalizeNumberLikeValue(row.订单金额),
    已返款: normalizeNumberLikeValue(row.已返款),
    剩余金额: '',
    退款额度: normalizeNumberLikeValue(row.退款额度),
    退款原因: normalizeTextValue(row.退款原因),
  })
}

function mapRefundRowFromBackend(row: AttendanceOrderRow): RefundResultRow {
  const fallbackResult = typeof row.订单金额 === 'string' && toFiniteNumber(row.订单金额) == null
    ? row.订单金额
    : ''

  return normalizeRefundRow({
    学员名称: normalizeTextValue(row.学员名称),
    微信支付订单号: normalizeTextValue(row.微信支付订单号),
    商户订单号: normalizeTextValue(row.商户订单号),
    订单金额: normalizeNumberLikeValue(row.订单金额),
    已返款: normalizeNumberLikeValue(row.已返款),
    剩余金额: '',
    处理结果: normalizeTextValue(row.执行退款 || fallbackResult),
  })
}

function mapRefundPayloadRow(row: QueryOrderRow): AttendanceOrderRow {
  return {
    学员名称: row.学员名称,
    微信支付订单号: normalizeOrderId(row.微信支付订单号),
    商户订单号: normalizeOrderId(row.商户订单号),
    订单金额: row.订单金额,
    已返款: row.已返款,
    退款原因: row.退款原因,
    退款额度: row.退款额度,
    执行退款: '',
  }
}

function validateRefundRows(rows: QueryOrderRow[]): string | null {
  for (const row of rows) {
    const orderAmount = toFiniteNumber(row.订单金额)
    const refundedAmount = toFiniteNumber(row.已返款)
    if (orderAmount == null || refundedAmount == null) {
      return '查询结果里有未成功识别的订单，不能直接执行退款'
    }

    const remainingAmount = Math.max(orderAmount - refundedAmount, 0)
    if (row.退款额度 !== '') {
      const refundAmount = toFiniteNumber(row.退款额度)
      if (refundAmount == null) {
        return '退款额度必须是数字'
      }
    }
  }

  return null
}

function queryCells(_row: number, _column: number, prop: string | number): CellMeta {
  const cellProperties: CellMeta = {}
  if (QUERY_READONLY_COLUMNS.has(String(prop))) {
    cellProperties.readOnly = true
    cellProperties.className = 'htDimmed hot-readonly-cell'
  }
  return cellProperties
}

function refundCells(_row: number, _column: number, prop: string | number): CellMeta {
  const cellProperties: CellMeta = {}
  if (REFUND_READONLY_COLUMNS.has(String(prop))) {
    cellProperties.readOnly = true
    cellProperties.className = 'htDimmed hot-readonly-cell'
  }
  return cellProperties
}

function handleInputAfterChange(_changes: unknown, source?: string) {
  if (source === 'loadData' || source === 'external-update') return
  syncInputRowsFromGrid()
}

function handleInputAfterRender() {
  refreshInputTableHeight()
  if (!bootPerfInputRenderMarked) {
    bootPerfInputRenderMarked = true
    markBootPerf('attendance-orders.input-table.rendered', {
      rows: inputRows.value.length,
    })
  }
}

function handleInputAfterCreateRow() {
  syncInputRowsFromGrid()
  refreshInputTableHeight()
}

function handleInputAfterRemoveRow() {
  syncInputRowsFromGrid()
  if (!inputRows.value.length) {
    loadInputRowsToGrid([createEmptyInputRow()])
  }
  refreshInputTableHeight()
}

function handleQueryAfterChange(_changes: unknown, source?: string) {
  if (source === 'loadData' || source === 'external-update') return
  syncQueryRowsFromGrid()
}

function handleQueryAfterRender() {
  refreshQueryTableHeight()
}

function handleRefundAfterChange(_changes: unknown, source?: string) {
  if (source === 'loadData' || source === 'external-update') return
  syncRefundRowsFromGrid()
}

async function confirmRefundExecution(rowCount: number): Promise<boolean> {
  const confirmationSteps = [
    {
      title: '第一次确认',
      message: `将对 ${rowCount} 条订单发起真实退款。退款会直接作用到真实订单，请先核对订单号、退款额度和退款原因。`,
      confirmButtonText: '继续确认',
    },
    {
      title: '第二次确认',
      message: '最后确认：点击后会立即开始执行退款，当前页面无法撤销。只有在你已经确认无误时才继续。',
      confirmButtonText: '确定执行',
    },
  ] as const

  for (const step of confirmationSteps) {
    if (!props.active || props.signal.aborted) return false
    try {
      await ElMessageBox.confirm(step.message, step.title, {
        type: 'warning',
        showCancelButton: true,
        confirmButtonText: step.confirmButtonText,
        cancelButtonText: '取消',
        confirmButtonClass: 'refund-safety-confirm-button',
        cancelButtonClass: 'refund-safety-cancel-button',
        customClass: 'refund-safety-dialog',
        closeOnClickModal: false,
        closeOnPressEscape: false,
        showClose: false,
        autofocus: false,
      })
    } catch {
      return false
    }
  }

  return true
}

async function queryOrders() {
  if (!props.active || props.signal.aborted || querying.value || refunding.value || confirmingRefund.value) return
  if (!currentExecutionDevice.value?.entry_id) {
    ElMessage.warning('请先去考勤配置里设置全局执行设备')
    return
  }

  commitPendingInputEdit()
  const candidateRows = syncInputRowsFromGrid().map(normalizeInputRow).filter(isMeaningfulInputRow)
  if (!candidateRows.length) {
    ElMessage.warning('请先录入至少一行订单')
    return
  }

  if (candidateRows.some((row) => !normalizeOrderId(row.订单号))) {
    ElMessage.warning('查询输入里有未填写订单号的行')
    return
  }

  querying.value = true
  try {
    const result = await executeAttendanceOrder({
      action: 'inspect',
      rows: candidateRows.map(mapInspectPayloadRow),
      order_lookup_mode: currentOrderLookupMode.value,
    })
    if (props.signal.aborted) return
    loadQueryRowsToGrid(result.rows.map(mapQueryRowFromBackend))
    loadRefundRowsToGrid([])
    emit('refreshHistory')
    ElMessage.success('订单状态已刷新')
  } catch (error: any) {
    if (!props.signal.aborted) ElMessage.error(error.response?.data?.detail || '订单查询失败')
  } finally {
    querying.value = false
  }
}

async function clearOrderPageData() {
  if (!props.active || props.signal.aborted || !hasOrderPageData.value || querying.value || refunding.value || confirmingRefund.value || confirmingClear.value) return

  confirmingClear.value = true
  try {
    await ElMessageBox.confirm('清空当前查询输入、查询结果和退款结果？退款历史不会删除。', '清空数据', {
      type: 'warning',
      confirmButtonText: '清空',
      cancelButtonText: '取消',
    })
  } catch {
    return
  } finally {
    confirmingClear.value = false
  }

  if (!props.active || props.signal.aborted) return
  commitPendingInputEdit()
  commitPendingQueryEdit()
  clearDraftStorageKey(inputDraftStorageKey.value)
  clearDraftStorageKey(queryDraftStorageKey.value)
  clearDraftStorageKey(refundDraftStorageKey.value)
  loadInputRowsToGrid([createEmptyInputRow()])
  loadQueryRowsToGrid([])
  loadRefundRowsToGrid([])
  ElMessage.success('当前订单页数据已清空')
}

async function refundOrders() {
  if (!props.active || props.signal.aborted || querying.value || refunding.value || confirmingRefund.value) return
  if (!currentExecutionDevice.value?.entry_id) {
    ElMessage.warning('请先去考勤配置里设置全局执行设备')
    return
  }

  commitPendingQueryEdit()
  const candidateRows = syncQueryRowsFromGrid().map(normalizeQueryRow).filter(isMeaningfulQueryRow)
  if (!candidateRows.length) {
    ElMessage.warning('请先查询订单，再执行退款')
    return
  }

  const validationError = validateRefundRows(candidateRows)
  if (validationError) {
    ElMessage.warning(validationError)
    return
  }

  confirmingRefund.value = true
  let confirmed: boolean
  try {
    confirmed = await confirmRefundExecution(candidateRows.length)
  } finally {
    confirmingRefund.value = false
  }
  if (!confirmed || !props.active || props.signal.aborted) return

  refunding.value = true
  refundErrorMessage.value = ''
  try {
    const result = await executeAttendanceOrder({
      action: 'refund',
      rows: candidateRows.map(mapRefundPayloadRow),
      order_lookup_mode: currentOrderLookupMode.value,
    })
    if (props.signal.aborted) return
    loadQueryRowsToGrid(result.rows.map(mapQueryRowFromBackend))
    loadRefundRowsToGrid(result.rows.map(mapRefundRowFromBackend))
    emit('refreshHistory')
    refundErrorMessage.value = ''
    ElMessage.success('退款流程已执行')
  } catch (error: any) {
    if (props.signal.aborted) return
    const detail = error.response?.data?.detail || '退款任务执行失败'
    refundErrorMessage.value = detail
    ElMessage.error(detail)
  } finally {
    refunding.value = false
  }
}

watch(
  inputRows,
  () => {
    persistInputDraftRows()
  },
  { deep: true }
)

watch(
  queryRows,
  () => {
    persistQueryDraftRows()
  },
  { deep: true }
)

watch(
  refundRows,
  () => {
    persistRefundDraftRows()
  },
  { deep: true }
)

watch(
  inputDraftStorageKey,
  (storageKey) => {
    if (!storageKey) return
    restoreInputDraftRows(storageKey)
  },
  { immediate: true }
)

watch(queryDraftStorageKey, restoreQueryDraftRows, { immediate: true })
watch(refundDraftStorageKey, restoreRefundDraftRows, { immediate: true })
watch([orderContentWidth, isCompactViewport], refreshOrderTableLayouts)
watch(() => props.active, active => {
  if (active) void nextTick(() => {
    updateOrderViewportWidth()
    refreshOrderTableLayouts()
  })
  else closeExecutionDialog()
})

function closeExecutionDialog() {
  if (confirmingRefund.value || confirmingClear.value) ElMessageBox.close()
}

onMounted(() => {
  markBootPerf('attendance-orders.execution.mounted')
  setupOrderViewportObserver()
})

onBeforeUnmount(() => {
  closeExecutionDialog()
  cleanupOrderViewportObserver()
})
</script>

<template>
  <div ref="pageRootRef" class="orders-layout">
    <section class="panel-card">
      <div class="panel-header">
        <h2>查询输入</h2>
      </div>

      <div class="sheet-frame">
        <HotTable
          ref="inputHotTableRef"
          :data="inputRows"
          :language="'zh-CN'"
          :columns="inputColumns"
          :col-headers="INPUT_TABLE_HEADERS"
          :col-widths="inputColWidths"
          :column-header-height="HOT_TABLE_HEADER_HEIGHT"
          :row-headers="true"
          :row-header-width="tableRowHeaderWidth"
          :manual-column-resize="true"
          :auto-column-size="false"
          :manual-row-resize="true"
          :copy-paste="true"
          :context-menu="true"
          :auto-row-size="false"
          :min-spare-rows="1"
          :render-all-rows="true"
          :stretch-h="inputTableStretchMode"
          :height="inputTableHeight"
          :auto-wrap-row="true"
          :auto-wrap-col="true"
          :selection-mode="'multiple'"
          :outside-click-deselects="false"
          :theme-name="'ht-theme-main'"
          :license-key="'non-commercial-and-evaluation'"
          :after-change="handleInputAfterChange"
          :after-create-row="handleInputAfterCreateRow"
          :after-remove-row="handleInputAfterRemoveRow"
          :after-render="handleInputAfterRender"
        />
      </div>

      <div class="section-action-row">
        <el-button :icon="Delete" :disabled="!hasOrderPageData || querying || refunding || confirmingRefund" @click="clearOrderPageData">
          清空数据
        </el-button>
        <el-button type="primary" :icon="Search" :disabled="refunding || confirmingRefund" :loading="props.configLoading || querying" @click="queryOrders">
          查询已返款
        </el-button>
      </div>
    </section>

    <section v-if="hasQueryRows" class="panel-card">
      <div class="panel-header">
        <h2>查询结果</h2>
      </div>

      <div class="sheet-frame">
        <HotTable
          ref="queryHotTableRef"
          :data="queryRows"
          :language="'zh-CN'"
          :columns="queryColumns"
          :col-headers="QUERY_TABLE_HEADERS"
          :col-widths="queryColWidths"
          :column-header-height="HOT_TABLE_HEADER_HEIGHT"
          :row-headers="true"
          :row-header-width="tableRowHeaderWidth"
          :manual-column-resize="true"
          :auto-column-size="false"
          :manual-row-resize="true"
          :copy-paste="true"
          :context-menu="true"
          :auto-row-size="false"
          :min-spare-rows="0"
          :render-all-rows="true"
          :stretch-h="dataTableStretchMode"
          :height="queryTableHeight"
          :auto-wrap-row="true"
          :auto-wrap-col="true"
          :selection-mode="'multiple'"
          :outside-click-deselects="false"
          :theme-name="'ht-theme-main'"
          :license-key="'non-commercial-and-evaluation'"
          :cells="queryCells"
          :after-change="handleQueryAfterChange"
          :after-render="handleQueryAfterRender"
        />
      </div>

      <div class="section-action-row">
        <el-button type="danger" :icon="VideoPlay" :disabled="querying || confirmingRefund" :loading="refunding" @click="refundOrders">执行退款</el-button>
      </div>

      <el-alert
        v-if="refundErrorMessage"
        class="refund-error-alert"
        type="error"
        :title="refundErrorMessage"
        show-icon
        closable
        @close="refundErrorMessage = ''"
      />
    </section>

    <section v-if="hasRefundRows" class="panel-card">
      <div class="panel-header">
        <h2>退款结果</h2>
      </div>

      <div class="sheet-frame">
        <HotTable
          ref="refundHotTableRef"
          :data="refundRows"
          :language="'zh-CN'"
          :columns="refundColumns"
          :col-headers="REFUND_TABLE_HEADERS"
          :col-widths="refundColWidths"
          :column-header-height="HOT_TABLE_HEADER_HEIGHT"
          :row-headers="true"
          :row-header-width="tableRowHeaderWidth"
          :manual-column-resize="true"
          :auto-column-size="false"
          :manual-row-resize="true"
          :copy-paste="true"
          :context-menu="true"
          :min-spare-rows="0"
          :stretch-h="dataTableStretchMode"
          :height="refundTableHeight"
          :auto-wrap-row="true"
          :auto-wrap-col="true"
          :selection-mode="'multiple'"
          :outside-click-deselects="false"
          :theme-name="'ht-theme-main'"
          :license-key="'non-commercial-and-evaluation'"
          :cells="refundCells"
          :after-change="handleRefundAfterChange"
        />
      </div>
    </section>

  </div>
</template>

<style scoped>
.orders-layout {
  display: flex;
  flex-direction: column;
  gap: 20px;
  min-width: 0;
}

.panel-card {
  padding: 24px;
  border-radius: 22px;
  background: #fffaf2;
  border: 1px solid rgba(122, 93, 56, 0.14);
  box-shadow: 0 12px 28px rgba(68, 48, 26, 0.08);
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 18px;
}

.panel-header h2 {
  margin: 0;
  font-size: 22px;
  color: #322719;
}

.section-action-row {
  display: flex;
  justify-content: flex-start;
  margin-top: 14px;
}

.sheet-frame {
  width: 100%;
  min-width: 0;
  overflow-x: auto;
  overflow-y: visible;
  border-radius: 18px;
  border: 1px solid rgba(133, 100, 59, 0.14);
  background: rgba(255, 253, 248, 0.95);
  -webkit-overflow-scrolling: touch;
}

.sheet-frame :deep(.handsontable) {
  font-size: 14px;
}

.sheet-frame :deep(.htCore td),
.sheet-frame :deep(.htCore th) {
  vertical-align: middle;
}

.sheet-frame :deep(.htCore thead th) {
  height: 42px;
  padding: 0 4px;
  white-space: normal;
}

.sheet-frame :deep(.htCore thead th .relative) {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 42px;
}

.sheet-frame :deep(.htCore thead th .colHeader) {
  display: block;
  max-width: 100%;
  color: #4f3c25;
  font-size: 12px;
  font-weight: 700;
  line-height: 1.25;
  overflow: visible;
  text-align: center;
  text-overflow: clip;
  white-space: normal;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.sheet-frame :deep(td.hot-readonly-cell) {
  color: #6a5536;
  background: rgba(219, 194, 146, 0.1);
}

@media (max-width: 640px) {
  .orders-layout {
    gap: 12px;
  }

  .panel-card {
    padding: 12px;
    border-radius: 16px;
    box-shadow: 0 8px 18px rgba(68, 48, 26, 0.06);
  }

  .panel-header {
    margin-bottom: 10px;
  }

  .panel-header h2 {
    font-size: 20px;
  }

  .section-action-row {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
    margin-top: 10px;
  }

  .section-action-row :deep(.el-button) {
    width: 100%;
    min-height: 38px;
    margin: 0;
    padding: 8px 10px;
  }

  .sheet-frame {
    border-radius: 12px;
  }

  .sheet-frame :deep(.handsontable) {
    font-size: 13px;
  }

  .sheet-frame :deep(.htCore td),
  .sheet-frame :deep(.htCore tbody th) {
    height: 26px;
    padding: 0 4px;
    line-height: 1.25;
  }

  .sheet-frame :deep(.htCore thead th),
  .sheet-frame :deep(.htCore thead th .relative) {
    height: 42px;
  }

  .sheet-frame :deep(.htCore td) {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .sheet-frame :deep(.htCore th) {
    white-space: normal;
  }

}

:global(.refund-safety-dialog) {
  border-radius: 18px;
  border: 1px solid rgba(133, 100, 59, 0.16);
}

:global(.refund-safety-dialog .el-message-box__title) {
  color: #322719;
}

:global(.refund-safety-dialog .el-message-box__message) {
  color: #5f4a30;
  line-height: 1.7;
}

:global(.refund-safety-confirm-button.el-button) {
  background: #fffaf2;
  border-color: rgba(133, 100, 59, 0.24);
  color: #6a5536;
  box-shadow: none;
}

:global(.refund-safety-confirm-button.el-button:hover) {
  background: #f7efe0;
  border-color: rgba(133, 100, 59, 0.34);
  color: #4f3c25;
}

:global(.refund-safety-confirm-button.el-button:focus-visible) {
  outline: 2px solid rgba(133, 100, 59, 0.28);
  outline-offset: 2px;
}

:global(.refund-safety-cancel-button.el-button) {
  background: #cb8f34;
  border-color: #cb8f34;
  color: #fffaf2;
  box-shadow: 0 10px 18px rgba(203, 143, 52, 0.22);
}

:global(.refund-safety-cancel-button.el-button:hover) {
  background: #b97e26;
  border-color: #b97e26;
  color: #fffdf8;
}

:global(.refund-safety-cancel-button.el-button:focus-visible) {
  outline: 2px solid rgba(203, 143, 52, 0.35);
  outline-offset: 2px;
}
</style>
