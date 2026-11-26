
import {
  createFreebillApi,
  type FreebillDataset,
  cloneFreebillProgramChannel,
  createFreebillDateRangeRule,
  createFreebillIncludeAllProgram,
  normalizeFreebillProgramChannel,
  upsertFreebillDateRangeRule,
  type FreebillCategoryDimension,
  type FreebillCategoryPathItem,
  type FreebillCategoryStat,
  type FreebillCategoryBranchSortBy,
  type FreebillDashboard,
  type FreebillFilterOptions,
  type FreebillMonthlyTrendItem,
  type FreebillImportSource,
  type FreebillProgramChannel,
  type FreebillRecord,
  type FreebillSheetWorkbookSheet,
  type FreebillSheetWorkbook,
  type FreebillSortOrder,
  type FreebillStandardDirection,
  type FreebillStandardNature,
  type FreebillStatus,
  type FreebillTrendGranularity,
} from '@/api/freebill'
import type { FreebillRecordEditorView } from './FreebillRecordEditor'
import type { ManualOverrideValues } from './freebillManualOverrides'
import type { FreebillInterpretRuleOperations } from './interpretRuleDraft'
import {
  type CategoryBranchDetailView,
  type CategoryDetailSortState,
  type CategoryMatrixCell,
  type CategoryMatrixCellEntry,
  type CategoryMatrixRow,
  type CategoryTreeRow,
  type FreebillCategoriesProps,
} from './FreebillCategories'
import {
  FREEBILL_NATURE_DIRECTION_COLORS,
  FREEBILL_TREND_NATURES,
  formatTrendPeriod,
  type FreebillTrendView,
} from './trendPresentation'
import { FREEBILL_IMPORT_SOURCES, type FreebillToolbarView } from './FreebillToolbar'
import type { FreebillProgramBarProps } from './FreebillProgramBar'
import type { FreebillSheetPanelActions, FreebillSheetPanelView } from './FreebillSheetPanel'
import type { FreebillTrendActions } from './FreebillTrendPanel'
import type { NoteSheetNavigation } from '../../notes/components/noteSheetGridContract'
import { createSheetWorkspaceState } from '../../notes/components/sheetWorkspaceState'

type NoticeTone = 'success' | 'warning' | 'error'
export type FreebillNotice = { id: number; tone: NoticeTone; message: string; dialog?: HTMLDialogElement }

