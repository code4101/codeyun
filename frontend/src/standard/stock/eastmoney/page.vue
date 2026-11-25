<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Download, Link, QuestionFilled, Upload } from '@element-plus/icons-vue'
import {
  fetchLatestEastmoneyAssetSnapshot,
  fetchEastmoneyTradeRecords,
  fetchLatestEastmoneyMarketQuotes,
  fetchLatestEastmoneyPositions,
  importEastmoneyTradeDetailFromOcr,
  openEastmoneyTradeAccountPage,
  refreshEastmoneySheetWorkbook,
  refreshEastmoneyMarketQuotes,
  syncEastmoneyTradeData,
  type EastmoneyAssetSnapshot,
  type EastmoneyMarketQuote,
  type EastmoneyPositionRecord,
  type EastmoneySheetWorkbook,
  type EastmoneySheetWorkbookSheet,
  type EastmoneyTradeRecord,
} from '@/api/eastmoney'
import NoteSheetWorkspace from '../../notes/components/NoteSheetWorkspace.vue'

import BatchProfileBridge from './BatchProfileBridge.vue'
import { formatDate, formatSmartMoney, formatTime, parseMoneyValue } from './batchProfileFormat'
import {
  buildBatchProfileModel, buildBatchSecurityOptions, getBatchQuoteSourceLabel,
  getDefaultBatchSecurityKey, isMarketQuoteSource,
} from './batchProfileModel'

type NoteSheetWorkspaceExpose = InstanceType<typeof NoteSheetWorkspace> & {
  openSheetSettings?: () => void
}

type SheetTabMenuCommand =
  | 'open_workbook'
  | 'open_sheet'
  | 'copy_workbook_link'
  | 'copy_sheet_link'
  | 'configure'
  | 'refresh'

type SheetTabMenuItem = {
  command: SheetTabMenuCommand
  label: string
  divided?: boolean
}

const EASTMONEY_SHEET_TABS = [
  { key: 'local-history', label: '成交明细', emptyText: '暂无成交数据' },
  { key: 'operation-history', label: '操作明细', emptyText: '暂无操作流水' },
  { key: 'positions', label: '持仓', emptyText: '暂无持仓数据' },
  { key: 'sync-runs', label: '同步记录', emptyText: '暂无同步记录' },
] as const
const SHEET_TAB_CONTEXT_MENU_WIDTH = 152
const SHEET_TAB_CONTEXT_MENU_HEIGHT = 210

const syncing = ref(false)
const pageError = ref('')
const activeTab = ref('local-history')
const latestAssetSnapshot = ref<EastmoneyAssetSnapshot | null>(null)
const pasteImportEnabled = ref(false)
const ocrImporting = ref(false)
const tradePageOpening = ref(false)
const sheetWorkbookLoading = ref(false)
const sheetWorkbook = ref<EastmoneySheetWorkbook | null>(null)
const sheetReloadToken = ref(0)
const sheetWorkspaceRefs = ref<Record<string, NoteSheetWorkspaceExpose | null>>({})
const batchTradeRecords = ref<EastmoneyTradeRecord[]>([])
const batchPositions = ref<EastmoneyPositionRecord[]>([])
const batchMarketQuotes = ref<EastmoneyMarketQuote[]>([])
const batchProfileLoading = ref(false)
const batchQuoteRefreshing = ref(false)
const batchQuoteError = ref('')
const selectedBatchSecurityKey = ref('')
let batchQuoteRefreshTimer: number | undefined
const sheetTabMenu = ref({
  visible: false,
  key: '',
  x: 0,
  y: 0,
})

