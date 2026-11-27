import type Handsontable from 'handsontable/base'
import { executeAttendanceOrder, type AttendanceConfigResponse } from '@/api/attendance'
import { markBootPerf } from '@/utils/bootPerf'
import { createWorkspaceState } from '@/utils/workspaceState'
import { normalizeOrderId } from './orderDrafts'
import {
  createEmptyInputRow, isMeaningfulInputRow, isMeaningfulQueryRow, isMeaningfulRefundRow,
  mapInspectPayloadRow, mapQueryRowFromBackend, mapRefundPayloadRow, mapRefundRowFromBackend,
  normalizeInputRow, normalizeQueryRow, normalizeRefundRow, validateRefundRows,
  type InputOrderRow, type QueryOrderRow, type RefundResultRow,
} from './orderExecutionRows'

export interface OrderExecutionState {
  userId: number | undefined
  username: string | undefined
  config: AttendanceConfigResponse | null
  configLoading: boolean
  active: boolean
}

type TableKind = 'input' | 'query' | 'refund'
type Notice = { tone: 'success' | 'warning' | 'error'; text: string }
type Confirmation = { title: string; message: string; confirmButtonText: string; safety?: boolean }

const ORDER_DRAFT_STORAGE_KEY_PREFIX = 'attendance.orders.v2'
export const HOT_TABLE_HEADER_HEIGHT = 42
const HOT_TABLE_ROW_HEIGHT = 28
const HOT_TABLE_MAX_VISIBLE_ROWS = 12
const INPUT_TABLE_MIN_VISIBLE_ROWS = 6
const QUERY_TABLE_MIN_VISIBLE_ROWS = 4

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