export function createFreebillWorkspaceController(dataset: FreebillDataset, sheetNavigation: NoteSheetNavigation) {
  const state = createSheetWorkspaceState()
  const { cell: ref, computed, watch } = state
  const notices = ref<FreebillNotice[]>([])
  const noticeTimers = new Map<number, number>()
  let noticeSequence = 0

  function notify(tone: NoticeTone, message: string, dialog?: HTMLDialogElement) {
    if (workspaceLifetime.signal.aborted) return
    const id = ++noticeSequence
    notices.value = [...notices.value, { id, tone, message, dialog: dialog?.open ? dialog : undefined }]
    noticeTimers.set(id, window.setTimeout(() => {
      noticeTimers.delete(id)
      notices.value = notices.value.filter(notice => notice.id !== id)
    }, 3000))
  }

  const workspaceLifetime = new AbortController()
  const {
    fetchFreebillStatus,
    fetchFreebillDashboardByProgram,
    fetchFreebillCategoryBranchRecords,
    fetchFreebillFilterOptions,
    fetchFreebillInterpretRules,
    saveFreebillInterpretRules,
    recomputeFreebillInterpretRules,
    saveFreebillRecordManualOverrides,
    saveFreebillCategoryBranchManualOverrides,
    clearFreebillRecordOverrides,
    importFreebillFiles,
    syncFreebillFromLocalWechat,
    fetchFreebillSheetWorkbook,
    refreshFreebillSheetWorkbook,
    resetFreebillDemo,
  } = createFreebillApi(dataset, workspaceLifetime.signal)
  const resettingDemo = ref(false)

  async function resetDemo() {
    resettingDemo.value = true
    try {
      await resetFreebillDemo()
      window.localStorage.removeItem(FREEBILL_FILTER_STATE_STORAGE_KEY)
      backendProgram.value = createFreebillIncludeAllProgram()
      persistedBackendProgram = cloneFreebillProgramChannel(backendProgram.value)
      frontendProgram.value = createDefaultPassThroughProgram()
      sheetViewProgram.value = createDefaultPassThroughProgram()
      categoryDimensions.value = [...DEFAULT_CATEGORY_DIMENSIONS]
      trendStandardNature.value = DEFAULT_TREND_STANDARD_NATURE
      trendGranularity.value = 'month'
      await refreshFreebillSheetWorkbook()
      await refreshAll()
      notify('success', '官方示例已恢复默认数据和解释规则')
    } catch (error) {
      showRequestError(error)
    } finally {
      resettingDemo.value = false
    }
  }

  type DateRange = {
    start: Date
    end: Date
  }

  const FREEBILL_SHEET_TABS = [
    { key: 'records', label: '账单明细', emptyText: '暂无账单明细' },
    { key: 'monthly', label: '月度汇总', emptyText: '暂无月度汇总' },
    { key: 'categories', label: '分类汇总', emptyText: '暂无分类汇总' },
    { key: 'raw-files', label: '原始文件', emptyText: '暂无原始文件' },
  ] as const
  type FreebillSheetTabKey = (typeof FREEBILL_SHEET_TABS)[number]['key']
  type CategoryBranchDetailState = CategoryBranchDetailView & {
    items: FreebillRecord[]
    sortBy: FreebillCategoryBranchSortBy
    sortOrder: FreebillSortOrder
  }
  type CategoryBranchRef = {
    path: FreebillCategoryPathItem[]
    label: string
    count: number
    value: number
    detailProgram?: FreebillProgramChannel
    detailKey?: string
  }
  type CategoryBranchRefOptions = Pick<CategoryBranchRef, 'detailProgram' | 'detailKey'> & {
    label?: string
  }
  const RECORD_SHEET_FILTER_FIELDS = [
    { value: '__all', label: '全部记录', mode: 'all' },
    { value: '交易时间', label: '交易时间', field: '交易时间', mode: 'date' },
    { value: '来源', label: '来源', field: '来源', mode: 'enum', enumKey: 'sources' },
    { value: '收支', label: '收支', field: '收支', mode: 'enum', enumKey: 'directions' },
    { value: '类型', label: '类型', field: '类型', mode: 'enum', enumKey: 'types' },
    { value: '分类', label: '分类', field: '分类', mode: 'enum', enumKey: 'categories' },
    { value: '__full_text', label: '全文搜索', mode: 'full_text' },
    { value: '交易对方', label: '交易对方', field: '交易对方', mode: 'text' },
    { value: '商品', label: '商品', field: '商品', mode: 'text' },
    { value: '金额', label: '金额', field: '金额', mode: 'number' },
    { value: '状态', label: '状态', field: '状态', mode: 'text' },
  ] as const
  const RECORD_SHEET_BACKEND_FIELD_MAP: Record<string, string> = {
    create_time: '交易时间',
    source: '来源',
    direction: '收支',
    standard_nature: '类型',
    type: '分类',
    counterparty: '交易对方',
    product_name: '商品',
    amount: '金额',
    status: '状态',
  }

  const DAY_MS = 24 * 60 * 60 * 1000
  const MIN_TREND_ZOOM_DAYS = 1
  const FREEBILL_FILTER_STATE_STORAGE_KEY = dataset === 'personal'
    ? 'codeyun.freebill.filterState.v1'
    : 'codeyun.freebill.demo.filterState.v1'
  const CATEGORY_MATRIX_DIMENSIONS: FreebillCategoryDimension[] = ['standard_nature', 'standard_direction', 'type', 'counterparty']
  const CATEGORY_MATRIX_DIRECTION_ORDER: FreebillStandardDirection[] = ['支出', '收入']
  const CATEGORY_MATRIX_DIRECTION_SORT_ORDER: string[] = ['支出', '收支', '收入']
  const CATEGORY_MATRIX_MERGED_DIRECTIONS: Record<string, string[]> = {
    支出: ['支出', '收支'],
  }
  const DEFAULT_CATEGORY_DIMENSIONS: FreebillCategoryDimension[] = CATEGORY_MATRIX_DIMENSIONS
  const CATEGORY_DIMENSION_LABELS: Record<FreebillCategoryDimension, string> = {
    standard_direction: '收支',
    standard_nature: '类型',
    type: '分类',
    counterparty: '交易对方',
  }
  const CATEGORY_DETAIL_PAGE_SIZE = 10
  const DEFAULT_TREND_STANDARD_NATURE: FreebillStandardNature = '常规'
  const CATEGORY_DETAIL_DEFAULT_SORT: CategoryDetailSortState = { field: 'amount', order: 'desc' }
  const CATEGORY_DETAIL_SORT_DEFAULT_ORDERS: Record<FreebillCategoryBranchSortBy, FreebillSortOrder> = {
    create_time: 'asc',
    source: 'asc',
    amount: 'desc',
    product_name: 'asc',
    remark: 'asc',
  }
  const CATEGORY_FALLBACK_DIRECTION_COLORS: Record<FreebillStandardDirection, string> = {
    支出: '#f8cbc5',
    收支: '#cbd5e1',
    收入: '#df8a82',
  }

  const loading = ref(false)
  const sheetWorkbookLoading = ref(false)
  const status = ref<FreebillStatus | null>(null)
  const dashboard = ref<FreebillDashboard | null>(null)
  const sheetWorkbook = ref<FreebillSheetWorkbook | null>(null)
  const sheetReloadToken = ref(0)
  const restoredFilterState = readFreebillFilterState()
  const backendProgram = ref<FreebillProgramChannel>(restoredFilterState?.backendProgram ?? createFreebillIncludeAllProgram())
  const frontendProgram = ref<FreebillProgramChannel>(restoredFilterState?.frontendProgram ?? createDefaultPassThroughProgram())
  const sheetViewProgram = ref<FreebillProgramChannel>(restoredFilterState?.sheetViewProgram ?? createDefaultPassThroughProgram())
  const categoryDimensions = ref<FreebillCategoryDimension[]>(restoredFilterState?.categoryDimensions ?? [...DEFAULT_CATEGORY_DIMENSIONS])
  const filterOptions = ref<FreebillFilterOptions>({
    sources: [],
    directions: [],
    types: [],
    categories: [],
  })
  const trendGranularity = ref<FreebillTrendGranularity>(restoredFilterState?.trendGranularity ?? 'month')
  const trendStandardNature = ref<FreebillStandardNature>(restoredFilterState?.trendStandardNature ?? DEFAULT_TREND_STANDARD_NATURE)
  const expandedCategoryKeys = ref<Set<string>>(new Set())
  const autoExpandedCategoryKeys = new Set<string>()
  const selectedCategoryBranch = ref<CategoryBranchRef | null>(null)
  const categoryDetailSort = ref<CategoryDetailSortState>({ ...CATEGORY_DETAIL_DEFAULT_SORT })
  const recordEditDialogVisible = ref(false)
  const recordEditSaving = ref(false)
  const recordEditTarget = ref<FreebillRecord | null>(null)
  const branchBatchEditDialogVisible = ref(false)
  const branchBatchEditSaving = ref(false)
  const branchBatchEditTarget = ref<CategoryBranchRef | null>(null)
  let trendZoomTimer: number | undefined
  let lastAppliedDefaultFrontendRangeKey = restoredFilterState?.lastAppliedDefaultFrontendRangeKey ?? ''
  let persistedBackendProgram = cloneFreebillProgramChannel(backendProgram.value)
  let suppressNextFrontendProgramQuery = false
  const categoryBranchDetailCache = new Map<string, CategoryBranchDetailState>()
  const categoryCacheVersion = ref(0)

  const selectedCategoryDetailState = computed(() => {
    const branch = selectedCategoryBranch.value
    if (!branch) return null
    return getCategoryDetailState(branch)
  })
  const emptyTrend: FreebillMonthlyTrendItem[] = []
  const trend = computed<FreebillTrendView>(() => ({
    items: dashboard.value?.monthly_trend ?? emptyTrend,
    granularity: trendGranularity.value,
    nature: trendStandardNature.value,
  }))
  const categoryTreeItems = computed(() => {
    const tree = dashboard.value?.category_tree ?? []
    if (tree.length) return tree
    return buildLegacyCategoryTree()
  })
  const categoryMatrixDirections = computed(() => {
    const directions: string[] = [...CATEGORY_MATRIX_DIRECTION_ORDER]
    const seen = new Set<string>(directions)
    const mergedDirections = new Set(Object.values(CATEGORY_MATRIX_MERGED_DIRECTIONS).flat())
    categoryTreeItems.value.forEach((natureItem) => {
      getCategoryChildren(natureItem).forEach((directionItem) => {
        const direction = String(directionItem.name || '').trim()
        if (mergedDirections.has(direction)) return
        if (!direction || seen.has(direction)) return
        directions.push(direction)
        seen.add(direction)
      })
    })
    const priority = new Map(CATEGORY_MATRIX_DIRECTION_SORT_ORDER.map((direction, index) => [direction, index]))
    return directions.sort((left, right) => (
      (priority.get(left) ?? CATEGORY_MATRIX_DIRECTION_SORT_ORDER.length) -
      (priority.get(right) ?? CATEGORY_MATRIX_DIRECTION_SORT_ORDER.length) ||
      left.localeCompare(right, 'zh-Hans-CN')
    ))
  })
  const categoryMatrixRows = computed<CategoryMatrixRow[]>(() => (
    categoryTreeItems.value.map((natureItem) => {
      const naturePath = resolveCategoryItemPath(natureItem, [], 0)
      const directionItems = getCategoryChildren(natureItem)
      const directionItemMap = new Map(directionItems.map((item) => [String(item.name || '').trim(), item]))
      const cells = categoryMatrixDirections.value.map((direction): CategoryMatrixCell => {
        const mergedDirections = CATEGORY_MATRIX_MERGED_DIRECTIONS[direction] ?? [direction]
        const entries = mergedDirections
          .map((entryDirection): CategoryMatrixCellEntry | null => {
            const directionItem = directionItemMap.get(entryDirection) ?? null
            if (!directionItem) return null
            const path = resolveCategoryItemPath(directionItem, naturePath, 1)
            return {
              key: `${getCategoryPathKey(naturePath)}/${entryDirection}`,
              direction: entryDirection,
              item: directionItem,
              path,
              value: Number(directionItem.value || 0),
              rows: buildCategoryTreeRows(getCategoryChildren(directionItem), path),
            }
          })
          .filter((entry): entry is CategoryMatrixCellEntry => Boolean(entry))
        return {
          key: `${getCategoryPathKey(naturePath)}/${direction}`,
          entries,
        }
      })
      return {
        key: getCategoryPathKey(naturePath),
        nature: natureItem.name,
        item: natureItem,
        path: naturePath,
        value: Number(natureItem.value || 0),
        cells,
      }
    })
  ))
  const maxCategoryMatrixReferenceValue = computed(() => {
    const primaryValues = categoryMatrixRows.value
      .filter((row) => !isFlowNature(row.nature))
      .map((row) => Math.abs(row.value))
    const values = primaryValues.length
      ? primaryValues
      : categoryMatrixRows.value.map((row) => Math.abs(row.value))
    return Math.max(0, ...values)
  })
  const selectedCategoryPathDimensions = computed(() => (
    new Set((selectedCategoryBranch.value?.path ?? []).map((item) => item.dimension))
  ))
  const categoryDetailContextColumns = computed(() => {
    const hiddenDimensions = selectedCategoryPathDimensions.value
    return [
      { key: 'standard_direction', dimension: 'standard_direction', label: '收支', value: (record: FreebillRecord) => getRecordStandardDirectionLabel(record) } as const,
      { key: 'standard_nature', dimension: 'standard_nature', label: '类型', value: (record: FreebillRecord) => record.standard_nature } as const,
      { key: 'type', dimension: 'type', label: '分类', value: (record: FreebillRecord) => record.type } as const,
      { key: 'counterparty', dimension: 'counterparty', label: '交易对方', value: (record: FreebillRecord) => record.counterparty } as const,
    ].filter((column) => !hiddenDimensions.has(column.dimension))
  })
  const categoryPanel = computed<FreebillCategoriesProps>(() => {
    const branch = selectedCategoryBranch.value
    const state = selectedCategoryDetailState.value
    return {
      directions: categoryMatrixDirections.value,
      rows: categoryMatrixRows.value,
      referenceValue: maxCategoryMatrixReferenceValue.value,
      detail: branch ? {
        label: branch.label,
        state: state ? { ...state } : undefined,
        sort: categoryDetailSort.value,
        columns: categoryDetailContextColumns.value,
        onClose: () => { selectedCategoryBranch.value = null },
        onSort: setCategoryDetailSort,
        onPage: changeCategoryDetailPage,
        onEdit: openRecordEditForRecord,
      } : undefined,
      natureColor: getNatureNetColor,
      directionColor: getNatureDirectionColor,
      isSelected: isSelectedCategoryBranch,
      isExpanded: isCategoryExpanded,
      hasChildren: hasCategoryChildren,
      remainderTitle: getCategoryRemainderTitle,
      onToggle: toggleCategoryExpanded,
      onSelect: selectCategoryBranch,
      onEditBranch: openCategoryBranchBatchEdit,
    }
  })
  const workbookId = computed(() => sheetWorkbook.value?.workbook.id ?? null)
  const sheetTabs = computed(() => FREEBILL_SHEET_TABS.map((tab) => ({
    ...tab,
    sheet: getSheetItem(tab.key),
  })))
  const activeSheetKey = ref<FreebillSheetTabKey>('records')
  const recordsBaseRowFilterPrograms = computed(() => [
    mapProgramFields(backendProgram.value, RECORD_SHEET_BACKEND_FIELD_MAP),
    mapProgramFields(frontendProgram.value, RECORD_SHEET_BACKEND_FIELD_MAP),
  ])
  const sheetPanel = computed<FreebillSheetPanelView>(() => ({
    active: activeSheetKey.value,
    tabs: sheetTabs.value.map(tab => ({
      ...tab,
      workspaceKey: getSheetWorkspaceKey(tab.key),
      workspace: workbookId.value && tab.sheet ? {
        navigation: sheetNavigation,
        workbookId: workbookId.value,
        sheetId: tab.sheet.sheet_id,
        showSheetMenu: false,
        emptyText: tab.emptyText,
        baseRowFilterPrograms: tab.key === 'records' ? recordsBaseRowFilterPrograms.value : null,
        rowFilterProgram: tab.key === 'records' ? sheetViewProgram.value : null,
        defaultHeightMode: 'content',
      } : null,
    })),
  }))
  const sheetEmptyText = computed(() => sheetWorkbookLoading.value ? '正在刷新星云表格'
    : sheetTabs.value.find(tab => tab.key === activeSheetKey.value)?.emptyText ?? '')

  function showRequestError(error: unknown, dialog?: HTMLDialogElement) {
    notify('error', getErrorMessage(error), dialog)
  }

  function getErrorMessage(error: unknown) {
    const candidate = error as { response?: { data?: { detail?: string } }; message?: string }
    return candidate.response?.data?.detail || candidate.message || '读取失败'
  }

  async function loadStatus() {
    status.value = await fetchFreebillStatus()
  }

  async function loadDashboard() {
    clearCategoryDetailCache()
    dashboard.value = await fetchFreebillDashboardByProgram({
      program: backendProgram.value,
      programs: [backendProgram.value, frontendProgram.value],
      trend_granularity: trendGranularity.value,
      trend_standard_nature: trendStandardNature.value,
      category_dimensions: CATEGORY_MATRIX_DIMENSIONS,
    })
    syncSelectedCategoryBranchWithDashboard()
    await reloadSelectedCategoryBranchDetail()
  }

  async function loadFilterOptions() {
    filterOptions.value = await fetchFreebillFilterOptions()
  }

  const interpretRuleOperations: FreebillInterpretRuleOperations = {
    load: fetchFreebillInterpretRules,
    save: saveFreebillInterpretRules,
    async apply(rules, settings) {
      await saveFreebillInterpretRules(rules, settings)
      const result = await recomputeFreebillInterpretRules()
      await loadStatus()
      await Promise.all([
        loadDashboard(),
        loadFilterOptions(),
        refreshFreebillSheetWorkbook().then(applySheetWorkbook),
      ])
      return result
    },
  }


  async function loadSheetWorkbook() {
    const payload = await fetchFreebillSheetWorkbook()
    if (isCompleteSheetWorkbook(payload)) {
      applySheetWorkbook(payload)
      return
    }

    applySheetWorkbook(await refreshFreebillSheetWorkbook())
  }

  async function refreshSheetWorkbook() {
    sheetWorkbookLoading.value = true
    try {
      applySheetWorkbook(await refreshFreebillSheetWorkbook())
      notify('success', '星云表格已刷新')
    } catch (error) {
      showRequestError(error)
    } finally {
      sheetWorkbookLoading.value = false
    }
  }

  function openWorkbookFile() {
    if (!workbookId.value) return
    const activeSheet = getSheetItem(activeSheetKey.value)
    const query = activeSheet ? `?sheet=${activeSheet.sheet_id}` : ''
    window.open(`/workbook/${workbookId.value}${query}`, '_blank', 'noopener')
  }

  function openWorkbookSheet(sheet: FreebillSheetWorkbookSheet | null | undefined) {
    if (!workbookId.value || !sheet) return
    window.open(`/workbook/${workbookId.value}?sheet=${sheet.sheet_id}`, '_blank', 'noopener')
  }

  async function refreshAll() {
    loading.value = true
    try {
      await loadStatus()
      suppressNextFrontendProgramQuery = ensureFrontendDefaultProgram()
      await Promise.all([
        loadDashboard(),
        loadFilterOptions(),
        loadSheetWorkbook(),
      ])
    } catch (error) {
      showRequestError(error)
    } finally {
      loading.value = false
    }
  }

  async function executeQuery() {
    try {
      await loadDashboard()
      return true
    } catch (error) {
      showRequestError(error)
      return false
    }
  }

  async function applyBackendProgram() {
    syncTrendGranularityToProgramRange()
    if (await executeQuery()) {
      persistedBackendProgram = cloneFreebillProgramChannel(backendProgram.value)
      persistFreebillFilterState()
    }
  }

  function changeTrendGranularity(value: FreebillTrendGranularity) {
    trendGranularity.value = value
    return executeQuery()
  }

  function changeTrendStandardNature(value: FreebillStandardNature) {
    trendStandardNature.value = value
    return executeQuery()
  }

  function resetSheetViewProgram() {
    sheetViewProgram.value = createDefaultPassThroughProgram()
  }

  function resetFrontendProgram() {
    ensureFrontendDefaultProgram(true)
    syncTrendGranularityToProgramRange()
  }

  function applySheetWorkbook(payload: FreebillSheetWorkbook | null | undefined) {
    sheetWorkbook.value = payload ?? null
    if (payload) {
      sheetReloadToken.value += 1
    }
  }

  function isCompleteSheetWorkbook(payload: FreebillSheetWorkbook | null | undefined) {
    if (!payload?.workbook?.id) return false
    const sheetKeys = new Set(payload.sheets.map((sheet) => sheet.key))
    return FREEBILL_SHEET_TABS.every((tab) => sheetKeys.has(tab.key))
  }

  function getSheetItem(key: string): FreebillSheetWorkbookSheet | null {
    return sheetWorkbook.value?.sheets.find((sheet) => sheet.key === key) ?? null
  }

  function getSheetWorkspaceKey(key: string) {
    const sheet = getSheetItem(key)
    return `${workbookId.value ?? 'none'}:${sheet?.sheet_id ?? 'none'}:${sheet?.updated_at ?? 0}:${sheetReloadToken.value}`
  }

  function mapProgramFields(program: FreebillProgramChannel, fieldMap: Record<string, string>) {
    const draft = cloneFreebillProgramChannel(program)
    draft.rules.forEach((rule) => {
      if (rule.matcher.kind !== 'field' || !rule.matcher.field) return
      rule.matcher.field = fieldMap[rule.matcher.field] ?? rule.matcher.field
    })
    return draft
  }

  function ensureFrontendDefaultProgram(force = false) {
    const range = getLatestDataYearRange()
    if (!range) {
      if (force) {
        frontendProgram.value = createDefaultPassThroughProgram()
        lastAppliedDefaultFrontendRangeKey = ''
        return true
      }
      return false
    }

    const nextProgram = createFrontendDateRangeProgram(range)
    const nextRangeKey = getProgramDateRangeKey(nextProgram, 'create_time')
    const currentRangeKey = getProgramDateRangeKey(frontendProgram.value, 'create_time')
    const shouldApply = force
      || isIncludeAllProgram(frontendProgram.value)
      || !frontendProgram.value.rules.length
      || (
        isOnlyDateRangeProgram(frontendProgram.value, 'create_time')
        && (!lastAppliedDefaultFrontendRangeKey || currentRangeKey === lastAppliedDefaultFrontendRangeKey)
      )

    if (!shouldApply) return false
    frontendProgram.value = nextProgram
    lastAppliedDefaultFrontendRangeKey = nextRangeKey
    syncTrendGranularityToProgramRange()
    return true
  }

  function createDefaultPassThroughProgram(): FreebillProgramChannel {
    return {
      default: true,
      rules: [],
    }
  }

  type FreebillFilterState = {
    backendProgram: FreebillProgramChannel
    frontendProgram: FreebillProgramChannel
    sheetViewProgram: FreebillProgramChannel
    trendGranularity: FreebillTrendGranularity
    trendStandardNature: FreebillStandardNature
    categoryDimensions: FreebillCategoryDimension[]
    lastAppliedDefaultFrontendRangeKey: string
  }

  function canUseLocalStorage() {
    return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined'
  }

  function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value)
  }

  function normalizeTrendGranularityValue(value: unknown): FreebillTrendGranularity {
    return value === 'day' || value === 'week' || value === 'year' ? value : 'month'
  }

  function normalizeTrendStandardNatureValue(value: unknown): FreebillStandardNature {
    return FREEBILL_TREND_NATURES.includes(value as FreebillStandardNature)
      ? value as FreebillStandardNature
      : DEFAULT_TREND_STANDARD_NATURE
  }

  function normalizeStoredProgram(value: unknown, fallback: FreebillProgramChannel) {
    return isRecord(value)
      ? normalizeFreebillProgramChannel(value)
      : cloneFreebillProgramChannel(fallback)
  }

  function normalizeStoredCategoryDimensions(value: unknown): FreebillCategoryDimension[] {
    const values = Array.isArray(value) ? value : []
    const normalized: FreebillCategoryDimension[] = []
    const seen = new Set<FreebillCategoryDimension>()
    values.forEach((item) => {
      const candidate = String(item || '').trim() as FreebillCategoryDimension
      if (!(candidate in CATEGORY_DIMENSION_LABELS) || seen.has(candidate)) return
      normalized.push(candidate)
      seen.add(candidate)
    })
    return normalized.length ? normalized : [...DEFAULT_CATEGORY_DIMENSIONS]
  }

  function readFreebillFilterState(): FreebillFilterState | null {
    if (!canUseLocalStorage()) return null

    try {
      const raw = window.localStorage.getItem(FREEBILL_FILTER_STATE_STORAGE_KEY)
      if (!raw) return null
      const payload = JSON.parse(raw) as Record<string, unknown>
      return {
        backendProgram: normalizeStoredProgram(payload.backendProgram, createFreebillIncludeAllProgram()),
        frontendProgram: normalizeStoredProgram(payload.frontendProgram, createDefaultPassThroughProgram()),
        sheetViewProgram: normalizeStoredProgram(payload.sheetViewProgram, createDefaultPassThroughProgram()),
        trendGranularity: normalizeTrendGranularityValue(payload.trendGranularity),
        trendStandardNature: normalizeTrendStandardNatureValue(payload.trendStandardNature),
        categoryDimensions: normalizeStoredCategoryDimensions(payload.categoryDimensions),
        lastAppliedDefaultFrontendRangeKey: typeof payload.lastAppliedDefaultFrontendRangeKey === 'string'
          ? payload.lastAppliedDefaultFrontendRangeKey
          : '',
      }
    } catch (error) {
      console.warn('Failed to restore freebill filter state', error)
      window.localStorage.removeItem(FREEBILL_FILTER_STATE_STORAGE_KEY)
      return null
    }
  }

  function persistFreebillFilterState() {
    if (workspaceLifetime.signal.aborted || !canUseLocalStorage()) return

    window.localStorage.setItem(FREEBILL_FILTER_STATE_STORAGE_KEY, JSON.stringify({
      version: 1,
      updatedAt: Date.now(),
      backendProgram: cloneFreebillProgramChannel(persistedBackendProgram),
      frontendProgram: cloneFreebillProgramChannel(frontendProgram.value),
      sheetViewProgram: cloneFreebillProgramChannel(sheetViewProgram.value),
      trendGranularity: normalizeTrendGranularityValue(trendGranularity.value),
      trendStandardNature: normalizeTrendStandardNatureValue(trendStandardNature.value),
      categoryDimensions: [...categoryDimensions.value],
      lastAppliedDefaultFrontendRangeKey,
    }))
  }

  function createFrontendDateRangeProgram(range: DateRange): FreebillProgramChannel {
    const normalized = normalizeDateRange(range)
    return {
      default: true,
      rules: [
        createFreebillDateRangeRule(
          'create_time',
          formatLocalDate(normalized.start),
          formatLocalDate(normalized.end),
        ),
      ],
    }
  }

  function isIncludeAllProgram(program: FreebillProgramChannel) {
    return program.default === false
      && program.rules.length === 1
      && program.rules[0]?.action === 'include'
      && program.rules[0]?.matcher.kind === 'all'
  }

  function isOnlyDateRangeProgram(program: FreebillProgramChannel, field: string) {
    const rule = program.rules[0]
    return program.default === true
      && program.rules.length === 1
      && rule?.action === 'filter'
      && rule.matcher.kind === 'field'
      && rule.matcher.field === field
      && (rule.matcher.op === 'between' || rule.matcher.op === 'year')
  }

  function getProgramDateRangeKey(program: FreebillProgramChannel, field: string) {
    const range = getProgramDateRange(program, field)
    if (!range) return ''
    return `${formatLocalDate(range.start)}:${formatLocalDate(range.end)}`
  }

  function selectSheetTab(key: string) {
    const tab = FREEBILL_SHEET_TABS.find(candidate => candidate.key === key)
    if (tab) activeSheetKey.value = tab.key
  }

  function notifySheetLoading() { notify('warning', '工作表还在加载') }

  function handleTrendWheel(event: WheelEvent) {
    if (!event.ctrlKey) return
    event.preventDefault()

    const bounds = getDataDateBounds()
    const currentRange = getActiveTrendDateRange()
    if (!bounds || !currentRange) return

    const target = event.currentTarget as HTMLElement | null
    const rect = target?.getBoundingClientRect()
    const rawRatio = rect && rect.width > 0 ? (event.clientX - rect.left) / rect.width : 0.5
    const anchorRatio = clampNumber(rawRatio, 0.02, 0.98)
    const zoomFactor = event.deltaY < 0 ? 0.72 : 1.38
    const nextRange = zoomDateRange(currentRange, anchorRatio, zoomFactor, bounds)
    const nextStart = formatLocalDate(nextRange.start)
    const nextEnd = formatLocalDate(nextRange.end)
    const currentProgramRange = getProgramDateRange(frontendProgram.value, 'create_time')
    if (
      currentProgramRange
      && nextStart === formatLocalDate(currentProgramRange.start)
      && nextEnd === formatLocalDate(currentProgramRange.end)
    ) return

    frontendProgram.value = ensureDateRangeRuleFirst(
      upsertFreebillDateRangeRule(frontendProgram.value, 'create_time', nextStart, nextEnd),
      'create_time',
    )
    trendGranularity.value = pickTrendGranularity(nextRange)
  }

  function ensureDateRangeRuleFirst(program: FreebillProgramChannel, field: string) {
    const draft = cloneFreebillProgramChannel(program)
    const index = draft.rules.findIndex((rule) => (
      rule.matcher.kind === 'field'
      && rule.matcher.field === field
      && rule.matcher.op === 'between'
    ))
    if (index > 0) {
      const [rule] = draft.rules.splice(index, 1)
      if (rule) draft.rules.unshift(rule)
    }
    return draft
  }

  function scheduleTrendZoomQuery() {
    if (trendZoomTimer !== undefined) {
      window.clearTimeout(trendZoomTimer)
    }
    trendZoomTimer = window.setTimeout(() => {
      trendZoomTimer = undefined
      void executeQuery()
    }, 160)
  }

  async function importFiles(source: FreebillImportSource, files: File[]) {
    try {
      const result = await importFreebillFiles(source, files)
      const sourceLabel = FREEBILL_IMPORT_SOURCES[source].label
      const updatedText = result.updated ? `，更新 ${result.updated} 条` : ''
      const message = `${sourceLabel}导入完成：新增 ${result.inserted} 条${updatedText}，跳过 ${result.skipped} 条`
      if (result.error_count) {
        const firstError = result.results.find((item) => item.status === 'error')?.error
        notify('warning', firstError ? `${message}，失败 ${result.error_count} 个：${firstError}` : `${message}，失败 ${result.error_count} 个`)
      } else {
        notify('success', message)
      }
      await refreshAll()
      if (sheetWorkbook.value) {
        await refreshSheetWorkbook()
      }
    } catch (error) {
      showRequestError(error)
    }
  }

  async function syncLocalWechat() {
    try {
      const result = await syncFreebillFromLocalWechat()
      const message = `本机微信增量同步完成：新增 ${result.inserted} 条，支付 ${result.payment.parsed} 条，聊天转账 ${result.chat_transfer.parsed} 条，已存在 ${result.skipped} 条`
      if (result.source_sync_error) {
        notify('warning', `${message}；实时快照更新失败，本次使用已有快照`)
      } else {
        notify('success', message)
      }
      await refreshAll()
      if (sheetWorkbook.value) {
        await refreshSheetWorkbook()
      }
    } catch (error) {
      showRequestError(error)
    }
  }

  function formatNumber(value: number | null | undefined) {
    return Number(value || 0).toLocaleString()
  }

  function buildLegacyCategoryTree(): FreebillCategoryStat[] {
    const tree: FreebillCategoryStat[] = []
    if (dashboard.value?.expense_categories.length) {
      tree.push({
        name: '支出',
        value: dashboard.value.summary.total_expense,
        count: dashboard.value.expense_categories.reduce((sum, item) => sum + Number(item.count || 0), 0),
        children: dashboard.value.expense_categories,
      })
    }
    if (dashboard.value?.income_categories.length) {
      tree.push({
        name: '收入',
        value: dashboard.value.summary.total_income,
        count: dashboard.value.income_categories.reduce((sum, item) => sum + Number(item.count || 0), 0),
        children: dashboard.value.income_categories,
      })
    }
    return tree
  }

  function flattenCategoryValues(items: FreebillCategoryStat[]): number[] {
    const values: number[] = []
    items.forEach((item) => {
      values.push(Math.abs(Number(item.value || 0)))
      values.push(...flattenCategoryValues(getCategoryChildren(item)))
    })
    return values
  }

  function buildCategoryTreeRows(
    items: FreebillCategoryStat[],
    parentPath: FreebillCategoryPathItem[],
    depth = 0,
  ): CategoryTreeRow[] {
    const rows: CategoryTreeRow[] = []
    const visit = (item: FreebillCategoryStat, rowDepth: number, currentParentPath: FreebillCategoryPathItem[]) => {
      if (item.is_remainder) {
        const remainderDimension = item.remainder_items?.[0]?.dimension || CATEGORY_MATRIX_DIMENSIONS[rowDepth + parentPath.length]
        const remainderPath = remainderDimension
          ? [...currentParentPath, { dimension: remainderDimension, value: '...' }]
          : currentParentPath
        rows.push({
          key: `${getCategoryPathKey(remainderPath)}/__remainder__:${rowDepth}`,
          depth: rowDepth,
          item,
          path: remainderPath,
        })
        if (isCategoryExpanded(remainderPath)) {
          const remainderItems = item.remainder_items ?? []
          remainderItems.forEach((remainderItem) => visit(remainderItem, rowDepth, currentParentPath))
        }
        return
      }
      const path = resolveCategoryItemPath(item, currentParentPath, rowDepth + parentPath.length)
      const key = getCategoryPathKey(path)
      rows.push({ key, depth: rowDepth, item, path })
      if (!hasCategoryChildren(item) || !isCategoryExpanded(path)) return
      getCategoryChildren(item).forEach((child) => visit(child, rowDepth + 1, path))
    }
    items.forEach((item) => visit(item, depth, parentPath))
    return rows
  }

  function getCategoryChildren(item: FreebillCategoryStat) {
    return Array.isArray(item.children) ? item.children : []
  }

  function hasCategoryChildren(item: FreebillCategoryStat) {
    if (item.is_remainder) return Boolean(item.remainder_items?.length)
    return getCategoryChildren(item).length > 0
  }

  function getCategoryRemainderTitle(item: FreebillCategoryStat) {
    if (!item.is_remainder) return ''
    return `其余 ${formatNumber(item.group_count)} 个较小分类，合计 ${formatNumber(item.count)} 条记录`
  }

  function resolveCategoryItemPath(
    item: FreebillCategoryStat,
    parentPath: FreebillCategoryPathItem[] = [],
    depth = 0,
  ) {
    const explicitPath = Array.isArray(item.path) ? item.path : []
    if (explicitPath.length) return explicitPath
    const dimension = item.dimension || CATEGORY_MATRIX_DIMENSIONS[depth]
    if (!dimension) return parentPath
    return [...parentPath, { dimension, value: item.name }]
  }

  function getCategoryPathKey(path: FreebillCategoryPathItem[]) {
    return path.map((item) => `${item.dimension}:${encodeURIComponent(item.value)}`).join('/')
  }

  function isCategoryExpanded(path: FreebillCategoryPathItem[]) {
    return expandedCategoryKeys.value.has(getCategoryPathKey(path))
  }

  function toggleCategoryExpanded(path: FreebillCategoryPathItem[]) {
    const key = getCategoryPathKey(path)
    const next = new Set(expandedCategoryKeys.value)
    if (next.has(key)) {
      next.delete(key)
    } else {
      next.add(key)
    }
    expandedCategoryKeys.value = next
  }

  function createCategoryBranchRef(
    path: FreebillCategoryPathItem[],
    item?: FreebillCategoryStat,
    options: CategoryBranchRefOptions = {},
  ): CategoryBranchRef {
    const normalizedPath = path.map((segment) => ({ ...segment }))
    const label = options.label ?? normalizedPath.map((segment) => segment.value).join(' / ')
    return {
      path: normalizedPath,
      label,
      count: Number(item?.count || 0),
      value: Number(item?.value || 0),
      detailProgram: options.detailProgram,
      detailKey: options.detailKey,
    }
  }

  function findCategoryBranchInCurrentTree(path: FreebillCategoryPathItem[]) {
    const targetKey = getCategoryPathKey(path)
    const visit = (
      items: FreebillCategoryStat[],
      parentPath: FreebillCategoryPathItem[] = [],
      depth = 0,
    ): { item: FreebillCategoryStat; path: FreebillCategoryPathItem[] } | null => {
      for (const item of items) {
        const itemPath = resolveCategoryItemPath(item, parentPath, depth)
        if (getCategoryPathKey(itemPath) === targetKey) {
          return { item, path: itemPath }
        }
        const childMatch = visit(getCategoryChildren(item), itemPath, depth + 1)
        if (childMatch) return childMatch
      }
      return null
    }
    return visit(categoryTreeItems.value)
  }

  function syncSelectedCategoryBranchWithDashboard() {
    const branch = selectedCategoryBranch.value
    if (!branch) return
    const currentBranch = findCategoryBranchInCurrentTree(branch.path)
    selectedCategoryBranch.value = currentBranch
      ? createCategoryBranchRef(currentBranch.path, currentBranch.item, {
          label: branch.detailKey ? branch.label : undefined,
          detailProgram: branch.detailProgram,
          detailKey: branch.detailKey,
        })
      : null
  }

  function isSelectedCategoryBranch(path: FreebillCategoryPathItem[]) {
    const selected = selectedCategoryBranch.value
    return Boolean(selected) && getCategoryPathKey(selected?.path ?? []) === getCategoryPathKey(path)
  }

  async function selectCategoryBranch(path: FreebillCategoryPathItem[], item?: FreebillCategoryStat) {
    const branch = createCategoryBranchRef(path, item)
    selectedCategoryBranch.value = branch
    await loadCategoryBranchRecords(branch, 1)
  }

  async function reloadSelectedCategoryBranchDetail() {
    const branch = selectedCategoryBranch.value
    if (!branch) return
    const state = getCategoryDetailState(branch)
    await loadCategoryBranchRecords(branch, state.page, true)
  }

  function getCategoryDetailKey(branch: CategoryBranchRef) {
    const contextKey = branch.detailKey ? `/${branch.detailKey}` : ''
    return `detail/${getCategoryPathKey(branch.path)}${contextKey}`
  }

  function createCategoryDetailState(): CategoryBranchDetailState {
    return {
      loading: false,
      loaded: false,
      page: 1,
      pageSize: CATEGORY_DETAIL_PAGE_SIZE,
      sortBy: CATEGORY_DETAIL_DEFAULT_SORT.field,
      sortOrder: CATEGORY_DETAIL_DEFAULT_SORT.order,
      total: 0,
      items: [],
      error: '',
    }
  }

  function getCategoryDetailState(branch: CategoryBranchRef) {
    // A dashboard refresh drops prior pages. Record fields publish changes to the selected detail independently.
    void categoryCacheVersion.value
    const key = getCategoryDetailKey(branch)
    const existing = categoryBranchDetailCache.get(key)
    if (existing) return existing
    const detail = state.record(createCategoryDetailState())
    categoryBranchDetailCache.set(key, detail)
    return detail
  }

  function clearCategoryDetailCache() {
    categoryBranchDetailCache.clear()
    categoryCacheVersion.value += 1
  }

  async function loadCategoryBranchRecords(
    branch: CategoryBranchRef,
    page = 1,
    force = false,
  ) {
    const state = getCategoryDetailState(branch)
    const nextPage = Math.max(1, Math.floor(page))
    const sort = categoryDetailSort.value
    if (state.loading) return
    if (!force && state.loaded && state.page === nextPage && state.sortBy === sort.field && state.sortOrder === sort.order) return
    state.loading = true
    state.error = ''
    try {
      const offset = (nextPage - 1) * CATEGORY_DETAIL_PAGE_SIZE
      const result = await fetchFreebillCategoryBranchRecords({
        program: backendProgram.value,
        programs: [
          backendProgram.value,
          frontendProgram.value,
          ...(branch.detailProgram ? [branch.detailProgram] : []),
        ],
        path: branch.path,
        limit: CATEGORY_DETAIL_PAGE_SIZE,
        offset,
        sort_by: sort.field,
        sort_order: sort.order,
      })
      state.items = result.items
      state.total = result.total
      state.page = nextPage
      state.pageSize = CATEGORY_DETAIL_PAGE_SIZE
      state.sortBy = sort.field
      state.sortOrder = sort.order
      state.loaded = true
    } catch (error) {
      state.error = getErrorMessage(error)
    } finally {
      state.loading = false
    }
  }

  async function changeCategoryDetailPage(page: number) {
    const branch = selectedCategoryBranch.value
    if (!branch) return
    await loadCategoryBranchRecords(branch, page)
  }

  async function setCategoryDetailSort(field: FreebillCategoryBranchSortBy) {
    const current = categoryDetailSort.value
    const order = current.field === field
      ? (current.order === 'asc' ? 'desc' : 'asc')
      : CATEGORY_DETAIL_SORT_DEFAULT_ORDERS[field]
    categoryDetailSort.value = { field, order }
    const branch = selectedCategoryBranch.value
    if (!branch) return
    await loadCategoryBranchRecords(branch, 1, true)
  }

  function openRecordEditForRecord(record: FreebillRecord) {
    recordEditTarget.value = record
    recordEditDialogVisible.value = true
  }

  function openCategoryBranchBatchEditDialog(
    path: FreebillCategoryPathItem[],
    item?: FreebillCategoryStat,
  ) {
    branchBatchEditTarget.value = createCategoryBranchRef(path, item)
    branchBatchEditDialogVisible.value = true
  }
  async function openCategoryBranchBatchEdit(
    path: FreebillCategoryPathItem[],
    item?: FreebillCategoryStat,
  ) {
    try {
      const result = await fetchFreebillCategoryBranchRecords({
        program: backendProgram.value,
        programs: [backendProgram.value, frontendProgram.value],
        path,
        limit: 2,
        offset: 0,
        sort_by: 'amount',
        sort_order: 'desc',
      })
      if (result.total === 0) {
        notify('warning', '该分支没有可修改记录')
        return
      }
      if (result.total === 1 && result.items[0]) {
        openRecordEditForRecord(result.items[0])
        return
      }
      openCategoryBranchBatchEditDialog(path, item ? { ...item, count: result.total } : item)
    } catch (error) {
      showRequestError(error)
    }
  }

  async function saveCategoryBranchBatchEdit(overrides: ManualOverrideValues, dialog: HTMLDialogElement) {
    const target = branchBatchEditTarget.value
    if (!target) return
    if (Object.keys(overrides).length === 0) {
      showRequestError(new Error('请选择至少一个要批量修改的字段'), dialog)
      return
    }
    branchBatchEditSaving.value = true
    try {
      const result = await saveFreebillCategoryBranchManualOverrides({
        program: backendProgram.value,
        programs: [backendProgram.value, frontendProgram.value],
        path: target.path,
        overrides,
      })
      branchBatchEditDialogVisible.value = false
      await loadDashboard()
      await loadFilterOptions()
      notify('success', `已批量修改 ${formatNumber(result.updated)} 条`)
    } catch (error) {
      showRequestError(error, dialog)
    } finally {
      branchBatchEditSaving.value = false
    }
  }

  async function saveRecordManualEdit(overrides: ManualOverrideValues, dialog: HTMLDialogElement) {
    const record = recordEditTarget.value
    const tradeNo = String(record?.trade_no || '').trim()
    if (!tradeNo || tradeNo === '/') {
      showRequestError(new Error('这条记录没有稳定交易号，不能保存人工修改'), dialog)
      return
    }
    recordEditSaving.value = true
    try {
      if (Object.keys(overrides).length === 0) {
        await clearFreebillRecordOverrides([tradeNo])
        recordEditDialogVisible.value = false
        await loadDashboard()
        await loadFilterOptions()
        notify('success', '人工修改已清除')
        return
      }
      await saveFreebillRecordManualOverrides(tradeNo, overrides)
      recordEditDialogVisible.value = false
      await loadDashboard()
      await loadFilterOptions()
      notify('success', '人工修改已保存')
    } catch (error) {
      showRequestError(error, dialog)
    } finally {
      recordEditSaving.value = false
    }
  }

  async function clearRecordManualEdit(dialog: HTMLDialogElement) {
    const record = recordEditTarget.value
    const tradeNo = String(record?.trade_no || '').trim()
    if (!tradeNo || tradeNo === '/') return
    recordEditSaving.value = true
    try {
      await clearFreebillRecordOverrides([tradeNo])
      recordEditDialogVisible.value = false
      await loadDashboard()
      await loadFilterOptions()
      notify('success', '人工修改已清除')
    } catch (error) {
      showRequestError(error, dialog)
    } finally {
      recordEditSaving.value = false
    }
  }
  const recordEditor = computed<FreebillRecordEditorView | null>(() => {
    const record = recordEditTarget.value
    if (recordEditDialogVisible.value && record) {
      return {
        kind: 'record',
        record,
        saving: recordEditSaving.value,
        close: () => { recordEditDialogVisible.value = false },
        save: saveRecordManualEdit,
        clear: clearRecordManualEdit,
      }
    }
    const branch = branchBatchEditTarget.value
    if (branchBatchEditDialogVisible.value && branch) {
      return {
        kind: 'branch',
        path: branch.path,
        label: branch.label,
        count: formatNumber(branch.count),
        saving: branchBatchEditSaving.value,
        close: () => { branchBatchEditDialogVisible.value = false },
        save: saveCategoryBranchBatchEdit,
      }
    }
    return null
  })

  function getRecordStandardDirectionLabel(record: FreebillRecord) {
    const direction = String(record.standard_direction || '').trim()
    return direction
  }

  function normalizeCategoryNature(value: string | null | undefined): FreebillStandardNature {
    const normalized = String(value || '').trim() as FreebillStandardNature
    return FREEBILL_TREND_NATURES.includes(normalized) ? normalized : DEFAULT_TREND_STANDARD_NATURE
  }

  function normalizeCategoryDirection(value: string | null | undefined): FreebillStandardDirection | null {
    const normalized = String(value || '').trim()
    if (normalized === '支出' || normalized === '收支' || normalized === '收入') return normalized
    return null
  }

  function getNatureDirectionColors(nature: string | null | undefined) {
    return FREEBILL_NATURE_DIRECTION_COLORS[normalizeCategoryNature(nature)]
  }

  function getNatureDirectionColor(nature: string | null | undefined, direction: string | null | undefined) {
    const normalizedDirection = normalizeCategoryDirection(direction)
    if (!normalizedDirection) return '#94a3b8'
    return getNatureDirectionColors(nature)[normalizedDirection] ?? CATEGORY_FALLBACK_DIRECTION_COLORS[normalizedDirection]
  }

  function isFlowNature(nature: string | null | undefined) {
    return String(nature || '').trim() === '流水'
  }

  function getNatureNetColor(nature: string | null | undefined, value: number | null | undefined) {
    return getNatureDirectionColor(nature, getNatureNetDirection(nature, value))
  }

  function getNatureNetDirection(nature: string | null | undefined, value: number | null | undefined): FreebillStandardDirection {
    if (isFlowNature(nature)) return '收支'
    return Number(value || 0) < 0 ? '支出' : '收入'
  }

  async function showTrendPeriodRecords(period: string, direction: FreebillStandardDirection) {
    const periodStart = parseTrendPeriodStart(period)
    const periodEnd = parseTrendPeriodEnd(period)
    if (!periodStart || !periodEnd) return

    const detailProgram = upsertFreebillDateRangeRule(
      createFreebillIncludeAllProgram(),
      'create_time',
      formatLocalDate(periodStart),
      formatLocalDate(periodEnd),
    )
    const path: FreebillCategoryPathItem[] = [
      { dimension: 'standard_nature', value: trendStandardNature.value },
      { dimension: 'standard_direction', value: direction },
    ]
    const branch = createCategoryBranchRef(path, undefined, {
      label: `${formatTrendPeriod(period, trendGranularity.value)} / ${trendStandardNature.value} / ${direction}`,
      detailProgram,
      detailKey: [trendGranularity.value, period, trendStandardNature.value, direction].join(':'),
    })
    selectedCategoryBranch.value = branch
    await loadCategoryBranchRecords(branch, 1, true)
  }

  function syncTrendGranularityToProgramRange() {
    const range = getProgramDateRange(frontendProgram.value, 'create_time')
      ?? getProgramDateRange(backendProgram.value, 'create_time')
    if (!range) return
    trendGranularity.value = pickTrendGranularity(range)
  }

  function pickTrendGranularity(range: DateRange): FreebillTrendGranularity {
    const days = getDateSpanDays(range)
    if (days <= 62) return 'day'
    if (days <= 183) return 'week'
    if (days <= 6 * 366) return 'month'
    return 'year'
  }

  function getActiveTrendDateRange(): DateRange | null {
    const bounds = getDataDateBounds()
    const chartRange = getTrendDateRange()
    const frontendRange = getProgramDateRange(frontendProgram.value, 'create_time')
    const backendRange = getProgramDateRange(backendProgram.value, 'create_time')
    const programRange = frontendRange ?? backendRange
    const start = programRange?.start ?? chartRange?.start ?? bounds?.start
    const end = programRange?.end ?? chartRange?.end ?? bounds?.end
    if (!start || !end) return null
    const range = normalizeDateRange({ start, end })
    return bounds ? clampDateRange(range, bounds) : range
  }

  function getProgramDateRange(program: FreebillProgramChannel, field: string): DateRange | null {
    for (let index = program.rules.length - 1; index >= 0; index -= 1) {
      const rule = program.rules[index]
      if (rule?.matcher.kind !== 'field' || rule.matcher.field !== field) continue
      if (rule.matcher.op === 'year') {
        const year = Number(rule.matcher.value)
        if (Number.isInteger(year) && year >= 1 && year <= 9999) {
          return normalizeDateRange({
            start: new Date(year, 0, 1),
            end: new Date(year, 11, 31),
          })
        }
      }
      if (rule.matcher.op === 'between') {
        const values = Array.isArray(rule.matcher.values) ? rule.matcher.values : []
        const start = parseLocalDate(String(values[0] || ''))
        const end = parseLocalDate(String(values[1] || ''))
        if (start && end) return normalizeDateRange({ start, end })
      }
    }
    return null
  }

  function getTrendDateRange(): DateRange | null {
    const rows = dashboard.value?.monthly_trend ?? []
    if (!rows.length) return null
    const start = parseTrendPeriodStart(rows[0]?.month)
    const end = parseTrendPeriodEnd(rows[rows.length - 1]?.month)
    if (!start || !end) return null
    return normalizeDateRange({ start, end })
  }

  function getDataDateBounds(): DateRange | null {
    const start = parseLocalDate(status.value?.min_date)
    const end = parseLocalDate(status.value?.max_date)
    if (!start || !end) return null
    return normalizeDateRange({ start, end })
  }

  function getLatestDataYearRange(): DateRange | null {
    const bounds = getDataDateBounds()
    if (!bounds) return null
    const year = bounds.end.getFullYear()
    return clampDateRange({
      start: new Date(year, 0, 1),
      end: new Date(year, 11, 31),
    }, bounds)
  }

  function parseTrendPeriodStart(value: string | null | undefined) {
    const text = (value || '').trim()
    if (!text) return null
    if (trendGranularity.value === 'year') {
      const year = Number(text.slice(0, 4))
      return Number.isFinite(year) ? new Date(year, 0, 1) : null
    }
    if (trendGranularity.value === 'month') {
      const match = text.match(/^(\d{4})-(\d{2})/)
      if (!match) return null
      return new Date(Number(match[1]), Number(match[2]) - 1, 1)
    }
    return parseLocalDate(text.slice(0, 10))
  }

  function parseTrendPeriodEnd(value: string | null | undefined) {
    const start = parseTrendPeriodStart(value)
    if (!start) return null
    if (trendGranularity.value === 'year') return new Date(start.getFullYear(), 11, 31)
    if (trendGranularity.value === 'month') return new Date(start.getFullYear(), start.getMonth() + 1, 0)
    if (trendGranularity.value === 'week') return addDays(start, 6)
    return start
  }

  function zoomDateRange(range: DateRange, anchorRatio: number, factor: number, bounds: DateRange): DateRange {
    const boundsStart = dateToDayIndex(bounds.start)
    const boundsEnd = dateToDayIndex(bounds.end)
    const boundsSpan = Math.max(MIN_TREND_ZOOM_DAYS, boundsEnd - boundsStart + 1)
    const startIndex = dateToDayIndex(range.start)
    const endIndex = dateToDayIndex(range.end)
    const span = Math.max(MIN_TREND_ZOOM_DAYS, endIndex - startIndex + 1)
    const nextSpan = clampNumber(Math.round(span * factor), MIN_TREND_ZOOM_DAYS, boundsSpan)
    const anchorIndex = startIndex + (span - 1) * anchorRatio
    let nextStart = Math.round(anchorIndex - (nextSpan - 1) * anchorRatio)
    let nextEnd = nextStart + nextSpan - 1

    if (nextSpan >= boundsSpan) {
      nextStart = boundsStart
      nextEnd = boundsEnd
    } else if (nextStart < boundsStart) {
      nextStart = boundsStart
      nextEnd = nextStart + nextSpan - 1
    } else if (nextEnd > boundsEnd) {
      nextEnd = boundsEnd
      nextStart = nextEnd - nextSpan + 1
    }

    return {
      start: dayIndexToDate(nextStart),
      end: dayIndexToDate(nextEnd),
    }
  }

  function clampDateRange(range: DateRange, bounds: DateRange): DateRange {
    const boundsStart = dateToDayIndex(bounds.start)
    const boundsEnd = dateToDayIndex(bounds.end)
    const startIndex = clampNumber(dateToDayIndex(range.start), boundsStart, boundsEnd)
    const endIndex = clampNumber(dateToDayIndex(range.end), boundsStart, boundsEnd)
    return normalizeDateRange({
      start: dayIndexToDate(startIndex),
      end: dayIndexToDate(endIndex),
    })
  }

  function normalizeDateRange(range: DateRange): DateRange {
    const start = startOfLocalDay(range.start)
    const end = startOfLocalDay(range.end)
    return dateToDayIndex(start) <= dateToDayIndex(end)
      ? { start, end }
      : { start: end, end: start }
  }

  function getDateSpanDays(range: DateRange) {
    const normalized = normalizeDateRange(range)
    return dateToDayIndex(normalized.end) - dateToDayIndex(normalized.start) + 1
  }

  function parseLocalDate(value: string | null | undefined) {
    const match = (value || '').trim().match(/^(\d{4})[-/](\d{2})[-/](\d{2})/)
    if (!match) return null
    const year = Number(match[1])
    const month = Number(match[2])
    const day = Number(match[3])
    const date = new Date(year, month - 1, day)
    if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) return null
    return date
  }

  function formatLocalDate(date: Date) {
    const year = date.getFullYear()
    const month = String(date.getMonth() + 1).padStart(2, '0')
    const day = String(date.getDate()).padStart(2, '0')
    return `${year}-${month}-${day}`
  }

  function addDays(date: Date, days: number) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days)
  }

  function startOfLocalDay(date: Date) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate())
  }

  function dateToDayIndex(date: Date) {
    return Math.floor(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / DAY_MS)
  }

  function dayIndexToDate(dayIndex: number) {
    const date = new Date(dayIndex * DAY_MS)
    return new Date(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate())
  }

  function clampNumber(value: number, min: number, max: number) {
    if (max < min) return min
    return Math.min(max, Math.max(min, value))
  }

  const toolbar = computed<FreebillToolbarView>(() => ({
    dataset,
    loading: loading.value,
    resetting: resettingDemo.value,
    refreshingWorkbook: sheetWorkbookLoading.value,
    canOpenWorkbook: Boolean(workbookId.value),
    rules: interpretRuleOperations,
    resetDemo,
    importFiles,
    syncWechat: syncLocalWechat,
    openWorkbook: openWorkbookFile,
    refreshWorkbook: refreshSheetWorkbook,
    refresh: refreshAll,
  }))

  const backendFilter = computed<FreebillProgramBarProps>(() => ({
    modelValue: backendProgram.value, className: 'backend-program', title: '后端筛选',
    helpText: '第一层筛选，决定从后端账单库里取哪些候选账单；点击执行后刷新下方统计。',
    filterOptions: filterOptions.value, showReset: false, loading: loading.value,
    onChange: value => { backendProgram.value = value }, onApply: applyBackendProgram,
  }))
  const frontendFilter = computed<FreebillProgramBarProps>(() => ({
    modelValue: frontendProgram.value, className: 'frontend-program', title: '前端筛选',
    helpText: '第二层筛选，基于后端筛选结果继续收窄；摘要、趋势、分类和账单明细都按它统计。图表 Ctrl+滚轮缩放会自动写入这里的交易时间范围。',
    filterOptions: filterOptions.value, loading: loading.value, showApply: false, showReset: false,
    onChange: value => { frontendProgram.value = value }, titleAction: { label: '最近年份', run: resetFrontendProgram },
  }))
  const sheetFilter = computed<FreebillProgramBarProps>(() => ({
    modelValue: sheetViewProgram.value, className: 'sheet-view-program', title: '表格筛选',
    helpText: '账单明细表自用筛选。它基于上方前端筛选结果继续收窄，只影响表格查看，不影响上方统计。',
    applyText: '即时生效', resetText: '清空', showApply: false, showReset: sheetViewProgram.value.rules.length > 0,
    filterOptions: filterOptions.value, fieldOptions: RECORD_SHEET_FILTER_FIELDS,
    onChange: value => { sheetViewProgram.value = value }, onReset: resetSheetViewProgram,
  }))

  const trendActions: FreebillTrendActions = {
    changeGranularity: changeTrendGranularity,
    changeNature: changeTrendStandardNature,
    zoom: handleTrendWheel,
    showRecords: showTrendPeriodRecords,
  }
  const sheetActions: FreebillSheetPanelActions = {
    select: selectSheetTab,
    openWorkbook: openWorkbookSheet,
    notifyLoading: notifySheetLoading,
  }
  watch(categoryTreeItems, (items) => {
    const next = new Set(expandedCategoryKeys.value)
    let changed = false
    items.forEach((item) => {
      const key = getCategoryPathKey(resolveCategoryItemPath(item, [], 0))
      if (autoExpandedCategoryKeys.has(key)) return
      autoExpandedCategoryKeys.add(key)
      next.add(key)
      changed = true
    })
    if (changed) {
      expandedCategoryKeys.value = next
    }
  }, { immediate: true })

  watch(frontendProgram, () => {
    if (suppressNextFrontendProgramQuery) {
      suppressNextFrontendProgramQuery = false
      return
    }
    syncTrendGranularityToProgramRange()
    scheduleTrendZoomQuery()
  })

  watch([
    frontendProgram,
    sheetViewProgram,
    trendGranularity,
    trendStandardNature,
    categoryDimensions,
  ], () => {
    persistFreebillFilterState()
  })

  const view = computed(() => ({
    loading: loading.value,
    sheetLoading: sheetWorkbookLoading.value,
    dbPath: status.value?.db_path,
    toolbar: toolbar.value,
    backendFilter: backendFilter.value,
    frontendFilter: frontendFilter.value,
    sheetFilter: sheetFilter.value,
    trend: trend.value,
    categories: categoryPanel.value,
    sheets: sheetPanel.value,
    sheetEmptyText: sheetEmptyText.value,
    recordEditor: recordEditor.value,
    notices: notices.value,
  }))
  const listeners = new Set<() => void>()
  let snapshot = view.value
  watch(view, next => {
    snapshot = next
    for (const listener of listeners) listener()
  }, { phase: 'afterRender' })

  return {
    start: refreshAll,
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    trendActions,
    sheetActions,
    dispose() {
      if (workspaceLifetime.signal.aborted) return
      workspaceLifetime.abort()
      state.dispose()
      listeners.clear()
      window.clearTimeout(trendZoomTimer)
      for (const timer of noticeTimers.values()) window.clearTimeout(timer)
      noticeTimers.clear()
    },
  }
}

export type FreebillWorkspaceController = ReturnType<typeof createFreebillWorkspaceController>