const accountLabel = computed(() => latestAssetSnapshot.value?.account_label || '')
const summaryItems = computed(() => {
  const summary = latestAssetSnapshot.value?.raw_json ?? {}
  return [
    ['证券市值', summary['证券市值']],
    ['资金余额', summary['资金余额']],
    ['持仓盈亏', summary['持仓盈亏']],
  ].filter(([, value]) => value)
    .map(([label, value]) => ({
      label,
      value: formatSmartMoney(value),
      negative: parseMoneyValue(value) < 0,
    }))
})
const lastUpdatedAtText = computed(() => {
  return formatTime(latestAssetSnapshot.value?.captured_at)
})
const workbookId = computed(() => sheetWorkbook.value?.workbook?.id ?? null)
const sheetTabs = computed(() => EASTMONEY_SHEET_TABS.map((tab) => ({
  ...tab,
  sheet: getSheetItem(tab.key),
})))
const batchSecurityOptions = computed(() => buildBatchSecurityOptions(batchTradeRecords.value, batchPositions.value))
const selectedBatchProfile = computed(() => buildBatchProfileModel(
  selectedBatchSecurityKey.value,
  batchSecurityOptions.value,
  batchTradeRecords.value,
  batchPositions.value,
  batchMarketQuotes.value,
))
const batchQuoteStatusText = computed(() => {
  const profile = selectedBatchProfile.value
  if (!profile) return ''
  if (isMarketQuoteSource(profile.currentPriceSource) && profile.currentPriceUpdatedAt) {
    const label = getBatchQuoteSourceLabel(profile.currentPriceSource)
    return batchQuoteRefreshing.value
      ? `${label} ${profile.currentPriceUpdatedAt}，刷新中`
      : `${label} ${profile.currentPriceUpdatedAt}`
  }
  if (isMarketQuoteSource(profile.currentPriceSource)) {
    const label = getBatchQuoteSourceLabel(profile.currentPriceSource)
    return batchQuoteRefreshing.value ? `${label}刷新中` : label
  }
  if (profile.currentPriceSource === 'position') {
    const timeText = profile.currentPriceUpdatedAt ? ` ${profile.currentPriceUpdatedAt}` : ''
    if (batchQuoteError.value) return `行情未刷新，当前为快照价${timeText}`
    return batchQuoteRefreshing.value ? `快照价${timeText}，尝试刷新` : `快照价${timeText}`
  }
  if (batchQuoteError.value) return '行情未连接'
  if (batchQuoteRefreshing.value) return '行情刷新中'
  return ''
})
const sheetTabMenuItems: SheetTabMenuItem[] = [
  { command: 'open_workbook', label: '打开完整工作簿' },
  { command: 'open_sheet', label: '单独打开工作表' },
  { command: 'copy_workbook_link', label: '复制工作簿链接' },
  { command: 'copy_sheet_link', label: '复制工作表链接' },
  { command: 'configure', label: '设置表格', divided: true },
  { command: 'refresh', label: '刷新表格文件' },
]

function defaultSyncDateParams() {
  const end = new Date()
  const start = new Date()
  start.setDate(end.getDate() - 100)
  return {
    start_date: formatDate(start),
    end_date: formatDate(end),
  }
}

function getErrorMessage(error: unknown) {
  const candidate = error as { response?: { data?: { detail?: string } }; message?: string }
  return candidate.response?.data?.detail || candidate.message || '读取失败'
}

function applySheetWorkbook(payload: EastmoneySheetWorkbook | undefined) {
  if (!payload?.workbook || !Array.isArray(payload.sheets)) return
  sheetWorkbook.value = payload
  sheetReloadToken.value += 1
}

async function refreshSheetWorkbook(options: { silent?: boolean } = {}) {
  if (!options.silent) {
    sheetWorkbookLoading.value = true
  }
  try {
    applySheetWorkbook(await refreshEastmoneySheetWorkbook())
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    if (!options.silent) {
      sheetWorkbookLoading.value = false
    }
  }
}

function getSheetItem(key: string): EastmoneySheetWorkbookSheet | null {
  return sheetWorkbook.value?.sheets?.find((sheet) => sheet.key === key) ?? null
}

function getSheetWorkspaceKey(key: string) {
  const sheet = getSheetItem(key)
  return `${workbookId.value ?? 'none'}:${sheet?.sheet_id ?? 'none'}:${sheet?.updated_at ?? 0}:${sheetReloadToken.value}`
}

function setSheetWorkspaceRef(key: string, instance: unknown) {
  sheetWorkspaceRefs.value[key] = instance as NoteSheetWorkspaceExpose | null
}

function getSheetTabMenuSheet() {
  return getSheetItem(sheetTabMenu.value.key)
}

function getSheetWorkbookUrl(sheet: EastmoneySheetWorkbookSheet | null = getSheetTabMenuSheet()) {
  if (!workbookId.value) return ''
  const query = sheet ? `?sheet=${sheet.sheet_id}` : ''
  return `/workbook/${workbookId.value}${query}`
}

function getStandaloneSheetUrl(sheet: EastmoneySheetWorkbookSheet | null = getSheetTabMenuSheet()) {
  return sheet ? `/sheet/${sheet.sheet_id}` : ''
}