/** Owns the editable table data, member-scoped drafts, and the refund confirmation sequence. */
export function createOrderExecutionController(
  initial: OrderExecutionState,
  signal: AbortSignal,
  refreshHistory: () => void,
) {
  const { cell: ref, computed, record, watch, afterUpdate, dispose: disposeState } = createWorkspaceState()
  const props = record(initial)
  const listeners = new Set<() => void>()
  const tables: Record<TableKind, Handsontable | null> = { input: null, query: null, refund: null }
  let pageRoot: HTMLElement | null = null
  let disposed = false
  let orderResizeObserver: ResizeObserver | null = null
  let bootPerfInputRenderMarked = false

  const querying = ref(false)
  const refunding = ref(false)
  const confirmingRefund = ref(false)
  const confirmingClear = ref(false)
  const viewportWidth = ref(resolveInitialViewportWidth())
  const inputMeasuredHeight = ref<number | null>(null)
  const queryMeasuredHeight = ref<number | null>(null)
  const inputRows = ref<InputOrderRow[]>([createEmptyInputRow()])
  const queryRows = ref<QueryOrderRow[]>([])
  const refundRows = ref<RefundResultRow[]>([])
  const refundErrorMessage = ref('')
  const notice = ref<Notice | null>(null)
  const confirmation = ref<Confirmation | null>(null)
  let resolveConfirmation: ((confirmed: boolean) => void) | undefined

  function showNotice(tone: Notice['tone'], text: string) {
    if (!disposed && !signal.aborted) notice.value = { tone, text }
  }

  function settleConfirmation(confirmed: boolean) {
    const resolve = resolveConfirmation
    resolveConfirmation = undefined
    confirmation.value = null
    resolve?.(confirmed)
  }

  function requestConfirmation(step: Confirmation): Promise<boolean> {
    if (disposed || signal.aborted || !props.active || resolveConfirmation) return Promise.resolve(false)
    return new Promise(resolve => {
      resolveConfirmation = resolve
      confirmation.value = step
    })
  }

  const orderContentWidth = computed(() => Math.max(280, Math.floor(viewportWidth.value || 0)))
  const isCompactViewport = computed(() => orderContentWidth.value <= 640)
  const tableRowHeaderWidth = computed(() => (isCompactViewport.value ? 36 : 50))
  const inputTableStretchMode = computed<'none' | 'all'>(() => (isCompactViewport.value ? 'all' : 'none'))
  const currentExecutionDevice = computed(() => props.config?.current_execution_device ?? null)
  const currentOrderLookupMode = computed(() => props.config?.service.order_lookup_mode || 'browser_only')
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
  const inputColWidths = computed<number[]>(() => {
    if (!isCompactViewport.value) {
      return [320, 180]
    }

    const orderColumnWidth = Math.max(178, Math.floor(editableTableContentWidth.value * 0.66))
    return [orderColumnWidth, Math.max(82, editableTableContentWidth.value - orderColumnWidth)]
  })
  const queryColWidths = computed<number[]>(() => {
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
  const refundColWidths = computed<number[]>(() => {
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


  function getInputHotInstance() { return tables.input }
  function getQueryHotInstance() { return tables.query }
  function getRefundHotInstance() { return tables.refund }

  function scheduleLayout(callback: () => void) {
    requestAnimationFrame(() => { if (!disposed && !signal.aborted) callback() })
  }

  function refreshInputTableHeight() {
    scheduleLayout(() => {
      inputMeasuredHeight.value = measureRenderedTableHeight(getInputHotInstance(), {
        minVisibleRows: INPUT_TABLE_MIN_VISIBLE_ROWS,
        extraVisibleRows: 1,
      })
    })
  }

  function refreshQueryTableHeight() {
    scheduleLayout(() => {
      queryMeasuredHeight.value = measureRenderedTableHeight(getQueryHotInstance(), {
        minVisibleRows: QUERY_TABLE_MIN_VISIBLE_ROWS,
      })
    })
  }

  function updateOrderViewportWidth() {
    if (typeof window === 'undefined') return

    const elementWidth = pageRoot?.clientWidth ?? 0
    const visualWidth = window.visualViewport?.width ?? window.innerWidth
    viewportWidth.value = Math.floor(elementWidth || visualWidth || 0)
  }

  function refreshOrderTableLayouts() {
    void afterUpdate(() => {
      scheduleLayout(() => {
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

    if (typeof ResizeObserver !== 'undefined' && pageRoot) {
      orderResizeObserver = new ResizeObserver(updateOrderViewportWidth)
      orderResizeObserver.observe(pageRoot)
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

    const editor = hot.getActiveEditor()
    editor?.finishEditing?.(false)
    syncInputRowsFromGrid()
  }

  function commitPendingQueryEdit() {
    const hot = getQueryHotInstance()
    if (!hot) return

    const editor = hot.getActiveEditor()
    editor?.finishEditing?.(false)
    syncQueryRowsFromGrid()
  }

  // Keep the exact storage keys and row normalization used by existing order drafts.
  function watchDraft<Row>(
    scope: TableKind,
    rows: { value: Row[] },
    normalize: (row?: Row | null) => Row,
    meaningful: (row: Row) => boolean,
    loadRows: (rows: Row[]) => void,
  ) {
    const key = computed(() => buildScopedStorageKey(scope))
    watch(key, storageKey => {
      if (!storageKey || !canUseLocalStorage()) return
      try {
        const raw = window.localStorage.getItem(storageKey)
        const value: unknown = raw ? JSON.parse(raw) : []
        if (!Array.isArray(value)) throw new Error('Invalid attendance order draft')
        loadRows(value.filter((item): item is Row => item !== null && typeof item === 'object').map(normalize))
      } catch (error) {
        console.warn('Failed to restore attendance order draft', error)
        clearDraftStorageKey(scope)
        loadRows([])
      }
    }, { immediate: true })
    watch(rows, value => {
      const storageKey = key.value
      if (!storageKey || signal.aborted || !canUseLocalStorage()) return
      const normalized = value.map(normalize)
      if (!normalized.some(meaningful)) {
        clearDraftStorageKey(scope)
        return
      }
      try {
        window.localStorage.setItem(storageKey, JSON.stringify(normalized))
      } catch (error) {
        console.warn('Failed to persist attendance order draft', error)
      }
    })
  }

  function clearDraftStorageKey(scope: TableKind) {
    const key = buildScopedStorageKey(scope)
    if (!key || !canUseLocalStorage()) return
    try { window.localStorage.removeItem(key) }
    catch (error) { console.warn('Failed to clear attendance order draft', error) }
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
      if (!(await requestConfirmation({ ...step, safety: true }))) return false
    }
    return true
  }

  async function queryOrders() {
    if (disposed || !props.active || signal.aborted || querying.value || refunding.value || confirmingRefund.value) return
    if (!currentExecutionDevice.value?.entry_id) {
      showNotice('warning', '请先去考勤配置里设置全局执行设备')
      return
    }

    commitPendingInputEdit()
    const candidateRows = syncInputRowsFromGrid().map(normalizeInputRow).filter(isMeaningfulInputRow)
    if (!candidateRows.length) {
      showNotice('warning', '请先录入至少一行订单')
      return
    }

    if (candidateRows.some((row) => !normalizeOrderId(row.订单号))) {
      showNotice('warning', '查询输入里有未填写订单号的行')
      return
    }

    querying.value = true
    try {
      const result = await executeAttendanceOrder({
        action: 'inspect',
        rows: candidateRows.map(mapInspectPayloadRow),
        order_lookup_mode: currentOrderLookupMode.value,
      })
      if (disposed || signal.aborted) return
      loadQueryRowsToGrid(result.rows.map(mapQueryRowFromBackend))
      loadRefundRowsToGrid([])
      refreshHistory()
      showNotice('success', '订单状态已刷新')
    } catch (error: any) {
      showNotice('error', error.response?.data?.detail || '订单查询失败')
    } finally {
      querying.value = false
    }
  }

  async function clearOrderPageData() {
    if (!props.active || signal.aborted || !hasOrderPageData.value || querying.value || refunding.value || confirmingRefund.value || confirmingClear.value) return

    confirmingClear.value = true
    try {
      if (!(await requestConfirmation({
        message: '清空当前查询输入、查询结果和退款结果？退款历史不会删除。',
        title: '清空数据',
        confirmButtonText: '清空',
      }))) return
    } finally {
      confirmingClear.value = false
    }

    if (disposed || !props.active || signal.aborted) return
    commitPendingInputEdit()
    commitPendingQueryEdit()
    clearDraftStorageKey('input')
    clearDraftStorageKey('query')
    clearDraftStorageKey('refund')
    loadInputRowsToGrid([createEmptyInputRow()])
    loadQueryRowsToGrid([])
    loadRefundRowsToGrid([])
    showNotice('success', '当前订单页数据已清空')
  }

  async function refundOrders() {
    if (!props.active || signal.aborted || querying.value || refunding.value || confirmingRefund.value) return
    if (!currentExecutionDevice.value?.entry_id) {
      showNotice('warning', '请先去考勤配置里设置全局执行设备')
      return
    }

    commitPendingQueryEdit()
    const candidateRows = syncQueryRowsFromGrid().map(normalizeQueryRow).filter(isMeaningfulQueryRow)
    if (!candidateRows.length) {
      showNotice('warning', '请先查询订单，再执行退款')
      return
    }

    const validationError = validateRefundRows(candidateRows)
    if (validationError) {
      showNotice('warning', validationError)
      return
    }

    confirmingRefund.value = true
    let confirmed: boolean
    try {
      confirmed = await confirmRefundExecution(candidateRows.length)
    } finally {
      confirmingRefund.value = false
    }
    if (!confirmed || disposed || !props.active || signal.aborted) return

    refunding.value = true
    refundErrorMessage.value = ''
    try {
      const result = await executeAttendanceOrder({
        action: 'refund',
        rows: candidateRows.map(mapRefundPayloadRow),
        order_lookup_mode: currentOrderLookupMode.value,
      })
      if (disposed || signal.aborted) return
      loadQueryRowsToGrid(result.rows.map(mapQueryRowFromBackend))
      loadRefundRowsToGrid(result.rows.map(mapRefundRowFromBackend))
      refreshHistory()
      refundErrorMessage.value = ''
      showNotice('success', '退款流程已执行')
    } catch (error: any) {
      if (disposed || signal.aborted) return
      const detail = error.response?.data?.detail || '退款任务执行失败'
      refundErrorMessage.value = detail
      showNotice('error', detail)
    } finally {
      refunding.value = false
    }
  }

  watchDraft('input', inputRows, normalizeInputRow, isMeaningfulInputRow, loadInputRowsToGrid)
  watchDraft('query', queryRows, normalizeQueryRow, isMeaningfulQueryRow, loadQueryRowsToGrid)
  watchDraft('refund', refundRows, normalizeRefundRow, isMeaningfulRefundRow, loadRefundRowsToGrid)
  watch([orderContentWidth, isCompactViewport], refreshOrderTableLayouts)

  const snapshot = computed(() => ({
    querying: querying.value,
    refunding: refunding.value,
    confirmingRefund: confirmingRefund.value,
    confirmingClear: confirmingClear.value,
    configLoading: props.configLoading,
    hasOrderPageData: hasOrderPageData.value,
    hasQueryRows: hasQueryRows.value,
    hasRefundRows: hasRefundRows.value,
    refundError: refundErrorMessage.value,
    notice: notice.value,
    confirmation: confirmation.value,
    rowHeaderWidth: tableRowHeaderWidth.value,
    input: { height: inputTableHeight.value, colWidths: inputColWidths.value, stretchH: inputTableStretchMode.value },
    query: { height: queryTableHeight.value, colWidths: queryColWidths.value, stretchH: 'none' as const },
    refund: { height: refundTableHeight.value, colWidths: refundColWidths.value, stretchH: 'none' as const },
  }))

  watch(snapshot, () => { for (const listener of listeners) listener() })

  return {
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    getSnapshot: () => snapshot.value,
    update(next: OrderExecutionState) {
      const wasActive = props.active
      Object.assign(props, next)
      if (wasActive && !next.active) settleConfirmation(false)
      if (!wasActive && next.active) {
        updateOrderViewportWidth()
        refreshOrderTableLayouts()
      }
    },
    observe(root: HTMLElement) {
      pageRoot = root
      markBootPerf('attendance-orders.execution.mounted')
      setupOrderViewportObserver()
    },
    getRows(kind: TableKind) {
      if (kind === 'input') return inputRows.value
      if (kind === 'query') return queryRows.value
      return refundRows.value
    },
    attachTable(kind: TableKind, table: Handsontable | null) {
      tables[kind] = table
      if (table && kind === 'input') refreshInputTableHeight()
      if (table && kind === 'query') refreshQueryTableHeight()
    },
    inputHooks: {
      afterChange: handleInputAfterChange,
      afterCreateRow: handleInputAfterCreateRow,
      afterRemoveRow: handleInputAfterRemoveRow,
      afterRender: handleInputAfterRender,
    },
    queryHooks: { afterChange: handleQueryAfterChange, afterRender: handleQueryAfterRender },
    refundHooks: { afterChange: handleRefundAfterChange },
    queryOrders, clearOrderPageData, refundOrders, settleConfirmation,
    clearRefundError() { refundErrorMessage.value = '' },
    dismissNotice(value: Notice) { if (notice.value === value) notice.value = null },
    dispose() {
      disposed = true
      settleConfirmation(false)
      cleanupOrderViewportObserver()
      listeners.clear()
      disposeState()
    },
  }
}