function toAbsoluteUrl(path: string) {
  return new URL(path, window.location.origin).toString()
}

async function copyTextToClipboard(text: string) {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text)
    return
  }

  const input = document.createElement('textarea')
  input.value = text
  input.setAttribute('readonly', 'readonly')
  input.style.position = 'fixed'
  input.style.left = '-9999px'
  document.body.appendChild(input)
  input.select()
  document.execCommand('copy')
  document.body.removeChild(input)
}

function positionSheetTabMenu(event: MouseEvent) {
  const viewportWidth = window.innerWidth || document.documentElement.clientWidth
  const viewportHeight = window.innerHeight || document.documentElement.clientHeight
  sheetTabMenu.value.x = Math.max(8, Math.min(event.clientX, viewportWidth - SHEET_TAB_CONTEXT_MENU_WIDTH - 8))
  sheetTabMenu.value.y = Math.max(8, Math.min(event.clientY, viewportHeight - SHEET_TAB_CONTEXT_MENU_HEIGHT - 8))
}

function openSheetTabMenu(event: MouseEvent, key: string) {
  if (!getSheetItem(key)) return
  sheetTabMenu.value.key = key
  sheetTabMenu.value.visible = true
  positionSheetTabMenu(event)
}

function closeSheetTabMenu() {
  sheetTabMenu.value.visible = false
}

async function openSheetSettingsFromTabMenu() {
  const key = sheetTabMenu.value.key
  closeSheetTabMenu()
  if (!key || !getSheetItem(key)) return
  if (activeTab.value !== key) {
    activeTab.value = key
  }
  const workspace = await waitForSheetWorkspaceRef(key)
  if (!workspace) {
    ElMessage.warning('工作表还在加载')
    return
  }
  workspace.openSheetSettings?.()
}

async function waitForSheetWorkspaceRef(key: string) {
  for (let attempt = 0; attempt < 6; attempt += 1) {
    await nextTick()
    const workspace = sheetWorkspaceRefs.value[key]
    if (workspace) return workspace
    await new Promise((resolve) => window.requestAnimationFrame(resolve))
  }
  return sheetWorkspaceRefs.value[key] ?? null
}

function openWorkbookFromTabMenu() {
  const url = getSheetWorkbookUrl()
  closeSheetTabMenu()
  if (!url) return
  window.open(url, '_blank', 'noopener')
}

function openSheetFromTabMenu() {
  const url = getStandaloneSheetUrl()
  closeSheetTabMenu()
  if (!url) return
  window.open(url, '_blank', 'noopener')
}

async function copyWorkbookLinkFromTabMenu() {
  const url = getSheetWorkbookUrl()
  closeSheetTabMenu()
  if (!url) return
  try {
    await copyTextToClipboard(toAbsoluteUrl(url))
    ElMessage.success('已复制工作簿链接')
  } catch {
    ElMessage.error('复制链接失败')
  }
}

async function copySheetLinkFromTabMenu() {
  const url = getStandaloneSheetUrl()
  closeSheetTabMenu()
  if (!url) return
  try {
    await copyTextToClipboard(toAbsoluteUrl(url))
    ElMessage.success('已复制工作表链接')
  } catch {
    ElMessage.error('复制链接失败')
  }
}

async function refreshSheetWorkbookFromTabMenu() {
  closeSheetTabMenu()
  await refreshSheetWorkbook()
}

function handleSheetTabMenuCommand(command: SheetTabMenuCommand) {
  switch (command) {
    case 'open_workbook':
      openWorkbookFromTabMenu()
      break
    case 'open_sheet':
      openSheetFromTabMenu()
      break
    case 'copy_workbook_link':
      void copyWorkbookLinkFromTabMenu()
      break
    case 'copy_sheet_link':
      void copySheetLinkFromTabMenu()
      break
    case 'configure':
      void openSheetSettingsFromTabMenu()
      break
    case 'refresh':
      void refreshSheetWorkbookFromTabMenu()
      break
  }
}

function handleGlobalPointerDown(event: MouseEvent) {
  if (!sheetTabMenu.value.visible) return
  const target = event.target as HTMLElement | null
  if (target?.closest('.sheet-tab-context-menu')) return
  closeSheetTabMenu()
}

function handleGlobalKeyDown(event: KeyboardEvent) {
  if (event.key === 'Escape') closeSheetTabMenu()
}

async function loadLatestAssetSnapshot() {
  try {
    latestAssetSnapshot.value = (await fetchLatestEastmoneyAssetSnapshot()).item
  } catch {
    latestAssetSnapshot.value = null
  }
}

async function fetchBatchTradeRecords() {
  const limit = 1000
  const firstPage = await fetchEastmoneyTradeRecords({ limit, offset: 0 })
  const items = [...firstPage.items]
  for (let offset = limit; offset < firstPage.total; offset += limit) {
    const page = await fetchEastmoneyTradeRecords({ limit, offset })
    items.push(...page.items)
  }
  return items
}

async function loadBatchMarketQuotes() {
  try {
    const quotePage = await fetchLatestEastmoneyMarketQuotes()
    batchMarketQuotes.value = quotePage.items
    batchQuoteError.value = ''
  } catch (error) {
    console.warn('Failed to load eastmoney market quote cache:', error)
  }
}

async function refreshBatchMarketQuotes(options: { silent?: boolean } = {}) {
  if (batchQuoteRefreshing.value) return
  if (document.hidden) return
  batchQuoteRefreshing.value = true
  try {
    const result = await refreshEastmoneyMarketQuotes()
    batchMarketQuotes.value = result.items
    batchQuoteError.value = result.error || ''
    if (result.error) {
      console.warn(result.error)
      if (!options.silent) ElMessage.warning(result.error)
    }
  } catch (error) {
    batchQuoteError.value = getErrorMessage(error)
    console.warn('Failed to refresh eastmoney market quotes:', error)
    if (!options.silent) ElMessage.warning(batchQuoteError.value)
  } finally {
    batchQuoteRefreshing.value = false
  }
}

function startBatchQuoteRefreshTimer() {
  stopBatchQuoteRefreshTimer()
  batchQuoteRefreshTimer = window.setInterval(() => {
    void refreshBatchMarketQuotes({ silent: true })
  }, 60000)
}

function stopBatchQuoteRefreshTimer() {
  if (batchQuoteRefreshTimer != null) {
    window.clearInterval(batchQuoteRefreshTimer)
    batchQuoteRefreshTimer = undefined
  }
}

function handleVisibilityChange() {
  if (!document.hidden) {
    void refreshBatchMarketQuotes({ silent: true })
  }
}

async function loadBatchProfileData() {
  batchProfileLoading.value = true
  try {
    const [tradeRecords, positionPage] = await Promise.all([
      fetchBatchTradeRecords(),
      fetchLatestEastmoneyPositions(),
    ])
    batchTradeRecords.value = tradeRecords
    batchPositions.value = positionPage.items
    const options = buildBatchSecurityOptions(tradeRecords, positionPage.items)
    if (!options.length) {
      selectedBatchSecurityKey.value = ''
    } else if (!selectedBatchSecurityKey.value || !options.some((option) => option.key === selectedBatchSecurityKey.value)) {
      selectedBatchSecurityKey.value = getDefaultBatchSecurityKey(options)
    }
    void loadBatchMarketQuotes()
  } catch (error) {
    console.warn('Failed to load eastmoney batch profile data:', error)
    batchTradeRecords.value = []
    batchPositions.value = []
  } finally {
    batchProfileLoading.value = false
  }
}

async function openTradeAccountPage() {
  tradePageOpening.value = true
  pageError.value = ''
  try {
    const state = await openEastmoneyTradeAccountPage()
    if (state.login_required) {
      const durationText = state.login_duration_preset ? '在线时间已选 3 小时，' : ''
      if (state.captcha_ocr_filled && state.captcha_ocr_text) {
        ElMessage.info(`${durationText}验证码已尝试填入 ${state.captcha_ocr_text}，请核对后手动登录。`)
      } else {
        ElMessage.info(`${durationText}已打开东方财富登录页，请手动输入验证码并登录。`)
      }
    } else if (state.account_label) {
      ElMessage.success(`资金账户已登录：${state.account_label}`)
    } else {
      ElMessage.info('已打开东方财富登录页。')
    }
  } catch (error) {
    pageError.value = getErrorMessage(error)
    ElMessage.error(pageError.value)
  } finally {
    tradePageOpening.value = false
  }
}

async function syncToDatabase() {
  syncing.value = true
  pageError.value = ''
  try {
    const run = await syncEastmoneyTradeData(defaultSyncDateParams())
    applySheetWorkbook(run.sheet_workbook)
    if (run.status === 'login_required') {
      ElMessage.warning('证券交易系统未登录，请先打开登录页并完成资金账号登录。')
    } else if (run.status === 'success') {
      ElMessage.success(`同步完成：新增 ${run.inserted_count} 条，更新 ${run.updated_count} 条`)
      activeTab.value = 'operation-history'
    }
    await Promise.all([
      run.sheet_workbook ? Promise.resolve() : refreshSheetWorkbook({ silent: true }),
      loadLatestAssetSnapshot(),
      loadBatchProfileData(),
    ])
    void refreshBatchMarketQuotes({ silent: true })
  } catch (error) {
    pageError.value = getErrorMessage(error)
    ElMessage.error(pageError.value)
  } finally {
    syncing.value = false
  }
}

function extractClipboardImage(event: ClipboardEvent): File | null {
  const items = Array.from(event.clipboardData?.items || [])
  for (const item of items) {
    if (item.type.startsWith('image/')) {
      return item.getAsFile()
    }
  }
  return null
}

function toggleTradeDetailPasteImport() {
  pasteImportEnabled.value = !pasteImportEnabled.value
  if (pasteImportEnabled.value) {
    ElMessage.info('已准备导入东方财富手机交易明细，请直接粘贴截图。')
  }
}

async function importTradeDetailImage(image: File) {
  ocrImporting.value = true
  try {
    const result = await importEastmoneyTradeDetailFromOcr(image)
    const record = result.record
    const actionText = result.created ? '新增' : '更新'
    const recordName = record.security_code || record.security_name || '成交明细'
    ElMessage.success(`已${actionText} ${recordName} ${record.trade_date}，可继续粘贴`)
    activeTab.value = 'local-history'
    applySheetWorkbook(result.sheet_workbook)
    await Promise.all([
      result.sheet_workbook ? Promise.resolve() : refreshSheetWorkbook({ silent: true }),
      loadLatestAssetSnapshot(),
      loadBatchProfileData(),
    ])
    void refreshBatchMarketQuotes({ silent: true })
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    ocrImporting.value = false
  }
}

async function handleWindowPaste(event: ClipboardEvent) {
  if (!pasteImportEnabled.value || ocrImporting.value) return
  const image = extractClipboardImage(event)
  if (!image) return
  event.preventDefault()
  event.stopPropagation()
  await importTradeDetailImage(image)
}

onMounted(() => {
  window.addEventListener('paste', handleWindowPaste)
  window.addEventListener('mousedown', handleGlobalPointerDown)
  window.addEventListener('keydown', handleGlobalKeyDown)
  document.addEventListener('visibilitychange', handleVisibilityChange)
  void refreshSheetWorkbook()
  void loadLatestAssetSnapshot()
  void loadBatchProfileData()
  void loadBatchMarketQuotes()
  void refreshBatchMarketQuotes({ silent: true })
  startBatchQuoteRefreshTimer()
})

onBeforeUnmount(() => {
  window.removeEventListener('paste', handleWindowPaste)
  window.removeEventListener('mousedown', handleGlobalPointerDown)
  window.removeEventListener('keydown', handleGlobalKeyDown)
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  stopBatchQuoteRefreshTimer()
})
</script>

<template>
  <div class="eastmoney-page">
    <header class="page-toolbar">
      <div class="title-line">
        <h1>东方财富数据同步维护</h1>
        <el-tooltip placement="bottom-start">
          <template #content>
            <div class="tooltip-content">
              交易同步依赖东方财富资金账户网页登录态；先打开登录页手动登录，再同步到本地库。截图导入是独立的手动入口。
            </div>
          </template>
          <el-icon class="help-icon"><QuestionFilled /></el-icon>
        </el-tooltip>
        <el-tag v-if="accountLabel" size="small" effect="plain">{{ accountLabel }}</el-tag>
      </div>
      <div class="toolbar-actions">
        <div class="action-group">
          <el-button size="small" @click="$router.push('/notes/eastmoney/trade')">
            返回操作建议
          </el-button>
        </div>
        <div class="action-group">
          <el-button
            :icon="Link"
            :loading="tradePageOpening"
            size="small"
            @click="openTradeAccountPage"
          >
            登录页
          </el-button>
          <el-button
            :icon="Download"
            :loading="syncing"
            size="small"
            type="primary"
            @click="syncToDatabase"
          >
            同步到本地库
          </el-button>
        </div>
        <div class="action-group">
          <span class="action-group-label">手动导入</span>
          <el-button
            :icon="Upload"
            :loading="ocrImporting"
            size="small"
            :type="pasteImportEnabled ? 'primary' : 'default'"
            @click="toggleTradeDetailPasteImport"
          >
            {{ ocrImporting ? '识别中...' : pasteImportEnabled ? '关闭截图导入' : '粘贴截图导入' }}
          </el-button>
        </div>
      </div>
    </header>

    <el-alert
      v-if="pageError"
      class="page-alert"
      :title="pageError"
      type="error"
      :closable="false"
      show-icon
    />
    <section v-if="summaryItems.length" class="summary-strip">
      <div v-for="item in summaryItems" :key="item.label" class="summary-item">
        <span>{{ item.label }}</span>
        <strong :class="{ negative: item.negative }">{{ item.value }}</strong>
      </div>
      <div v-if="lastUpdatedAtText" class="summary-item muted">
        <span>资产更新时间</span>
        <strong>{{ lastUpdatedAtText }}</strong>
      </div>
    </section>

    <section class="batch-profile-section" v-loading="batchProfileLoading">
      <div class="batch-profile-header">
        <div class="batch-profile-title">
          <strong>批次剖面</strong>
          <span v-if="selectedBatchProfile">
            {{ selectedBatchProfile.market }}.{{ selectedBatchProfile.code }} {{ selectedBatchProfile.name }}
          </span>
          <span v-if="batchQuoteStatusText" class="batch-quote-status">{{ batchQuoteStatusText }}</span>
        </div>
        <div class="batch-profile-legend" aria-hidden="true">
          <span class="is-held">持仓</span>
          <span class="is-sold">已卖</span>
          <span class="is-profit">盈利</span>
          <span class="is-loss">亏损</span>
          <span class="is-fee">费用</span>
        </div>
        <el-select
          v-model="selectedBatchSecurityKey"
          class="batch-security-select"
          size="small"
          filterable
          placeholder="选择股票"
          :disabled="!batchSecurityOptions.length"
        >
          <el-option
            v-for="option in batchSecurityOptions"
            :key="option.key"
            :label="`${option.market}.${option.code} ${option.name}`"
            :value="option.key"
          />
        </el-select>
      </div>

      <BatchProfileBridge v-if="selectedBatchProfile" :profile="selectedBatchProfile" />
      <el-empty
        v-else
        class="batch-profile-empty"
        :description="batchProfileLoading ? '正在加载批次数据' : '暂无可视化批次数据'"
      />
    </section>

    <el-tabs v-model="activeTab" class="data-tabs" v-loading="sheetWorkbookLoading">
      <el-tab-pane
        v-for="tab in sheetTabs"
        :key="tab.key"
        :name="tab.key"
      >
        <template #label>
          <span
            class="sheet-tab-label"
            v-context-menu.prevent.stop="($event: MouseEvent) => (openSheetTabMenu($event, tab.key))"
          >
            {{ tab.label }}
          </span>
        </template>
        <NoteSheetWorkspace
          v-if="workbookId && tab.sheet"
          :ref="(instance) => setSheetWorkspaceRef(tab.key, instance)"
          class="eastmoney-sheet-workspace"
          :key="getSheetWorkspaceKey(tab.key)"
          :workbook-id="workbookId"
          :sheet-id="tab.sheet.sheet_id"
          default-height-mode="content"
          :show-sheet-menu="false"
          :empty-text="tab.emptyText"
        />
        <el-empty
          v-else
          :description="sheetWorkbookLoading ? '正在刷新表格文件' : tab.emptyText"
        />
      </el-tab-pane>
    </el-tabs>

    <teleport to="body">
      <div
        v-if="sheetTabMenu.visible"
        class="sheet-tab-context-menu"
        :style="{ left: `${sheetTabMenu.x}px`, top: `${sheetTabMenu.y}px` }"
        @mousedown.stop
        @contextmenu.prevent
      >
        <template v-for="item in sheetTabMenuItems" :key="item.command">
          <div v-if="item.divided" class="sheet-tab-context-menu-separator"></div>
          <button
            type="button"
            class="sheet-tab-context-menu-item"
            @click="handleSheetTabMenuCommand(item.command)"
          >
            {{ item.label }}
          </button>
        </template>
      </div>
    </teleport>

  </div>
</template>

<style scoped>
.eastmoney-page {
  display: flex;
  height: 100%;
  min-height: 100%;
  min-width: 0;
  flex-direction: column;
  gap: 12px;
  padding: 14px 16px 20px;
  color: #1f2937;
}

.page-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-bottom: 1px solid #e5e7eb;
  padding-bottom: 10px;
}

.title-line {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 8px;
}

.title-line h1 {
  margin: 0;
  font-size: 20px;
  font-weight: 650;
  letter-spacing: 0;
}

.help-icon {
  color: #64748b;
  cursor: help;
}

.tooltip-content {
  max-width: 280px;
  line-height: 1.5;
}

.toolbar-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 10px 14px;
}

.action-group {
  display: flex;
  align-items: center;
  gap: 6px;
}

.action-group-label {
  color: #64748b;
  font-size: 12px;
  white-space: nowrap;
}

.page-alert {
  flex: 0 0 auto;
}

.summary-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  align-items: flex-start;
  border-bottom: 1px solid #eef2f7;
  padding-bottom: 10px;
}

.summary-item {
  display: grid;
  grid-template-columns: auto;
  gap: 2px;
  min-width: 92px;
}

.summary-item span {
  color: #64748b;
  font-size: 12px;
}

.summary-item strong {
  color: #111827;
  font-size: 15px;
  font-weight: 650;
  letter-spacing: 0;
}

.summary-item strong.negative {
  color: #15803d;
}

.summary-item.muted strong {
  color: #475569;
  font-size: 13px;
  font-weight: 500;
}

.batch-profile-section {
  flex: 0 0 auto;
  min-width: 0;
  border-bottom: 1px solid #eef2f7;
  padding-bottom: 12px;
}

.batch-profile-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}

.batch-profile-title {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: 8px;
  flex: 1 1 auto;
}

.batch-profile-title strong {
  color: #111827;
  font-size: 14px;
  font-weight: 650;
}

.batch-profile-title span {
  overflow: hidden;
  color: #64748b;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.batch-profile-title .batch-quote-status {
  flex: 0 0 auto;
  color: #2563eb;
}

.batch-profile-legend {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 8px;
  color: #64748b;
  font-size: 12px;
}

.batch-profile-legend span {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}

.batch-profile-legend span::before {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  content: '';
}

.batch-profile-legend .is-held::before {
  background: rgba(37, 99, 235, 0.42);
}

.batch-profile-legend .is-sold::before {
  background: rgba(148, 163, 184, 0.38);
}

.batch-profile-legend .is-profit::before {
  background: rgba(239, 68, 68, 0.5);
}

.batch-profile-legend .is-loss::before {
  background: rgba(34, 197, 94, 0.5);
}

.batch-profile-legend .is-fee::before {
  background: rgba(234, 179, 8, 0.66);
}

.batch-security-select {
  width: 240px;
  flex: 0 0 auto;
}

.batch-profile-empty {
  --el-empty-padding: 10px 0;
}

.data-tabs {
  min-width: 0;
}

.data-tabs :deep(.el-tabs__content) {
  min-height: 0;
  overflow: visible;
}

.data-tabs :deep(.el-tab-pane) {
  min-height: 0;
}

.sheet-tab-label {
  display: inline-flex;
  align-items: center;
  height: 100%;
}

:global(.sheet-tab-context-menu) {
  position: fixed;
  z-index: 2500;
  min-width: 152px;
  padding: 4px;
  border: 1px solid #d8e4f7;
  border-radius: 6px;
  background: #fff;
  box-shadow: 0 10px 28px rgba(15, 23, 42, 0.14);
}

:global(.sheet-tab-context-menu-item) {
  display: block;
  width: 100%;
  padding: 7px 10px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: #1f2937;
  font: inherit;
  font-size: 13px;
  line-height: 1.2;
  text-align: left;
  cursor: pointer;
}

:global(.sheet-tab-context-menu-item:hover) {
  background: #eff6ff;
  color: #1d4ed8;
}

:global(.sheet-tab-context-menu-separator) {
  height: 1px;
  margin: 4px 2px;
  background: #e5e7eb;
}

@media (max-width: 760px) {
  .eastmoney-page {
    padding: 10px;
  }

  .page-toolbar {
    align-items: flex-start;
    flex-direction: column;
  }

  .toolbar-actions {
    justify-content: flex-start;
    width: 100%;
  }

  .action-group {
    flex-wrap: wrap;
  }

}
</style>
