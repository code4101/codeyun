<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type Handsontable from 'handsontable/base'
import { mountSheetFormulaBar, type SheetFormulaBarProps } from './SheetFormulaBar'
import type { mountSheetLookupPanel, SheetLookupPanelProps } from './SheetLookupPanel'
import type { mountSheetWorkspaceDialogs, SheetWorkspaceDialogs } from './mountSheetWorkspaceDialogs'
import type { SheetFormatDialogProps, SheetFormatOption, SheetFormatRow } from './SheetFormatDialog'
import type { mountSheetRichTextToolbar, SheetRichTextToolbarProps } from './SheetRichTextToolbar'
import type {
  ColumnFilterOptionStat, ColumnFilterOptionView, ColumnFilterOptionGroupView, ColumnFilterOptionListEntry,
  mountSheetColumnPopovers, SheetColumnPopoversProps,
} from './SheetColumnPopovers'
import { mountSheetPagination } from './mountSheetPagination'
import {
  getDefinedNameWorksheetScopeKey,
  isDefinedNameValid,
  validateDefinedNameDraftRows,
  type DefinedNameDraftRow,
  type DefinedNameScopeKey,
} from './sheetDefinedNames'
import { createSheetEditHistory } from './sheetEditHistory'
import {
  isSheetDraftForPage,
  normalizeNonNegativeInt,
  normalizePaginationDeletedRowIndexes,
  normalizePaginationRowIndexes,
  normalizePositivePageNumber,
  normalizeTimestampMs,
  readSheetDraft,
  sheetDraftKeys,
  withSheetDraftStorage,
  writeSheetDraft,
  type SheetDraftPayload as PersistedSheetDraft,
  type SheetPagePatchState,
} from './sheetDraft'

import type {
  AttendanceSheetRefundedCheckResponse,
  AttendanceCourseUpdateDataCourseType,
  AttendanceWjxDataItem,
} from '@/api/attendance'
import {
  fetchNoteSheet,
  fetchNoteSheetActiveClockinLinkDetectionRun,
  fetchNoteSheetActiveRegistrationMatchRun,
  fetchNoteSheetColumnOptions,
  fetchNoteSheetClockinLinkDetectionRun,
  fetchNoteSheetRegistrationMatchRun,
  fetchAttendanceCourseScriptStatuses,
  fetchWorkbookDefinedNames,
  fetchSheetDefinedNames,
  exportAttendanceSheet,
  exportNoteSheet,
  applyAttendanceVideoRevision,
  detectNoteSheetRegistrationUserId,
  generateAttendanceCourseScript,
  generateAttendanceCourseTemplate,
  getNoteSheetApiErrorStatus,
  importNoteSheetFromExcel,
  organizeAttendanceCourseScripts,
  patchNoteSheet,
  queryNoteSheet,
  setAttendanceRowCompleted,
  startNoteSheetClockinLinkDetectionRun,
  startNoteSheetRegistrationMatchRun,
  updateAttendanceLinkCounts,
  updateSheetDefinedNames,
  updateWorkbookDefinedNames,
  type AttendanceLinkCountFieldKey,
  type AttendanceCourseScriptStatusItem,
  type AttendanceVideoRevisionCell,
  type NoteSheetDefinedNameItem,
  type NoteSheetDefinedNameWorksheetScope,
  type NoteSheetDefinedNamesResponse,
  type NoteSheetAccessCapabilities,
  type NoteSheetPatchOperation,
  type NoteSheetColumnOptionItem,
  type NoteSheetExcelImportMode,
  type NoteSheetPaginationState,
  type NoteSheetClockinLinkDetectionRunResponse,
  type NoteSheetRegistrationMatchRunResponse,
  type NoteSheetResourceAccess,
  type WorkbookRefItem,
  sortNoteSheet,
  updateNoteSheet,
  type NoteSheetDetail,
} from '@/api/noteSheets'
import { createSaveMutationId, getSaveClientInstanceId } from '@/utils/saveMutationIdentity'
import {
  getStableVisualToken,
  resolveStableVisualTokens,
  stableHash32,
  type StableVisualColorOptions,
  type StableVisualToken,
} from '@/utils/stableVisualColor'
import {
  buildCodeyunUrlVariant,
  openUrlInNewWindow,
  type CodeyunLinkVariant,
} from '@/utils/codeyunLinks'
import { useUserStore } from '@/store/userStore'
import { useSheetExportAccess } from '@/features/sheets/useSheetExportAccess'
import { markBootPerf, markBootPerfAsync } from '@/utils/bootPerf'
import { attendanceFeedbackCorrectionExample } from '@/features/attendance/attendanceFeedbackExamples'
import type {
  ColumnMarkerStyle,
  ColumnNoteDisplayMode,
  RowMarkerNumbering,
  RowMarkerOrigin,
  SheetHeightMode,
  SheetMobileDefaultView,
  SheetViewSettings,
} from './sheetViewSettings'

markBootPerf('note-sheet-workspace.module')


let attendanceApiPromise: Promise<typeof import('@/api/attendance')> | null = null

async function loadAttendanceApi() {
  attendanceApiPromise ??= import('@/api/attendance')
  return attendanceApiPromise
}

const DEFAULT_SHEET_COLUMNS = ['列1', '列2', '列3'] as const
const CUSTOM_COLUMN_PREFIX = '自定义字段'
const REMOTE_SAVE_DEBOUNCE_MS = 1200
const LOCAL_UNDO_STACK_LIMIT = 40
const DEFAULT_PAGE_SIZE = 50
const TABLE_FONT_FAMILY = 'Inter, "Segoe UI", sans-serif'
const TABLE_FONT = `400 14px ${TABLE_FONT_FAMILY}`
const TABLE_HEADER_FONT = '600 13px Inter, "Segoe UI", sans-serif'
const MONOSPACE_FONT_FAMILY = 'Consolas, "Cascadia Mono", "SFMono-Regular", Menlo, Monaco, "Liberation Mono", "Courier New", monospace'
const TABLE_LINE_HEIGHT = 20
const TABLE_CELL_VERTICAL_PADDING = 4
const TABLE_CELL_HORIZONTAL_PADDING = 8
const TABLE_CELL_BORDER_WIDTH = 1
const DEFAULT_COLUMN_FONT_SIZE = 13
const DETAIL_VALUE_MIN_FONT_SIZE = DEFAULT_COLUMN_FONT_SIZE
const STUDENT_LOOKUP_KEY_FONT = `600 12px ${TABLE_FONT_FAMILY}`
const STUDENT_LOOKUP_MARKER_FONT = `700 12px ${TABLE_FONT_FAMILY}`
const STUDENT_LOOKUP_VALUE_FALLBACK_FONT = `400 ${DEFAULT_COLUMN_FONT_SIZE}px ${TABLE_FONT_FAMILY}`
const STUDENT_LOOKUP_KEY_MIN_WIDTH = 118
const STUDENT_LOOKUP_VALUE_MIN_WIDTH = 180
const STUDENT_LOOKUP_KEY_HORIZONTAL_PADDING = 18
const STUDENT_LOOKUP_VALUE_HORIZONTAL_PADDING = 20
const STUDENT_LOOKUP_KEY_MARKER_GAP = 6
const STUDENT_LOOKUP_PANEL_HORIZONTAL_PADDING = 24
const STUDENT_LOOKUP_PANEL_BORDER_WIDTH = 2
const MAX_COLUMN_FONT_SIZE = 32
const DEFAULT_COLUMN_DISPLAY_MODE: ColumnDisplayMode = 'single_line'
const DEFAULT_COLUMN_TEXT_ALIGN: ColumnTextAlign = 'auto'
const DEFAULT_DATE_DISPLAY_FORMAT = 'yyyy/m/d'
const DEFAULT_PERCENT_DISPLAY_FORMAT = '0%'
const EXCEL_DATE_UNIX_EPOCH_SERIAL = 25569
const MS_PER_DAY = 24 * 60 * 60 * 1000
const MIN_COLUMN_WIDTH = 88
const MAX_COLUMN_WIDTH = 360
const ROW_MARKER_MIN_COLUMN_WIDTH = 40
const ROW_MARKER_MAX_COLUMN_WIDTH = 76
const ROW_MARKER_WIDTH_PADDING = 18
const HEADER_WIDTH_PADDING = 34
const SHEET_VIEWPORT_BOTTOM_GAP = 18
const SHEET_HOT_ROW_RENDERING_OFFSET = 3
const INLINE_HEADER_INPUT_PADDING = 16
const INVALID_VALUE_HIGHLIGHT_COLOR = '#E98296'
const DUPLICATE_HIGHLIGHT_PALETTE = Object.freeze([
  '#4F83F1',
  '#2F9E8F',
  '#C97A1F',
  '#C95A8A',
  '#7D5AF0',
  '#2F7FD1',
  '#C2553D',
  '#6F9B2D',
  '#9A56C8',
  '#1C8A70',
  '#B66A17',
  '#4C6DE0',
])
const HEADER_THEME_MIN_ADJACENT_HUE_DISTANCE = 56
const HEADER_THEME_MIN_USED_HUE_DISTANCE = 24
const HASH_COLOR_MIN_ADJACENT_HUE_DISTANCE = 84
const HASH_COLOR_MIN_USED_HUE_DISTANCE = 22
const HASH_COLOR_SEED_COLLATOR = new Intl.Collator('zh-Hans-CN', { numeric: true, sensitivity: 'base' })
const DEFAULT_CELL_TEXT_COLOR = '#111827'
const DEFAULT_CELL_BACKGROUND_COLOR = '#FEF3C7'
const DEFAULT_RICH_TEXT_INLINE_TEXT_COLOR = '#FF0000'
const RICH_TEXT_INLINE_TOOLBAR_COLORS_STORAGE_KEY = 'codeyun.noteSheet.richTextInlineToolbarColors.v1'
const FORMULA_CELL_REFERENCE_RE = /(^|[^A-Za-z0-9_.$])(\$?)([A-Za-z]{1,3})(\$?)(\d+)(?![A-Za-z0-9_(!])/g
const MULTI_TEXT_ITEM_SEPARATOR_RE = /[,\uFF0C\u3001;\uFF1B\r\n]+/g
const ATTENDANCE_SUMMARY_WORKBOOK_ID = 2
const ATTENDANCE_SUMMARY_SHEET_ID = 4
const NIANZHU_CHUANGGUAN_WORKBOOK_ID = 7
const NIANZHU_CHUANGGUAN_TITLE_KEYWORD = '念住闯关'
const ATTENDANCE_WJX_DATA_TITLE = '问卷数据'
const ATTENDANCE_WJX_SEQUENCE_HEADER = '序号'
const ATTENDANCE_WJX_AI_HEADER = 'AI初判'
const ATTENDANCE_WJX_SIGNAL_HEADERS = ['提交时间', '课程', '修正需求', '处理状态']
const ATTENDANCE_COMPLETED_ROW_BACKGROUND = '#f2f2f2'
const ATTENDANCE_QUALIFIED_BACKGROUND = '#80FF80'
const STUDENT_LOOKUP_SEQUENCE_HEADER = '序号'
const STUDENT_LOOKUP_GROUP_HEADER = '分组'
const STUDENT_LOOKUP_COURSE_HEADER = '课程'
const STUDENT_LOOKUP_SUBMITTED_AT_HEADER = '提交时间'
const STUDENT_LOOKUP_NUMBER_HEADER = '学号'
const STUDENT_LOOKUP_REAL_NAME_HEADER = '姓名'
const STUDENT_LOOKUP_NICKNAME_HEADER = '昵称'
const REGISTRATION_TRACKING_GROUP_HEADER = '追踪分组'
const REGISTRATION_TRACKING_STATUS_HEADER = '追踪状态'
const REGISTRATION_TRACKING_DEADLINE_HEADER = '追踪截止日'
const REGISTRATION_TRACKING_FROZEN_AT_HEADER = '冻结时间'
const REGISTRATION_ACTIVE_GROUP = 'B组'
const REGISTRATION_FROZEN_GROUP = 'A组'
const REGISTRATION_ACTIVE_STATUS = '追踪中'
const REGISTRATION_FROZEN_STATUS = '已冻结'
const REGISTRATION_AUTO_SUBMITTED_AT_TEXT_COLOR = '#9CA3AF'
const STUDENT_LOOKUP_QUESTIONNAIRE_SIGNAL_HEADERS = ['提交时间', '修正需求', '补充说明', '处理状态']
const STUDENT_LOOKUP_QUESTIONNAIRE_TITLE_HEADERS = new Set(['序号', '提交时间'])
const STUDENT_LOOKUP_QUESTIONNAIRE_CONTEXT_HEADERS = new Set(['课程', '考勤负责人'])
const STUDENT_LOOKUP_QUESTIONNAIRE_IDENTITY_HEADERS = new Set(['学号', '姓名', '昵称'])
const STUDENT_LOOKUP_COLLATOR = new Intl.Collator('zh-Hans-CN', { numeric: true, sensitivity: 'base' })
const DEFERRED_CELL_SELECTION_DRAG_THRESHOLD_PX = 8
const PAGED_ROW_EXPANSION_MESSAGE = '分页模式下不能跨页粘贴并自动新增行。请切到最后一页追加，或关闭分页后再粘贴。'
const PAGED_AUTO_ROW_INSERT_MESSAGE = '分页模式只允许在最后一页自动新增行。请切到最后一页追加，或关闭分页后再操作。'
const SHEET_CELL_ACTION_EXCEL_IMPORT_RESET = 'excel_import_reset'
const SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT = 'registration_add_student'
const SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH = 'registration_order_match'
const SHEET_CELL_ACTION_REGISTRATION_USER_MATCH = 'registration_user_match'
const SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE = 'registration_composite_update'
const SHEET_CELL_ACTION_SHEET_EXPORT = 'sheet_export'
const SHEET_CELL_ACTION_ATTENDANCE_EXPORT = 'attendance_export'
const SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT = 'clockin_link_detect'
const SHEET_CELL_ACTION_ATTENDANCE_COURSE_UPDATE_DATA = 'attendance_course_update_data'
const SHEET_CELL_ACTION_ATTENDANCE_VIDEO_REVISION = 'attendance_video_revision'
const SHEET_CELL_ACTION_LABELS = {
  [SHEET_CELL_ACTION_EXCEL_IMPORT_RESET]: '导入excel',
  [SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT]: '新增学员',
  [SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH]: '更新订单匹配',
  [SHEET_CELL_ACTION_REGISTRATION_USER_MATCH]: '更新用户匹配',
  [SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE]: '综合更新',
  [SHEET_CELL_ACTION_SHEET_EXPORT]: '导出excel',
  [SHEET_CELL_ACTION_ATTENDANCE_EXPORT]: '导出excel',
  [SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT]: '自动检测打卡链接',
  [SHEET_CELL_ACTION_ATTENDANCE_COURSE_UPDATE_DATA]: '更新数据',
  [SHEET_CELL_ACTION_ATTENDANCE_VIDEO_REVISION]: '修订视频数据',
} as const
const EXCEL_IMPORT_ACTION_LABEL = SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_EXCEL_IMPORT_RESET]
function normalizeLegacySheetCellActionLabel(value: string) {
  return value.replace(/\s+/g, '').toLowerCase()
}
const LEGACY_SHEET_CELL_ACTION_LABEL_TYPES = new Map<string, keyof typeof SHEET_CELL_ACTION_LABELS>([
  [normalizeLegacySheetCellActionLabel(EXCEL_IMPORT_ACTION_LABEL), SHEET_CELL_ACTION_EXCEL_IMPORT_RESET],
  [normalizeLegacySheetCellActionLabel(SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT]), SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT],
  [normalizeLegacySheetCellActionLabel(SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH]), SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH],
  [normalizeLegacySheetCellActionLabel(SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_REGISTRATION_USER_MATCH]), SHEET_CELL_ACTION_REGISTRATION_USER_MATCH],
  [normalizeLegacySheetCellActionLabel(SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE]), SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE],
  [normalizeLegacySheetCellActionLabel(SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_ATTENDANCE_EXPORT]), SHEET_CELL_ACTION_ATTENDANCE_EXPORT],
  [normalizeLegacySheetCellActionLabel(SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT]), SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT],
])
const SHEET_CELL_ACTION_BUTTON_TRIGGER_GUARD_MS = 700
const REGISTRATION_MATCH_RUN_POLL_MS = 2000
const INITIAL_SHEET_ACTION_STATUS_REFRESH_DELAY_MS = 1600
const REGISTRATION_ORDER_MATCH_HEADERS = ['订单日期', '商户订单号', '订单金额', '已返款']
const REGISTRATION_USER_MATCH_HEADERS = ['用户ID', '匹配得分']
const REGISTRATION_STANDARD_USER_ID_HEADERS = new Set(['用户ID', '关联用户ID'])
const REGISTRATION_STANDARD_USER_ID_HEADER_BACKGROUND = '#9DC3E6'
const ATTENDANCE_FIELD_BINDINGS = {
  courseType: { header: '课程类型', fallbackIndex: 0 },
  onlineSheet: { header: '在线考勤表', fallbackIndex: 2 },
  lessonLinks: { header: '课次链接', fallbackIndex: 4 },
  clockinLinks: { header: '打卡链接', fallbackIndex: 5 },
  completedDate: { header: '考勤实际完成结点', fallbackIndex: 10 },
} as const
const ATTENDANCE_VIDEO_REVISION_LABELS = [
  '当堂完成',
  '第1天回放',
  '第2天回放',
  '第3天回放',
  '1遍',
  '2遍',
  '3遍',
  '准时完成',
  '延1周完成',
  '延2周完成',
  '延3周完成',
] as const
const ATTENDANCE_TIMED_VIDEO_REVISION_LABELS = new Set(['当堂完成', '第1天回放', '第2天回放', '第3天回放'])
const ATTENDANCE_CHALLENGE_VIDEO_REVISION_LABELS = new Set(['1遍', '2遍', '3遍'])
const ATTENDANCE_LEGACY_VIDEO_REVISION_LABELS = new Set(['准时完成', '延1周完成', '延2周完成', '延3周完成'])
const ATTENDANCE_NON_VIDEO_HEADERS = new Set([
  '报名日期',
  '分组',
  '学号',
  '姓名',
  '昵称',
  '用户ID',
  '禅客',
  '考试资格',
  '优秀学员评分',
  '完成视频数',
  '视频应返款',
  '打卡应返款',
  '总应返款',
  '订单金额',
  '已返款',
  '当前应返款',
  '打卡数',
  '共学打卡',
  '共修打卡',
])
const FULL_ACCESS_CAPABILITIES: NoteSheetAccessCapabilities = {
  can_read: true,
  can_use_local_view: true,
  can_edit_data: true,
  editable_data_columns: [],
  can_edit_config: true,
  can_run_sheet_actions: true,
  can_manage_access: true,
}
const INLINE_READONLY_ACCESS_CAPABILITIES: NoteSheetAccessCapabilities = {
  can_read: true,
  can_use_local_view: true,
  can_edit_data: false,
  editable_data_columns: [],
  can_edit_config: false,
  can_run_sheet_actions: false,
  can_manage_access: false,
}
const COLUMN_SETTINGS_KEYS = [
  'value_type',
  'text_rule',
  'value_mode',
  'filter_enabled',
  'display_format',
  'allow_empty',
  'display_mode',
  'align',
  'trim_whitespace',
  'duplicate_value_highlight',
  'hash_color_mode',
  'hash_color_tone',
  'width_mode',
  'width_value',
  'font_family',
  'font_size',
] as const satisfies readonly ColumnSettingsDraftKey[]

type SheetInlineCell = {
  value?: string
  link?: SheetCellLink
}
type SheetStoredCell = string | SheetInlineCell
type SheetRow = string[]
type SheetStoredRow = SheetStoredCell[]
type ColumnFilterNumberOperator = 'eq' | 'neq' | 'gt' | 'gte' | 'lt' | 'lte' | 'between'
type ColumnFilterState = {
  query: string
  excludedValues: string[]
  dateStart: string
  dateEnd: string
  numberOperator: ColumnFilterNumberOperator
  numberValue: string
  numberValueTo: string
}
type ExternalSheetRowFilterOperator =
  | 'eq'
  | 'neq'
  | 'in'
  | 'not_in'
  | 'contains'
  | 'not_contains'
  | 'gte'
  | 'lte'
  | 'between'
type ExternalSheetRowFilterMatcher = {
  kind?: 'all' | 'none' | 'field' | 'full_text_contains'
  field?: string | null
  op?: ExternalSheetRowFilterOperator | null
  value?: unknown
  values?: unknown[]
}
type ExternalSheetRowFilterRule = {
  action?: 'include' | 'exclude' | 'filter'
  matcher?: ExternalSheetRowFilterMatcher | null
}
type ExternalSheetRowFilterProgram = {
  default?: boolean
  rules?: ExternalSheetRowFilterRule[]
}
type NormalizedExternalSheetRowFilterMatcher = Required<ExternalSheetRowFilterMatcher>
type NormalizedExternalSheetRowFilterRule = {
  action: 'include' | 'exclude' | 'filter'
  matcher: NormalizedExternalSheetRowFilterMatcher
}
type NormalizedExternalSheetRowFilterProgram = {
  default: boolean
  rules: NormalizedExternalSheetRowFilterRule[]
}
type ColumnFilterGlobalOptionsCacheEntry = {
  options: ColumnFilterOptionStat[]
  totalRows: number
  sheetVersion: number
}
const COLUMN_FILTER_OPTION_GROUP_MIN_CHILDREN = 3
const DEFAULT_COLUMN_FILTER_NUMBER_OPERATOR: ColumnFilterNumberOperator = 'gte'
const COLUMN_FILTER_NUMBER_OPERATOR_OPTIONS: { value: ColumnFilterNumberOperator; label: string }[] = [
  { value: 'eq', label: '=' },
  { value: 'neq', label: '≠' },
  { value: 'gt', label: '>' },
  { value: 'gte', label: '≥' },
  { value: 'lt', label: '<' },
  { value: 'lte', label: '≤' },
  { value: 'between', label: '范围' },
]
type SheetGridChangeRecord = {
  rowIndex: number
  hotColumnIndex: number
  columnIndex: number
  previousValue: unknown
  nextValue: unknown
}

type ColumnDisplayMode = 'wrap' | 'single_line'
type FormulaReferenceOrigin = 'data' | 'sheet' | 'sheet_v2'
const DEFAULT_SHEET_HEIGHT_MODE: SheetHeightMode = 'content'
type SortDirection = 'asc' | 'desc'
type ColumnWidthMode = 'adaptive' | 'fixed'
type ColumnValueType = 'text' | 'multi_text' | 'number' | 'percent' | 'date'
type ColumnTextRule = 'none' | 'phone' | 'id_card'
type ColumnBaseType = 'text' | 'number' | 'time'
type ColumnSubType = 'plain_text' | 'multi_text' | 'phone' | 'id_card' | 'number' | 'percent' | 'date'
type ColumnValueMode = 'free' | 'fixed_options'
type ColumnFilterEnabledMode = 'enabled' | 'disabled'
type ColumnTextAlign = 'auto' | 'left' | 'center' | 'right'
type ColumnHashColorMode = 'none' | 'text' | 'background'
type ColumnHashColorTone = 'light' | 'dark'
type ColumnFontFamily = 'default' | 'monospace'
type CellFontFamily = ColumnFontFamily
type CellTextAlign = Exclude<ColumnTextAlign, 'auto'>
type CellVerticalAlign = 'top' | 'middle' | 'bottom'
type CellFormatType = 'normal' | 'rich_text'
type StoredCellFormatType = Exclude<CellFormatType, 'normal'>

type SheetHeaderCellStyle = {
  background_color?: string
  text_color?: string
}

type SheetHeaderThemeCell = {
  seed: string
  hue: number | null
}

type SheetHeaderGroupCell = SheetHeaderCellStyle & {
  label: string
  colspan?: number
}

type SheetMergedCell = {
  row: number
  col: number
  rowspan: number
  colspan: number
}

type SheetCellLink = {
  url: string
  title?: string
}

type SheetCellActionType = keyof typeof SHEET_CELL_ACTION_LABELS

type SheetCellAction = {
  type: SheetCellActionType
  label?: string
}

type SheetCellStyle = {
  background_color?: string
  text_color?: string
  font_family?: CellFontFamily
  font_size?: number
  text_align?: CellTextAlign
  vertical_align?: CellVerticalAlign
}

type SheetRichTextStyle = {
  text_color?: string
  background_color?: string
  bold?: boolean
  italic?: boolean
  underline?: boolean
}

type SheetRichTextSpan = {
  start: number
  end: number
  style: SheetRichTextStyle
}

type SheetRichText = {
  spans?: SheetRichTextSpan[]
}

type SheetRichTextSegment = {
  text: string
  style: SheetRichTextStyle | null
}

type SheetResolvedCellValueStyle = {
  backgroundColor?: string
  color?: string
  fontFamily?: string
  fontSize?: string
  lineHeight?: string
  textAlign?: CellTextAlign
}

type HashColorStyle = {
  backgroundColor?: string
  color?: string
}

type SheetCellMeta = {
  cell_type?: StoredCellFormatType
  link?: SheetCellLink
  action?: SheetCellAction
  style?: SheetCellStyle
  rich_text?: SheetRichText
}

type SheetCellMetaMap = Record<string, SheetCellMeta>

type SheetCellMetaPatchResult = {
  documentRow: number
  column: number
  expectedMeta: SheetCellMeta | null
  meta: SheetCellMeta | null
}

type SheetEntityRowKind = 'header_group' | 'field' | 'field_note' | 'data'

type SheetEntityColumn = {
  id: string
  header: string
}

type SheetEntityRow = {
  id: string
  kind: SheetEntityRowKind
  hidden?: boolean
}

type SheetEntityCell = SheetCellMeta & {
  value?: string
}

type SheetEntityCellMap = Record<string, Record<string, SheetEntityCell>>

type SheetCellStyleDraft = {
  cell_type: CellFormatType | ''
  background_color: string
  text_color: string
  font_family: CellFontFamily | ''
  font_size: number | null
  text_align: CellTextAlign | ''
  vertical_align: CellVerticalAlign | ''
}

type SheetCellStyleField = keyof SheetCellStyle
type SheetCellFormatDraftField = keyof SheetCellStyleDraft
type SheetCellColorField = 'background_color' | 'text_color'
type SheetRichTextColorField = 'text_color' | 'background_color'

type SheetCellStyleDraftTouched = Record<SheetCellFormatDraftField, boolean>

type SelectedDataCell = {
  row: number
  column: number
  documentRow: number
}

type FormulaBarCell = {
  gridRow: number
  dataRow: number
  column: number
  documentGridRow: number
}

type SheetPerfLogPhase = {
  name: string
  ms: number
}

type SheetPerfLogEntry = {
  id: number
  type: string
  at: number
  sheetId: number | null
  sheetTitle: string
  row?: number
  hotColumn?: number
  column?: number
  dataRow?: number
  documentGridRow?: number
  address?: string
  valueLength?: number
  formulaBarFocused?: boolean
  force?: boolean
  waitMs?: number
  duration?: number
  perfStart?: number
  perfEnd?: number
  renderId?: number
  isForced?: boolean
  exit?: string
  phases?: SheetPerfLogPhase[]
  totalMs?: number
  nextFrameMs?: number
  detail?: Record<string, unknown>
}

type SheetPerfMetricSummary = {
  metric: string
  count: number
  avg: number
  p50: number
  p90: number
  max: number
}

type SheetPerfSummary = {
  enabled: boolean
  count: number
  sheetId: number | null
  sheetTitle: string
  metrics: SheetPerfMetricSummary[]
}

type SheetPerfLogger = {
  enabled: boolean
  entries: SheetPerfLogEntry[]
  enable: () => void
  disable: () => void
  clear: () => void
  flush: () => Promise<void>
  dump: () => SheetPerfLogEntry[]
  table: () => void
  summary: () => SheetPerfSummary
  copy: () => Promise<string>
}

type SheetPerfWindow = Window & {
  __codeyunSheetPerf?: SheetPerfLogger
}

type SheetPerfLogContext = Partial<Omit<SheetPerfLogEntry, 'id' | 'type' | 'at' | 'sheetId' | 'sheetTitle' | 'phases' | 'totalMs' | 'nextFrameMs'>>

type SheetPerfTrace = {
  mark: (name: string) => void
  finish: (detail?: SheetPerfLogContext) => void
}

type SheetPerfPatchedHandsontable = Handsontable & {
  __codeyunSheetPerfPatched?: boolean
  __codeyunSheetPerfPendingRenderReason?: string
  __codeyunSheetPerfOriginalRender?: (...args: unknown[]) => unknown
  __codeyunSheetPerfOriginalUpdateSettings?: (...args: unknown[]) => unknown
  __codeyunSheetPerfOriginalLoadData?: (...args: unknown[]) => unknown
  render: (...args: unknown[]) => unknown
  updateSettings: (...args: unknown[]) => unknown
  loadData: (...args: unknown[]) => unknown
}

type SheetHotInternalOverlays = {
  syncScrollPositions?: () => void
  syncScrollWithMaster?: () => void
  adjustElementsSize?: () => void
  refresh?: (fastDraw?: boolean) => void
  refreshAll?: () => void
}

type SheetHotInternalWalkontable = {
  wtOverlays?: SheetHotInternalOverlays
  draw?: (fastDraw?: boolean) => void
  selectionManager?: {
    refreshAllBorderHandleStyles?: () => void
  }
}

type SheetHotInternalView = {
  adjustElementsSize?: () => void
  _wt?: SheetHotInternalWalkontable
}

type SheetHotWithInternalView = Handsontable & {
  view?: SheetHotInternalView
}

type SheetHotMergeCellsPlugin = {
  clearCollections?: () => void
  mergedCellsCollection?: {
    clear?: () => void
  } | null
}

type SheetPerfInputMarker = {
  kind: 'mouse' | 'keyboard'
  at: number
  row?: number
  hotColumn?: number
  key?: string
  button?: number
}

type SheetPerfRenderState = {
  id: number
  start: number
  isForced: boolean
  cellCount: number
  cellMetaCount: number
  cellMetaMs: number
  rowHeightCount: number
  rowHeightMs: number
  rendererCount: number
  rendererMs: number
  selectionId?: number
  selectionAddress?: string
  selectionRow?: number
  selectionHotColumn?: number
}

type SelectedSheetCell = {
  row: number
  column: number
  documentRow: number
}

type SheetSelectionRange = [number, number, number, number]

type DeferredCellSelectionState = {
  startRow: number
  startHotColumn: number
  startX: number
  startY: number
  dragged: boolean
  previousSelection: SheetSelectionRange | null
  previousFormulaBarCell: FormulaBarCell | null
  previousSheetHeaderCell: SelectedSheetHeaderCell | null
}

type SheetActiveEditor = {
  row?: number
  col?: number
  TD?: HTMLElement
  TEXTAREA?: HTMLElement
  TEXTAREA_PARENT?: HTMLElement
  isOpened?: () => boolean
  finishEditing?: (restoreOriginalValue?: boolean) => void
  getValue?: () => unknown
  setValue?: (value: unknown) => void
  focus?: () => void
}

type CellMouseSelectionController = {
  row?: boolean
  column?: boolean
  cell?: boolean
}

type SelectedSheetHeaderCell = {
  column: number
  headerLevel: number
}

type LinkDialogTarget =
  | { kind: 'cell'; row: number; column: number }
  | { kind: 'column_header'; column: number }

type FormulaReferenceEditTarget =
  | { kind: 'formula-bar' }
  | { kind: 'inline'; editor: SheetActiveEditor }

type FormulaReferenceInsertionTarget = FormulaReferenceEditTarget & {
  currentValue: string
  selectionStart: number
  selectionEnd: number
}

type FormulaReferenceRangeState = {
  target: FormulaReferenceEditTarget
  prefix: string
  suffix: string
  startRow: number
  startColumn: number
  currentRow: number
  currentColumn: number
  cursorPosition: number
}

type FormulaReferenceRangeBounds = {
  startRow: number
  startColumn: number
  currentRow: number
  currentColumn: number
}

type FormulaReferenceReplacementSpan = {
  target: FormulaReferenceEditTarget
  start: number
  end: number
  text: string
}

type RichTextInlineToolbarTarget = {
  cell: SelectedSheetCell
  text: string
  selectionStart: number
  selectionEnd: number
  scope: 'selection' | 'cell'
}

type RichTextContentEditorState = {
  visible: boolean
  cell: SelectedSheetCell | null
  text: string
  spans: SheetRichTextSpan[]
  left: number
  top: number
  width: number
  height: number
  style: Record<string, string>
}

type RichTextInlineToolbarState = {
  visible: boolean
  x: number
  y: number
  target: RichTextInlineToolbarTarget | null
}

type FormulaReferenceArrowDirection = {
  rowDelta: number
  columnDelta: number
}

type SheetColumnConfig = {
  value_type?: ColumnValueType
  text_rule?: Exclude<ColumnTextRule, 'none'>
  value_mode?: Exclude<ColumnValueMode, 'free'>
  filter_enabled?: boolean
  display_format?: string
  allow_empty?: boolean
  display_mode?: ColumnDisplayMode
  align?: Exclude<ColumnTextAlign, 'auto'>
  trim_whitespace?: boolean
  duplicate_value_highlight?: boolean
  hash_color_mode?: Exclude<ColumnHashColorMode, 'none'>
  hash_color_tone?: ColumnHashColorTone
  width_mode?: ColumnWidthMode
  font_family?: Exclude<ColumnFontFamily, 'default'>
  font_size?: number
  hidden?: boolean
  restore_index?: number
  header_background_color?: string
  header_text_color?: string
  note?: string
  header_link?: SheetCellLink
}

type ColumnSettingsDraft = {
  value_type: ColumnValueType
  text_rule: ColumnTextRule
  value_mode: ColumnValueMode
  filter_enabled: boolean
  display_format: string
  allow_empty: boolean
  display_mode: ColumnDisplayMode
  align: ColumnTextAlign
  trim_whitespace: boolean
  duplicate_value_highlight: boolean
  hash_color_mode: ColumnHashColorMode
  hash_color_tone: ColumnHashColorTone
  width_mode: ColumnWidthMode
  width_value: number
  font_family: ColumnFontFamily
  font_size: number
}

type ColumnSettingsDraftKey = keyof ColumnSettingsDraft
type ColumnSettingsTouchedState = Record<ColumnSettingsDraftKey, boolean>
type ColumnSettingsMixedState = Record<ColumnSettingsDraftKey, boolean>

type ColumnInsertionTemplate = {
  targetIndex: number
  width: number
  config: SheetColumnConfig | null
  cellStyles: {
    row: number
    style: SheetCellStyle
  }[]
}

type RowInsertionTemplate = {
  targetDocumentRow: number
  cellStyles: {
    column: number
    style: SheetCellStyle
  }[]
}

const COLUMN_FONT_FAMILY_OPTIONS = [
  { label: '默认', value: 'default' },
  { label: '等宽', value: 'monospace' },
] as const

const COLUMN_BASE_TYPE_OPTIONS = [
  { label: '文本', value: 'text' },
  { label: '数值', value: 'number' },
  { label: '时间', value: 'time' },
] as const satisfies readonly { label: string; value: ColumnBaseType }[]

const COLUMN_SUB_TYPE_OPTIONS = {
  text: [
    { label: '普通', value: 'plain_text' },
    { label: '多值', value: 'multi_text' },
    { label: '手机', value: 'phone' },
    { label: '身份证', value: 'id_card' },
  ],
  number: [
    { label: '普通', value: 'number' },
    { label: '百分比', value: 'percent' },
  ],
  time: [
    { label: '日期', value: 'date' },
  ],
} as const satisfies Record<ColumnBaseType, readonly { label: string; value: ColumnSubType }[]>

const COLUMN_VALUE_MODE_OPTIONS = [
  { label: '自由', value: 'free' },
  { label: '选项', value: 'fixed_options' },
] as const

const COLUMN_FILTER_ENABLED_OPTIONS = [
  { label: '关闭', value: 'disabled' },
  { label: '开启', value: 'enabled' },
] as const satisfies readonly { label: string; value: ColumnFilterEnabledMode }[]

const CELL_FONT_FAMILY_OPTIONS = [
  { label: '跟随字段', value: '' },
  ...COLUMN_FONT_FAMILY_OPTIONS,
] as const

const CELL_TEXT_ALIGN_OPTIONS = [
  { label: '跟随字段', value: '' },
  { label: '左对齐', value: 'left' },
  { label: '居中', value: 'center' },
  { label: '右对齐', value: 'right' },
] as const satisfies readonly { label: string; value: CellTextAlign | '' }[]

const CELL_VERTICAL_ALIGN_OPTIONS = [
  { label: '默认', value: '' },
  { label: '顶部', value: 'top' },
  { label: '居中', value: 'middle' },
  { label: '底部', value: 'bottom' },
] as const satisfies readonly { label: string; value: CellVerticalAlign | '' }[]

const CELL_FORMAT_TYPE_OPTIONS = [
  { label: '普通', value: 'normal' },
  { label: '富文本', value: 'rich_text' },
] as const satisfies readonly { label: string; value: CellFormatType }[]

type SheetDocument = {
  schema_version: 1
  columns: string[]
  column_ids?: string[]
  rows: SheetStoredRow[]
  row_ids?: string[]
  grid_rows?: SheetStoredRow[]
  data_start_row?: number
  field_row_index?: number
  merged_cells?: SheetMergedCell[]
  formula_reference_origin?: FormulaReferenceOrigin
  header_groups?: SheetHeaderGroupCell[][]
  cell_meta?: SheetCellMetaMap
  entity_columns?: SheetEntityColumn[]
  entity_rows?: SheetEntityRow[]
  entity_cells?: SheetEntityCellMap
  column_configs?: Record<string, SheetColumnConfig>
  column_widths?: number[]
  view_settings?: SheetViewSettings
  defined_names?: NoteSheetDefinedNameItem[]
}

type SheetDraftPayload = PersistedSheetDraft<SheetDocument>

type SheetDocumentCacheEntry = {
  workbookId: number | null
  sheetId: number
  queryKey: string
  version: number
  updatedAt: number
  cachedAt: number
  title: string
  document: SheetDocument
  sourceDocument: unknown
  pagination?: NoteSheetPaginationState | null
  accessCapabilities?: NoteSheetAccessCapabilities | null
  parentWorkbookId: number | null
  workbookItems: WorkbookRefItem[]
}

type SheetWorkspaceSyncPayload = {
  id: number
  title: string
  version: number
  updatedAt: number
  parentWorkbookId: number | null
  workbookItems: WorkbookRefItem[]
}

type SheetWorkspaceLoadErrorPayload = {
  sheetId: number
  status: number | null
  message: string
}

type SheetRowDetailItem = {
  columnIndex: number
  marker: string
  label: string
  rawValue: string
  value: string
  empty: boolean
  editable: boolean
  valueStyle?: SheetResolvedCellValueStyle | null
  link?: SheetCellLink | null
}

type SheetRowDetail = {
  rowIndex: number
  rowLabel: string
  items: SheetRowDetailItem[]
  mode?: 'existing' | 'new_registration_student'
  insertIndex?: number
}

type StudentLookupColumnIndexes = {
  mode: StudentLookupMode
  sequence: number
  group: number
  trackingGroup: number
  trackingStatus: number
  course: number
  submittedAt: number
  number: number
  realName: number
  nickname: number
  identityColumns: StudentLookupIdentityColumn[]
}

type StudentLookupMode = 'student' | 'questionnaire'

type SheetWorkspaceView = 'lookup' | 'sheet'

type SheetWorkspaceViewOption = {
  value: SheetWorkspaceView
  label: string
}

type StudentLookupIdentityField = 'studentNumber' | 'studentName' | 'nickname'

type StudentLookupIdentityColumn = {
  field: StudentLookupIdentityField
  index: number
  header: string
}

type StudentLookupOption = {
  key: string
  mode: StudentLookupMode
  rowIndex: number
  sequence: string
  group: string
  trackingGroup: string
  trackingStatus: string
  course: string
  submittedAt: string
  studentNumber: string
  studentName: string
  nickname: string
  label: string
  secondaryLabel: string
}

type StudentLookupPersistedSelection = {
  version: 1
  mode: StudentLookupMode
  sequence: string
  group: string
  studentKey: string
  studentGroup: string
  studentNumber: string
  studentName: string
  nickname: string
  updatedAt: number
}

type StudentLookupDetailSection = {
  title: string
  items: SheetRowDetailItem[]
}

type StudentLookupDetailRecord = {
  key: string
  title: string
  current: boolean
  sections: StudentLookupDetailSection[]
}

type SheetLocalHistoryPageState = SheetPagePatchState & {
  pageCount: number
  totalRowCount: number
  unfilteredTotalRowCount: number
}

type SheetLocalHistorySnapshot = {
  title: string
  document: SheetDocument
  pageState: SheetLocalHistoryPageState
}

type FormulaCellModel = {
  formula: string
  value: unknown
  value2: unknown
  text: string
}

type FormulaDisplayState = {
  cells: Array<Array<FormulaCellModel | null>>
  errorKeys: Set<string>
  dataStartRow: number
}

type FormulaDisplayBuildOptions = {
  rowOffset?: number
  headerRows?: SheetRow[]
  headerRowCount?: number
  perfSource?: string
}

type FormulaEngineInstance = {
  getCellValue: (address: { sheet: number; row: number; col: number }) => unknown
  destroy: () => void
}

type FormulaEngineCellValue = string | number | boolean | null

type SheetFormulaNamedExpression = {
  name: string
  expression: string
  scope?: number
}

type SheetFormulaNameAlias = {
  source: string
  sourceLower: string
  alias: string
}

type SheetFormulaNamedExpressionContext = {
  namedExpressions: SheetFormulaNamedExpression[]
  aliases: SheetFormulaNameAlias[]
}

type SheetFormulaNamedExpressionContextCache = {
  signature: string
  context: SheetFormulaNamedExpressionContext
}

type FormulaEngineClass = {
  buildFromArray: (
    data: FormulaEngineCellValue[][],
    config: { licenseKey: string },
    namedExpressions?: SheetFormulaNamedExpression[],
  ) => FormulaEngineInstance
  getFunctionPlugin?: (functionId: string) => unknown
  registerFunctionPlugin?: (plugin: unknown, translations?: Record<string, Record<string, string>>) => void
}

type SheetAutofillDirection = 'up' | 'down' | 'left' | 'right'

type SheetAutofillRange = {
  getTopStartCorner: () => { row: number; col: number }
  getBottomEndCorner: () => { row: number; col: number }
}

type SheetCopyPasteRange = {
  startRow: number
  startColumn: number
  endRow: number
  endColumn: number
}

type SheetClipboardMode = 'copy' | 'cut'

type SheetInternalClipboard = {
  sheetId: number | null
  mode: SheetClipboardMode
  sourceStartGridRow: number
  sourceStartColumn: number
  rawData: string[][]
  displayData: string[][]
  cellMetaData: Array<Array<SheetCellMeta | null>>
  createdAt: number
}

interface Props {
  sheetId: number | null
  workbookId?: number | null
  independentAttendance?: boolean
  workbookTitle?: string
  inlineDocument?: Record<string, unknown> | null
  inlineTitle?: string
  initialDetail?: NoteSheetDetail | null
  initialWorkspaceView?: SheetWorkspaceView | null
  accessCapabilities?: NoteSheetAccessCapabilities | null
  showBackButton?: boolean
  showUserIdentity?: boolean
  showSheetMenu?: boolean
  backTo?: string
  backLabel?: string
  emptyText?: string
  baseRowFilterProgram?: ExternalSheetRowFilterProgram | null
  baseRowFilterPrograms?: ExternalSheetRowFilterProgram[] | null
  rowFilterProgram?: ExternalSheetRowFilterProgram | null
  defaultHeightMode?: SheetHeightMode | null
  runtimeHeightMode?: SheetHeightMode | null
  runtimeMaxGridHeight?: number | null
}

type RestoreInitialDocumentOptions = {
  preserveContent?: boolean
  clearOnError?: boolean
  initialDetail?: NoteSheetDetail | null
  applyInitialWorkspaceView?: boolean
  reason?: string
}

const props = withDefaults(defineProps<Props>(), {
  workbookId: null,
  independentAttendance: false,
  workbookTitle: '',
  inlineDocument: null,
  inlineTitle: '未命名表格',
  initialDetail: null,
  initialWorkspaceView: null,
  accessCapabilities: null,
  showBackButton: false,
  showUserIdentity: false,
  showSheetMenu: true,
  backTo: '/notes/sheets',
  backLabel: '返回星云表格',
  emptyText: '请选择表格',
  baseRowFilterProgram: null,
  baseRowFilterPrograms: null,
  rowFilterProgram: null,
  defaultHeightMode: null,
  runtimeHeightMode: null,
  runtimeMaxGridHeight: null,
})

const emit = defineEmits<{
  missing: [sheetId: number]
  loadError: [payload: SheetWorkspaceLoadErrorPayload]
  sheetSync: [payload: SheetWorkspaceSyncPayload]
}>()

const router = useRouter()
const userStore = useUserStore()
const { ensureExportAccess } = useSheetExportAccess()
const userIdentityLabel = computed(() => userStore.user?.nickname || userStore.user?.username || '')

function openLoginPage() {
  const redirect = typeof window === 'undefined'
    ? router.currentRoute.value.fullPath
    : `${window.location.pathname}${window.location.search}${window.location.hash}`
  void router.push({
    path: '/login',
    query: { redirect },
  })
}

const remoteAccessCapabilities = ref<NoteSheetAccessCapabilities | null>(null)
const hasInlineDocument = computed(() => props.inlineDocument != null)
const effectiveAccessCapabilities = computed(() => (
  userStore.isAdmin
    ? FULL_ACCESS_CAPABILITIES
    : props.accessCapabilities
    ?? remoteAccessCapabilities.value
    ?? (hasInlineDocument.value ? INLINE_READONLY_ACCESS_CAPABILITIES : null)
    ?? FULL_ACCESS_CAPABILITIES
))
const canUseLocalView = computed(() => effectiveAccessCapabilities.value.can_use_local_view)
const canReadSheet = computed(() => effectiveAccessCapabilities.value.can_read)
const canEditData = computed(() => effectiveAccessCapabilities.value.can_edit_data)
const editableDataColumnSet = computed(() => new Set(
  (effectiveAccessCapabilities.value.editable_data_columns ?? [])
    .map((index) => Number(index))
    .filter((index) => Number.isInteger(index) && index >= 0),
))
const canEditPartialData = computed(() => editableDataColumnSet.value.size > 0)
const canEditConfig = computed(() => effectiveAccessCapabilities.value.can_edit_config)
const canRunSheetActions = computed(() => effectiveAccessCapabilities.value.can_run_sheet_actions)
const canManageAccess = computed(() => effectiveAccessCapabilities.value.can_manage_access)
const canPersistSheet = computed(() => (
  props.sheetId != null && (canEditData.value || canEditPartialData.value || canEditConfig.value)
))

const currentPage = ref(1)
const sheetPageChanging = ref(false)
const pageSize = ref(DEFAULT_PAGE_SIZE)
const pageCount = ref(1)
const totalRowCount = ref(0)
const unfilteredTotalRowCount = ref(0)
const pageRowOffset = ref(0)
const pageLoadedRowCount = ref(0)
const pageRowIndexes = ref<number[] | null>(null)
const pendingDeletedPageRowIndexes = ref<number[]>([])

const draftKeys = computed(() => props.sheetId == null
  ? null
  : sheetDraftKeys(props.sheetId, currentPage.value, pageSize.value, getSaveClientInstanceId()))

let textMeasureContext: CanvasRenderingContext2D | null = null
const textMeasureCache = new Map<string, number>()
const cellDisplayTextCache = new Map<string, string>()
const duplicateHighlightStyleCache = new Map<string, { backgroundColor: string }>()
const cellHashColorStyleCache = new Map<string, HashColorStyle | null>()
const columnFilterGlobalOptionsCache = new Map<string, ColumnFilterGlobalOptionsCacheEntry>()
const sheetDocumentCache = new Map<string, SheetDocumentCacheEntry>()

const hotTableHost = shallowRef<HTMLElement | null>(null)
const hotTableRef = shallowRef<Handsontable | null>(null)
const hotTableFailure = ref(false)
const sheetFrameRef = ref<HTMLElement | null>(null)
const contextMenuFallbackButtonRef = ref<HTMLButtonElement | null>(null)
const columnHeaders = ref<string[]>([...DEFAULT_SHEET_COLUMNS])
const headerGroups = ref<SheetHeaderGroupCell[][]>([])
const mergedCells = ref<SheetMergedCell[]>([])
const columnConfigs = ref<Record<string, SheetColumnConfig>>({})
const workbookDefinedNames = ref<NoteSheetDefinedNameItem[]>([])
const sheetDefinedNames = ref<NoteSheetDefinedNameItem[]>([])
const sheetHeaderPrefixRows = ref<SheetRow[]>([])
const cellMeta = ref<SheetCellMetaMap>({})
const columnEntityIds = ref<string[]>([])
const headerRowEntityIds = ref<string[]>([])
const dataRowEntityIds = ref<string[]>([])
const entityCells = ref<SheetEntityCellMap>({})
const attendanceCourseScriptStatuses = ref<Record<number, AttendanceCourseScriptStatusItem>>({})
const formulaEngineClass = shallowRef<FormulaEngineClass | null>(null)
let formulaNamedExpressionContextCache: SheetFormulaNamedExpressionContextCache | null = null
const sheetViewSettings = ref<Required<SheetViewSettings>>(createDefaultSheetViewSettings(getDefaultSheetHeightMode()))
const columnWidths = ref<number[]>(DEFAULT_SHEET_COLUMNS.map((header) => getAdaptiveColumnWidth(header)))
const editingColumnIndex = ref<number | null>(null)
const editingColumnTitle = ref('')
const rows = ref<SheetRow[]>([createEmptyRow(DEFAULT_SHEET_COLUMNS.length)])
const loadedDocumentDataRowCount = ref(0)
const sheetTitle = ref('未命名表格')
const sheetVersion = ref<number>(0)
const sheetWorkbookItems = ref<WorkbookRefItem[]>([])
const sheetViewportHeight = ref<number | 'auto'>('auto')
const sheetSettingsInitialValue = shallowRef<Required<SheetViewSettings> | null>(null)
const sheetSettingsColumnFilterDraft = ref<Record<string, boolean>>({})
const sheetAccessDialog = shallowRef<SheetWorkspaceDialogs['access']>(null)
const definedNamesDialogVisible = ref(false)
const definedNamesLoading = ref(false)
const definedNamesSaving = ref(false)
const definedNamesLoadFailed = ref(false)
let definedNamesRequestVersion = 0
const definedNameDraftRows = ref<DefinedNameDraftRow[]>([])
const definedNameDraftWorksheetScopes = shallowRef<NoteSheetDefinedNameWorksheetScope[]>([])
const definedNamesError = ref('')
const definedNameWorksheetScopes = ref<NoteSheetDefinedNameWorksheetScope[]>([])
const excelImportRunningMode = ref<NoteSheetExcelImportMode | null>(null)
const excelImportActionCell = shallowRef<{ documentRow: number; column: number } | null>(null)
const excelImportError = ref('')
let excelImportRequest: AbortController | null = null
const userMatchDialogVisible = ref(false)
const userMatchUseBrowserFallback = ref(true)
const userMatchStartPending = ref(false)
const userMatchError = ref('')
const userMatchRunStatus = ref<NoteSheetRegistrationMatchRunResponse | null>(null)
let userMatchContextGeneration = 0
let userMatchStatusRequestVersion = 0
const clockinLinkDetectionRunStatus = ref<NoteSheetClockinLinkDetectionRunResponse | null>(null)
const sheetCellActionRunning = ref<SheetCellActionType | null>(null)
const attendanceWjxAiPrecheckRunning = ref(false)
const attendanceRefundedCheckRunning = ref(false)
const rowDetail = ref<SheetRowDetail | null>(null)
let rowDetailTarget: { rowId: string; documentIndex: number } | null = null
const studentLookupFeedbackDialogVisible = ref(false)
const studentLookupFeedbackCorrectionRequest = ref('')
const studentLookupFeedbackSubmitting = ref(false)
const studentLookupFeedbackError = ref('')
const studentLookupFeedbackLastSubmittedKey = ref('')
const studentLookupFeedbackSubmittedAt = ref('')
const studentLookupFeedbackHistoryItems = ref<AttendanceWjxDataItem[]>([])
const studentLookupFeedbackHistoryTotal = ref(0)
const studentLookupFeedbackHistoryLoading = ref(false)
const studentLookupFeedbackHistoryError = ref('')
let studentLookupFeedbackHistoryRequestId = 0
function isRegistrationMatchRunActive(run?: NoteSheetRegistrationMatchRunResponse | null) {
  return run?.status === 'pending' || run?.status === 'running'
}

function isClockinLinkDetectionRunActive(run?: NoteSheetClockinLinkDetectionRunResponse | null) {
  return run?.status === 'pending' || run?.status === 'running'
}

function isRegistrationAsyncAction(type: SheetCellActionType) {
  return (
    type === SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH
    || type === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH
    || type === SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE
  )
}

function hasSheetCellAction(predicate: (type: SheetCellActionType) => boolean) {
  return Object.values(cellMeta.value).some((meta) => {
    const type = meta?.action?.type
    return !!type && predicate(type)
  })
}

function hasRegistrationAsyncActionCells() {
  return hasSheetCellAction(isRegistrationAsyncAction)
}

function hasClockinLinkDetectionActionCells() {
  return hasSheetCellAction((type) => type === SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT)
}

const activeRegistrationActionRun = computed(() => isRegistrationMatchRunActive(userMatchRunStatus.value))
const activeClockinLinkDetectionRun = computed(() => isClockinLinkDetectionRunActive(clockinLinkDetectionRunStatus.value))
const activeUserMatchRun = computed(() => (
  activeRegistrationActionRun.value
  && userMatchRunStatus.value?.action === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH
))
const userMatchRunSummary = computed(() => {
  const run = userMatchRunStatus.value
  if (!run || run.status === 'idle') {
    return ''
  }
  const actionLabel = SHEET_CELL_ACTION_LABELS[run.action as SheetCellActionType] || '任务'
  if (run.status === 'failed') {
    return run.error_message || run.message || `${actionLabel}失败`
  }
  if (run.status === 'cancelled') {
    return run.message || `${actionLabel}已取消`
  }
  if (run.status === 'completed') {
    const errorSuffix = run.error_count ? `，${run.error_count} 行异常` : ''
    return run.message || `已完成，更新 ${run.updated_count} 行，跳过 ${run.skipped_count} 行${errorSuffix}`
  }
  const total = run.total_count || 0
  const progress = total ? `${run.processed_count}/${total}` : `${run.processed_count}`
  const fallbackSuffix = run.use_browser_fallback ? '，含小鹅通兜底' : ''
  return `${actionLabel}中：${progress}，已更新 ${run.updated_count} 行${fallbackSuffix}`
})
const sheetSettingsColumnFilterSummary = computed(() => {
  const total = columnHeaders.value.length
  const enabledCount = columnHeaders.value.filter((header) => sheetSettingsColumnFilterDraft.value[header] === true).length
  return `${enabledCount}/${total}`
})
const columnSettingsDialogVisible = ref(false)
const columnSettingsColumnIndex = ref<number | null>(null)
const columnSettingsSelectionBounds = ref<{ start: number; end: number } | null>(null)
const columnSettingsDraft = ref<ColumnSettingsDraft>(createDefaultColumnSettingsDraft())
const columnSettingsTouched = ref<ColumnSettingsTouchedState>(createColumnSettingsTouchedState())
const columnSettingsMixed = ref<ColumnSettingsMixedState>(createColumnSettingsMixedState())
const cellLinkDialogTarget = ref<LinkDialogTarget | null>(null)
const cellLinkInitialUrl = ref('')
const cellStyleDialogVisible = ref(false)
const cellStyleDialogCells = ref<SelectedSheetCell[]>([])
const cellStyleDraft = ref<SheetCellStyleDraft>({
  cell_type: '',
  background_color: '',
  text_color: '',
  font_family: '',
  font_size: null,
  text_align: '',
  vertical_align: '',
})
const cellStyleDraftTouched = ref<SheetCellStyleDraftTouched>({
  cell_type: false,
  background_color: false,
  text_color: false,
  font_family: false,
  font_size: false,
  text_align: false,
  vertical_align: false,
})
const copiedCellFormat = ref<{ cell_type: CellFormatType; style: SheetCellStyle | null } | null>(null)
const richTextInlineToolbar = ref<RichTextInlineToolbarState>({
  visible: false,
  x: 0,
  y: 0,
  target: null,
})
const richTextContentEditorRef = ref<HTMLElement | null>(null)
const richTextContentEditor = ref<RichTextContentEditorState>({
  visible: false,
  cell: null,
  text: '',
  spans: [],
  left: 0,
  top: 0,
  width: 0,
  height: 0,
  style: {},
})
const activeRichTextInlineToolbarColorField = ref<SheetRichTextColorField | null>(null)
const richTextInlineToolbarColors = ref<Record<SheetRichTextColorField, string>>(readRichTextInlineToolbarColorsPreference())
const richTextContentEditorSegments = computed(() => (
  buildRichTextSegments(richTextContentEditor.value.text, { spans: richTextContentEditor.value.spans })
))
const formulaBarCell = ref<FormulaBarCell | null>(null)
const formulaBarDraft = ref('')
const formulaBarFocused = ref(false)
const formulaBarInputRef = shallowRef<HTMLInputElement | null>(null)
const formulaBarHost = shallowRef<HTMLDivElement | null>(null)
const SHEET_PERF_LOG_LIMIT = 1000
const SHEET_PERF_LOG_FLUSH_URL = '/api/note-sheets/perf-logs'
const SHEET_PERF_LOG_FLUSH_DELAY_MS = 800
const SHEET_PERF_LOG_FLUSH_BATCH_SIZE = 40
const SHEET_PERF_LOG_FLUSH_MAX_BATCH_SIZE = 160
const FORMULA_DISPLAY_STATE_CACHE_LIMIT = 8
const SHEET_PERF_FRAME_GAP_THRESHOLD_MS = 80
const SHEET_PERF_FRAME_GAP_LOG_INTERVAL_MS = 5000
const SHEET_PERF_FRAME_GAP_THROTTLE_MIN_MS = 950
const SHEET_PERF_FRAME_GAP_THROTTLE_MAX_MS = 1050
const SHEET_PERF_FRAME_GAP_LONG_TASK_GRACE_MS = 120
const SHEET_PERF_RUNTIME_EVENT_LOG_LIMIT = 80
const SHEET_VISIBILITY_FRAME_SIZE_TOLERANCE_PX = 2
const sheetPerfLoggingEnabled = ref(readSheetPerfLoggingEnabledPreference())
const sheetPerfLogEntries: SheetPerfLogEntry[] = []
const touchContextMenuFallbackEnabled = ref(false)
const hasContextMenuFallbackSelection = ref(false)
const selectedColumnMarkerBounds = ref<{ start: number; end: number } | null>(null)
const selectedSheetHeaderCell = ref<SelectedSheetHeaderCell | null>(null)
const sheetWorkspaceViewLinkMenu = ref({
  visible: false,
  x: 0,
  y: 0,
})
const columnNotePopover = ref<{
  visible: boolean
  x: number
  y: number
  title: string
  note: string
  columnIndex: number | null
}>({
  visible: false,
  x: 0,
  y: 0,
  title: '',
  note: '',
  columnIndex: null,
})
const columnFilterPopover = ref<{
  visible: boolean
  x: number
  y: number
  columnIndex: number | null
  header: string
  draftQuery: string
  draftExcludedValues: string[]
  draftDateRange: string[]
  draftNumberOperator: ColumnFilterNumberOperator
  draftNumberValue: string
  draftNumberValueTo: string
  globalOptions: ColumnFilterOptionStat[]
  globalOptionTotalRows: number
  globalOptionsLoaded: boolean
  globalOptionsLoading: boolean
  globalOptionsError: string
}>({
  visible: false,
  x: 0,
  y: 0,
  columnIndex: null,
  header: '',
  draftQuery: '',
  draftExcludedValues: [],
  draftDateRange: [],
  draftNumberOperator: DEFAULT_COLUMN_FILTER_NUMBER_OPERATOR,
  draftNumberValue: '',
  draftNumberValueTo: '',
  globalOptions: [],
  globalOptionTotalRows: 0,
  globalOptionsLoaded: false,
  globalOptionsLoading: false,
  globalOptionsError: '',
})
const columnFilters = ref<Record<string, ColumnFilterState>>({})
const expandedColumnFilterOptionGroups = ref<Set<string>>(new Set())
const workspaceLoading = ref(false)
const sheetContentReady = ref(false)
const sheetLoadSettled = ref(props.sheetId == null)
const sheetLoadErrorText = ref('')
type SheetRenderPhase = 'core' | 'enhancing' | 'ready'
type SheetFrameSize = { width: number; height: number }
const sheetRenderPhase = ref<SheetRenderPhase>('ready')
let restoreInitialDocumentSeq = 0
let columnFilterOptionRequestSeq = 0
let readOnlyActionWarningSuppressTimer: number | null = null
let readOnlyActionWarningsSuppressedForRender = false
let formulaReferencePointerDown = false
let formulaReferencePointerDownResetTimer: number | null = null
let formulaReferenceRangeState: FormulaReferenceRangeState | null = null
let formulaReferenceRangeFinishTimer: number | null = null
let cellLinkOpenPointerGuardActive = false
let cellLinkOpenPointerGuardTimer: number | null = null
let cellLinkOpenPendingLink: SheetCellLink | null = null
let cellLinkOpenPendingCompleted = false
let inlineEditorFormulaBarSyncTimer: number | null = null
let formulaBarDraftSyncFrame: number | null = null
let formulaReferenceReplacementSpan: FormulaReferenceReplacementSpan | null = null
let rowMarkerSelectionTimer: number | null = null
let rowMarkerSelectionAnchor: number | null = null
let sheetPerfLogSeq = 0
let sheetPerfLastInputMarker: SheetPerfInputMarker | null = null
let sheetPerfLogFlushTimer: number | null = null
let sheetPerfLogFlushInFlight = false
let sheetPerfLogFlushFailureCount = 0
const sheetPerfLogPendingEntries: SheetPerfLogEntry[] = []
const sheetPerfLogSessionId = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
let sheetPerfRenderSeq = 0
let sheetPerfCurrentRender: SheetPerfRenderState | null = null
let sheetPerfLastSelectionEntry: SheetPerfLogEntry | null = null
let sheetPerfLongTaskObserver: PerformanceObserver | null = null
let sheetPerfFrameMonitorId: number | null = null
let sheetPerfLastFrameTime: number | null = null
let sheetPerfLastFrameGapLogTime = 0
let sheetPerfLastLongTaskEndTime: number | null = null
let sheetPerfRuntimeEventLogCount = 0

function isSheetPerfFrameMonitorActive() {
  return (
    typeof document === 'undefined'
    || (
      document.visibilityState === 'visible'
      && (typeof document.hasFocus !== 'function' || document.hasFocus())
    )
  )
}
let restoringStudentLookupSelection = false
let deferredCellSelectionState: DeferredCellSelectionState | null = null
const formulaReferencePreviewRange = ref<FormulaReferenceRangeBounds | null>(null)
let sheetInternalClipboard: SheetInternalClipboard | null = null
let pendingClipboardLinkMetaPatchResults: SheetCellMetaPatchResult[] = []
let sheetRenderEnhancementFrame: number | null = null
let sheetHiddenFrameSize: SheetFrameSize | null = null
let sheetOverlayAlignmentFrame: number | null = null
let sheetOverlayAlignmentPending = false
let sheetOverlayScrollSyncFrame: number | null = null

function readSheetPerfLoggingEnabledPreference() {
  if (typeof window === 'undefined') {
    return false
  }

  try {
    const params = new URLSearchParams(window.location.search)
    const queryValue = params.get('sheetPerf') ?? params.get('perf')
    if (queryValue === '1' || queryValue === 'true') {
      return true
    }
    if (queryValue === '0' || queryValue === 'false') {
      return false
    }
    return false
  } catch {
    return false
  }
}

function getDefaultRichTextInlineToolbarColors(): Record<SheetRichTextColorField, string> {
  return {
    text_color: DEFAULT_RICH_TEXT_INLINE_TEXT_COLOR,
    background_color: DEFAULT_CELL_BACKGROUND_COLOR,
  }
}

function readRichTextInlineToolbarColorsPreference(): Record<SheetRichTextColorField, string> {
  const defaults = getDefaultRichTextInlineToolbarColors()
  if (typeof window === 'undefined') {
    return defaults
  }

  try {
    const raw = window.localStorage.getItem(RICH_TEXT_INLINE_TOOLBAR_COLORS_STORAGE_KEY)
    if (!raw) {
      return defaults
    }
    const payload = JSON.parse(raw) as Partial<Record<SheetRichTextColorField, unknown>>
    const textColor = normalizeCssColor(payload.text_color)
    const backgroundColor = normalizeCssColor(payload.background_color)
    return {
      text_color: textColor || defaults.text_color,
      background_color: backgroundColor || defaults.background_color,
    }
  } catch {
    return defaults
  }
}

function saveRichTextInlineToolbarColorsPreference(colors: Record<SheetRichTextColorField, string>) {
  if (typeof window === 'undefined') {
    return
  }

  try {
    window.localStorage.setItem(RICH_TEXT_INLINE_TOOLBAR_COLORS_STORAGE_KEY, JSON.stringify(colors))
  } catch {
    // Local storage is only a convenience for the last-used toolbar colors.
  }
}

function roundSheetPerfMs(value: number) {
  return Math.round(value * 100) / 100
}

function getSheetPerfNow() {
  return typeof performance !== 'undefined' ? performance.now() : Date.now()
}

function markSheetPerfInput(marker: Omit<SheetPerfInputMarker, 'at'>) {
  if (!sheetPerfLoggingEnabled.value) {
    return
  }
  sheetPerfLastInputMarker = {
    ...marker,
    at: getSheetPerfNow(),
  }
}

function consumeSheetPerfInputMarker() {
  if (!sheetPerfLastInputMarker) {
    return null
  }
  const marker = sheetPerfLastInputMarker
  sheetPerfLastInputMarker = null
  const elapsed = getSheetPerfNow() - marker.at
  if (elapsed < 0 || elapsed > 2000) {
    return null
  }
  return {
    marker,
    waitMs: roundSheetPerfMs(elapsed),
  }
}

function isSheetNavigationKey(event: KeyboardEvent) {
  if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing) {
    return false
  }
  return event.key === 'ArrowUp'
    || event.key === 'ArrowDown'
    || event.key === 'ArrowLeft'
    || event.key === 'ArrowRight'
    || event.key === 'Tab'
    || event.key === 'Home'
    || event.key === 'End'
    || event.key === 'PageUp'
    || event.key === 'PageDown'
}

function setSheetPerfLoggingEnabled(enabled: boolean) {
  sheetPerfLoggingEnabled.value = enabled
  if (!enabled) {
    clearSheetPerfLogFlushTimer()
    sheetPerfLogPendingEntries.splice(0, sheetPerfLogPendingEntries.length)
    stopSheetPerfRuntimeObservers()
  } else {
    startSheetPerfRuntimeObservers()
  }
  console.info(`[sheet-perf] ${enabled ? 'enabled' : 'disabled'}`)
}

function getSheetPerfBaseContext() {
  return {
    sheetId: props.sheetId ?? null,
    sheetTitle: sheetTitle.value,
  }
}

function getSheetPerfBackendPayload(entries: SheetPerfLogEntry[]) {
  return {
    session_id: sheetPerfLogSessionId,
    url: typeof window !== 'undefined' ? window.location.href : '',
    user_agent: typeof navigator !== 'undefined' ? navigator.userAgent : '',
    workbook_id: props.workbookId ?? null,
    sheet_id: props.sheetId ?? null,
    entries: entries.map((entry) => ({
      ...entry,
      phases: entry.phases ? entry.phases.map((phase) => ({ ...phase })) : undefined,
      detail: entry.detail ? { ...entry.detail } : undefined,
    })),
  }
}

function getSheetPerfRuntimeAssetDetail() {
  const scriptUrls = typeof document !== 'undefined'
    ? Array.from(document.scripts)
      .map((script) => script.src)
      .filter((src) => /\/assets\/(?:main|NoteSheetWorkspace)-/.test(src))
    : []
  return {
    workspaceModuleUrl: import.meta.url,
    scriptUrls,
  }
}

function clearSheetPerfLogFlushTimer() {
  if (sheetPerfLogFlushTimer == null) {
    return
  }
  window.clearTimeout(sheetPerfLogFlushTimer)
  sheetPerfLogFlushTimer = null
}

function scheduleSheetPerfLogFlush(delay = SHEET_PERF_LOG_FLUSH_DELAY_MS) {
  if (!sheetPerfLoggingEnabled.value || typeof window === 'undefined' || sheetPerfLogFlushTimer != null) {
    return
  }
  sheetPerfLogFlushTimer = window.setTimeout(() => {
    sheetPerfLogFlushTimer = null
    void flushSheetPerfLogEntries()
  }, delay)
}

function sendSheetPerfLogPayload(body: string, preferBeacon: boolean) {
  if (
    preferBeacon
    && typeof navigator !== 'undefined'
    && navigator.sendBeacon
  ) {
    const blob = new Blob([body], { type: 'application/json' })
    if (navigator.sendBeacon(SHEET_PERF_LOG_FLUSH_URL, blob)) {
      return Promise.resolve(true)
    }
  }

  return fetch(SHEET_PERF_LOG_FLUSH_URL, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body,
    keepalive: body.length <= 60_000,
  }).then((response) => response.ok)
}

async function flushSheetPerfLogEntries(options: { beacon?: boolean } = {}) {
  if (sheetPerfLogFlushInFlight && !options.beacon) {
    scheduleSheetPerfLogFlush(400)
    return
  }

  clearSheetPerfLogFlushTimer()
  const batch = sheetPerfLogPendingEntries.splice(0, SHEET_PERF_LOG_FLUSH_MAX_BATCH_SIZE)
  if (!batch.length) {
    return
  }

  const body = JSON.stringify(getSheetPerfBackendPayload(batch))
  sheetPerfLogFlushInFlight = true
  try {
    const ok = await sendSheetPerfLogPayload(body, options.beacon === true)
    if (!ok) {
      throw new Error('sheet perf log upload failed')
    }
    sheetPerfLogFlushFailureCount = 0
  } catch (error) {
    sheetPerfLogFlushFailureCount += 1
    if (sheetPerfLogFlushFailureCount <= 3) {
      sheetPerfLogPendingEntries.unshift(...batch)
    }
    console.warn('[sheet-perf] failed to flush backend log batch', error)
  } finally {
    sheetPerfLogFlushInFlight = false
    if (sheetPerfLogPendingEntries.length) {
      scheduleSheetPerfLogFlush(sheetPerfLogFlushFailureCount ? 2000 : 400)
    }
  }
}

function queueSheetPerfBackendLogEntry(entry: SheetPerfLogEntry) {
  if (!sheetPerfLoggingEnabled.value) {
    return
  }
  sheetPerfLogPendingEntries.push(entry)
  if (sheetPerfLogPendingEntries.length >= SHEET_PERF_LOG_FLUSH_BATCH_SIZE) {
    void flushSheetPerfLogEntries()
    return
  }
  scheduleSheetPerfLogFlush()
}

function logSheetPerfConsoleEntry(entry: SheetPerfLogEntry) {
  if (!sheetPerfLoggingEnabled.value) {
    return
  }
  try {
    console.info(`[sheet-perf:event] ${JSON.stringify(entry)}`)
  } catch {
    console.info('[sheet-perf:event] <unserializable>')
  }
}

function getSheetPerfHotViewport() {
  const hot = getHotInstance()
  if (!hot) {
    return null
  }
  return {
    rows: hot.countRows(),
    columns: hot.countCols(),
    visibleRows: hot.countVisibleRows(),
    visibleColumns: hot.countVisibleCols(),
    renderedRows: hot.countRenderedRows(),
    renderedColumns: hot.countRenderedCols(),
    firstRenderedRow: hot.getFirstRenderedVisibleRow(),
    lastRenderedRow: hot.getLastRenderedVisibleRow(),
    firstRenderedColumn: hot.getFirstRenderedVisibleColumn(),
    lastRenderedColumn: hot.getLastRenderedVisibleColumn(),
    firstVisibleRow: hot.getFirstPartiallyVisibleRow(),
    lastVisibleRow: hot.getLastPartiallyVisibleRow(),
    firstVisibleColumn: hot.getFirstPartiallyVisibleColumn(),
    lastVisibleColumn: hot.getLastPartiallyVisibleColumn(),
  }
}

function getSheetPerfCellAddress(cell: FormulaBarCell | null) {
  return cell ? getCellReferenceLabelForSheetRow(cell.documentGridRow, cell.column) : undefined
}

function getSheetPerfSelectedCellContext() {
  const cell = formulaBarCell.value
  return {
    selectedAddress: getSheetPerfCellAddress(cell),
    selectedDataRow: cell?.dataRow,
    selectedColumn: cell?.column,
    selectedDocumentGridRow: cell?.documentGridRow,
  }
}

function getSheetPerfDataShape(data: unknown) {
  if (!Array.isArray(data)) {
    return null
  }
  const sampledRows = data.slice(0, 20)
  const columnCount = sampledRows.reduce((maxCount, row) => (
    Math.max(maxCount, Array.isArray(row) ? row.length : 0)
  ), 0)
  return {
    rows: data.length,
    columns: columnCount,
  }
}

function getSheetPerfCellValueLength(cell: FormulaBarCell | null) {
  return cell ? normalizeCellValue(getFormulaBarCellEditText(cell)).length : undefined
}

function recordSheetPerfEvent(type: string, context: SheetPerfLogContext = {}) {
  if (!sheetPerfLoggingEnabled.value) {
    return null
  }
  const now = getSheetPerfNow()
  const duration = typeof context.duration === 'number' ? context.duration : undefined
  return pushSheetPerfLogEntry({
    type,
    perfStart: context.perfStart ?? now,
    perfEnd: context.perfEnd ?? now,
    totalMs: duration,
    ...context,
  })
}

function getSheetPerfRenderCallbackStart() {
  return sheetPerfLoggingEnabled.value && sheetPerfCurrentRender ? getSheetPerfNow() : 0
}

function recordSheetPerfRenderCallback(
  kind: 'cellMeta' | 'rowHeight' | 'renderer',
  start: number,
) {
  const renderState = sheetPerfCurrentRender
  if (!renderState || !start) {
    return
  }

  const duration = Math.max(0, getSheetPerfNow() - start)
  if (kind === 'cellMeta') {
    renderState.cellMetaCount += 1
    renderState.cellMetaMs += duration
    return
  }
  if (kind === 'rowHeight') {
    renderState.rowHeightCount += 1
    renderState.rowHeightMs += duration
    return
  }

  renderState.cellCount += 1
  renderState.rendererCount += 1
  renderState.rendererMs += duration
}

function getSheetPerfStackTrace() {
  return new Error().stack
    ?.split('\n')
    .slice(2, 10)
    .map((line) => line.trim())
    .filter(Boolean)
}

function patchSheetPerfHotInstance() {
  if (!sheetPerfLoggingEnabled.value) {
    return
  }
  const hot = getHotInstance() as SheetPerfPatchedHandsontable | null
  if (!hot || hot.__codeyunSheetPerfPatched) {
    return
  }

  const originalRender = hot.render.bind(hot)
  const originalUpdateSettings = hot.updateSettings.bind(hot)
  const originalLoadData = hot.loadData.bind(hot)
  hot.__codeyunSheetPerfOriginalRender = originalRender
  hot.__codeyunSheetPerfOriginalUpdateSettings = originalUpdateSettings
  hot.__codeyunSheetPerfOriginalLoadData = originalLoadData
  hot.__codeyunSheetPerfPatched = true

  hot.render = (...args: unknown[]) => {
    const start = getSheetPerfNow()
    const reason = hot.__codeyunSheetPerfPendingRenderReason ?? ''
    try {
      return originalRender(...args)
    } finally {
      delete hot.__codeyunSheetPerfPendingRenderReason
      recordSheetPerfEvent('handsontable.renderCall', {
        duration: roundSheetPerfMs(getSheetPerfNow() - start),
        detail: {
          reason: reason || 'unattributed',
          ...getSheetPerfSelectedCellContext(),
          stack: getSheetPerfStackTrace(),
        },
      })
    }
  }

  hot.updateSettings = (...args: unknown[]) => {
    const start = getSheetPerfNow()
    const settings = args[0]
    const result = originalUpdateSettings(...args)
    recordSheetPerfEvent('handsontable.updateSettingsCall', {
      duration: roundSheetPerfMs(getSheetPerfNow() - start),
      detail: {
        keys: settings && typeof settings === 'object' ? Object.keys(settings) : [],
        dataShape: settings && typeof settings === 'object'
          ? getSheetPerfDataShape((settings as Record<string, unknown>).data)
          : null,
        init: args[1] ?? null,
        ...getSheetPerfSelectedCellContext(),
        stack: getSheetPerfStackTrace(),
      },
    })
    return result
  }

  hot.loadData = (...args: unknown[]) => {
    const start = getSheetPerfNow()
    const result = originalLoadData(...args)
    recordSheetPerfEvent('handsontable.loadDataCall', {
      duration: roundSheetPerfMs(getSheetPerfNow() - start),
      detail: {
        dataShape: getSheetPerfDataShape(args[0]),
        source: args[1] ?? null,
        ...getSheetPerfSelectedCellContext(),
        stack: getSheetPerfStackTrace(),
      },
    })
    return result
  }
}

function unpatchSheetPerfHotInstance() {
  const hot = getHotInstance() as SheetPerfPatchedHandsontable | null
  if (!hot?.__codeyunSheetPerfPatched) {
    return
  }
  if (hot.__codeyunSheetPerfOriginalRender) {
    hot.render = hot.__codeyunSheetPerfOriginalRender
  }
  if (hot.__codeyunSheetPerfOriginalUpdateSettings) {
    hot.updateSettings = hot.__codeyunSheetPerfOriginalUpdateSettings
  }
  if (hot.__codeyunSheetPerfOriginalLoadData) {
    hot.loadData = hot.__codeyunSheetPerfOriginalLoadData
  }
  delete hot.__codeyunSheetPerfOriginalRender
  delete hot.__codeyunSheetPerfOriginalUpdateSettings
  delete hot.__codeyunSheetPerfOriginalLoadData
  delete hot.__codeyunSheetPerfPendingRenderReason
  delete hot.__codeyunSheetPerfPatched
}

function renderHotWithReason(hot: Handsontable | null | undefined, reason: string) {
  if (!hot || hot.isDestroyed) {
    return false
  }
  const patchedHot = hot as SheetPerfPatchedHandsontable
  if (sheetPerfLoggingEnabled.value && patchedHot.__codeyunSheetPerfPatched) {
    patchedHot.__codeyunSheetPerfPendingRenderReason = reason
  }
  hot.render()
  return true
}

function renderCurrentHotWithReason(reason: string) {
  return renderHotWithReason(getHotInstance(), reason)
}

function shouldRecordSheetPerfRuntimeEvent(timestamp: number) {
  if (sheetPerfRuntimeEventLogCount >= SHEET_PERF_RUNTIME_EVENT_LOG_LIMIT) {
    return false
  }
  if (timestamp - sheetPerfLastFrameGapLogTime < SHEET_PERF_FRAME_GAP_LOG_INTERVAL_MS) {
    return false
  }
  sheetPerfLastFrameGapLogTime = timestamp
  sheetPerfRuntimeEventLogCount += 1
  return true
}

function isSheetPerfLikelyThrottledFrameGap(startTime: number, endTime: number) {
  const duration = endTime - startTime
  if (
    duration < SHEET_PERF_FRAME_GAP_THROTTLE_MIN_MS
    || duration > SHEET_PERF_FRAME_GAP_THROTTLE_MAX_MS
  ) {
    return false
  }
  if (sheetPerfLastLongTaskEndTime == null) {
    return true
  }
  return (
    sheetPerfLastLongTaskEndTime < startTime - SHEET_PERF_FRAME_GAP_LONG_TASK_GRACE_MS
    || sheetPerfLastLongTaskEndTime > endTime + SHEET_PERF_FRAME_GAP_LONG_TASK_GRACE_MS
  )
}

function hasSheetPerfLongTaskNearFrameGap(startTime: number, endTime: number) {
  if (sheetPerfLastLongTaskEndTime == null) {
    return false
  }
  return (
    sheetPerfLastLongTaskEndTime >= startTime - SHEET_PERF_FRAME_GAP_LONG_TASK_GRACE_MS
    && sheetPerfLastLongTaskEndTime <= endTime + SHEET_PERF_FRAME_GAP_LONG_TASK_GRACE_MS
  )
}

function startSheetPerfFrameMonitor() {
  if (typeof window === 'undefined' || sheetPerfFrameMonitorId != null) {
    return
  }

  const tick = (timestamp: number) => {
    if (!sheetPerfLoggingEnabled.value) {
      sheetPerfFrameMonitorId = null
      sheetPerfLastFrameTime = null
      return
    }

    if (!isSheetPerfFrameMonitorActive()) {
      sheetPerfLastFrameTime = null
      sheetPerfFrameMonitorId = window.requestAnimationFrame(tick)
      return
    }

    if (sheetPerfLastFrameTime != null) {
      const duration = roundSheetPerfMs(timestamp - sheetPerfLastFrameTime)
      if (
        duration >= SHEET_PERF_FRAME_GAP_THRESHOLD_MS
        && (!sheetPerfLongTaskObserver || hasSheetPerfLongTaskNearFrameGap(sheetPerfLastFrameTime, timestamp))
        && !isSheetPerfLikelyThrottledFrameGap(sheetPerfLastFrameTime, timestamp)
        && shouldRecordSheetPerfRuntimeEvent(timestamp)
      ) {
        recordSheetPerfEvent('browser.frameGap', {
          duration,
          perfStart: roundSheetPerfMs(sheetPerfLastFrameTime),
          perfEnd: roundSheetPerfMs(timestamp),
          detail: {
            thresholdMs: SHEET_PERF_FRAME_GAP_THRESHOLD_MS,
            visibilityState: typeof document !== 'undefined' ? document.visibilityState : null,
            focused: typeof document !== 'undefined' && typeof document.hasFocus === 'function'
              ? document.hasFocus()
              : null,
            ...getSheetPerfSelectedCellContext(),
          },
        })
      }
    }

    sheetPerfLastFrameTime = timestamp
    sheetPerfFrameMonitorId = window.requestAnimationFrame(tick)
  }

  sheetPerfLastFrameTime = null
  sheetPerfFrameMonitorId = window.requestAnimationFrame(tick)
}

function stopSheetPerfFrameMonitor() {
  if (typeof window !== 'undefined' && sheetPerfFrameMonitorId != null) {
    window.cancelAnimationFrame(sheetPerfFrameMonitorId)
  }
  sheetPerfFrameMonitorId = null
  sheetPerfLastFrameTime = null
  sheetPerfLastFrameGapLogTime = 0
  sheetPerfLastLongTaskEndTime = null
}

function startSheetPerfLongTaskObserver() {
  if (
    typeof PerformanceObserver === 'undefined'
    || sheetPerfLongTaskObserver
    || !PerformanceObserver.supportedEntryTypes?.includes('longtask')
  ) {
    return
  }

  sheetPerfLongTaskObserver = new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) {
      sheetPerfLastLongTaskEndTime = entry.startTime + entry.duration
      if (!shouldRecordSheetPerfRuntimeEvent(entry.startTime)) {
        continue
      }
      recordSheetPerfEvent('browser.longTask', {
        duration: roundSheetPerfMs(entry.duration),
        perfStart: roundSheetPerfMs(entry.startTime),
        perfEnd: roundSheetPerfMs(entry.startTime + entry.duration),
        detail: {
          name: entry.name,
          entryType: entry.entryType,
          ...getSheetPerfSelectedCellContext(),
        },
      })
    }
  })

  try {
    sheetPerfLongTaskObserver.observe({ type: 'longtask', buffered: true })
  } catch {
    sheetPerfLongTaskObserver.disconnect()
    sheetPerfLongTaskObserver = null
  }
}

function stopSheetPerfLongTaskObserver() {
  sheetPerfLongTaskObserver?.disconnect()
  sheetPerfLongTaskObserver = null
}

function startSheetPerfRuntimeObservers() {
  if (!sheetPerfLoggingEnabled.value) {
    return
  }
  sheetPerfRuntimeEventLogCount = 0
  sheetPerfLastFrameGapLogTime = 0
  sheetPerfLastLongTaskEndTime = null
  void nextTick(() => {
    patchSheetPerfHotInstance()
  })
  startSheetPerfLongTaskObserver()
  startSheetPerfFrameMonitor()
}

function stopSheetPerfRuntimeObservers() {
  unpatchSheetPerfHotInstance()
  stopSheetPerfLongTaskObserver()
  stopSheetPerfFrameMonitor()
  sheetPerfCurrentRender = null
  sheetPerfRuntimeEventLogCount = 0
}

function pushSheetPerfLogEntry(
  entry: Omit<SheetPerfLogEntry, 'id' | 'at' | 'sheetId' | 'sheetTitle'>,
) {
  if (!sheetPerfLoggingEnabled.value) {
    return null
  }

  const nextEntry: SheetPerfLogEntry = {
    id: ++sheetPerfLogSeq,
    at: Date.now(),
    ...getSheetPerfBaseContext(),
    ...entry,
  }
  sheetPerfLogEntries.push(nextEntry)
  if (sheetPerfLogEntries.length > SHEET_PERF_LOG_LIMIT) {
    sheetPerfLogEntries.splice(0, sheetPerfLogEntries.length - SHEET_PERF_LOG_LIMIT)
  }
  if (nextEntry.type === 'selection.after') {
    sheetPerfLastSelectionEntry = nextEntry
  }
  queueSheetPerfBackendLogEntry(nextEntry)
  logSheetPerfConsoleEntry(nextEntry)
  return nextEntry
}

function startSheetPerfTrace(
  type: string,
  context: SheetPerfLogContext = {},
) {
  if (!sheetPerfLoggingEnabled.value) {
    return null
  }

  const start = getSheetPerfNow()
  let previous = start
  const phases: SheetPerfLogPhase[] = []

  return {
    mark(name: string) {
      const now = getSheetPerfNow()
      phases.push({
        name,
        ms: roundSheetPerfMs(now - previous),
      })
      previous = now
    },
    finish(detail: SheetPerfLogContext = {}) {
      const end = getSheetPerfNow()
      const logEntry = pushSheetPerfLogEntry({
        type,
        ...context,
        ...detail,
        perfStart: roundSheetPerfMs(start),
        perfEnd: roundSheetPerfMs(end),
        phases: [...phases],
        totalMs: roundSheetPerfMs(end - start),
      })
      if (logEntry && typeof window !== 'undefined') {
        window.requestAnimationFrame(() => {
          logEntry.nextFrameMs = roundSheetPerfMs(getSheetPerfNow() - start)
        })
      }
    },
  }
}

function getSheetPerfMetricSummary(metric: string, values: number[]): SheetPerfMetricSummary {
  const sorted = [...values].sort((left, right) => left - right)
  const sum = sorted.reduce((total, value) => total + value, 0)
  const percentile = (ratio: number) => sorted[Math.min(sorted.length - 1, Math.floor((sorted.length - 1) * ratio))] ?? 0
  return {
    metric,
    count: sorted.length,
    avg: roundSheetPerfMs(sum / Math.max(1, sorted.length)),
    p50: roundSheetPerfMs(percentile(0.5)),
    p90: roundSheetPerfMs(percentile(0.9)),
    max: roundSheetPerfMs(sorted[sorted.length - 1] ?? 0),
  }
}

function buildSheetPerfSummary(): SheetPerfSummary {
  const samples = new Map<string, number[]>()
  const addSample = (metric: string, value: unknown) => {
    if (typeof value !== 'number' || !Number.isFinite(value)) {
      return
    }
    const values = samples.get(metric) ?? []
    values.push(value)
    samples.set(metric, values)
  }

  for (const entry of sheetPerfLogEntries) {
    addSample(`${entry.type}.total`, entry.totalMs)
    addSample(`${entry.type}.nextFrame`, entry.nextFrameMs)
    addSample(`${entry.type}.wait`, entry.waitMs)
    for (const phase of entry.phases ?? []) {
      addSample(`${entry.type}.${phase.name}`, phase.ms)
    }
  }

  return {
    enabled: sheetPerfLoggingEnabled.value,
    count: sheetPerfLogEntries.length,
    ...getSheetPerfBaseContext(),
    metrics: [...samples.entries()]
      .map(([metric, values]) => getSheetPerfMetricSummary(metric, values))
      .sort((left, right) => right.max - left.max),
  }
}

function installSheetPerfLogger() {
  if (typeof window === 'undefined') {
    return
  }

  const logger: SheetPerfLogger = {
    get enabled() {
      return sheetPerfLoggingEnabled.value
    },
    set enabled(enabled: boolean) {
      setSheetPerfLoggingEnabled(enabled)
    },
    entries: sheetPerfLogEntries,
    enable() {
      setSheetPerfLoggingEnabled(true)
    },
    disable() {
      setSheetPerfLoggingEnabled(false)
    },
    clear() {
      sheetPerfLogEntries.splice(0, sheetPerfLogEntries.length)
      sheetPerfLogPendingEntries.splice(0, sheetPerfLogPendingEntries.length)
      clearSheetPerfLogFlushTimer()
      console.info('[sheet-perf] cleared')
    },
    flush() {
      return flushSheetPerfLogEntries()
    },
    dump() {
      const entries = sheetPerfLogEntries.map((entry) => ({ ...entry }))
      console.log(entries)
      return entries
    },
    table() {
      console.table(sheetPerfLogEntries)
    },
    summary() {
      const summary = buildSheetPerfSummary()
      console.table(summary.metrics)
      return summary
    },
    async copy() {
      const payload = {
        summary: buildSheetPerfSummary(),
        entries: sheetPerfLogEntries,
      }
      const text = JSON.stringify(payload, null, 2)
      if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text)
        console.info('[sheet-perf] copied JSON to clipboard')
      } else {
        console.warn('[sheet-perf] clipboard API unavailable; returning JSON text')
      }
      return text
    },
  }

  ;(window as SheetPerfWindow).__codeyunSheetPerf = logger
  if (sheetPerfLoggingEnabled.value) {
    startSheetPerfRuntimeObservers()
    recordSheetPerfEvent('sheet.perfSession', {
      detail: getSheetPerfRuntimeAssetDetail(),
    })
    clearSheetPerfLogFlushTimer()
    scheduleSheetPerfLogFlush(100)
    console.info('[sheet-perf] enabled; use __codeyunSheetPerf.summary() / copy() after reproducing')
  }
}

function uninstallSheetPerfLogger() {
  if (typeof window === 'undefined') {
    return
  }
  const perfWindow = window as SheetPerfWindow
  if (perfWindow.__codeyunSheetPerf?.entries === sheetPerfLogEntries) {
    delete perfWindow.__codeyunSheetPerf
  }
  stopSheetPerfRuntimeObservers()
}

const columnSettingsSelectedCount = computed(() => {
  const bounds = columnSettingsSelectionBounds.value
  return bounds ? bounds.end - bounds.start + 1 : 0
})
const isColumnSettingsMultiSelection = computed(() => columnSettingsSelectedCount.value > 1)
const pageWorkingRowCount = computed(() => trimTrailingBlankRows(
  rows.value.map((row) => normalizeRow(row, columnHeaders.value)),
).length)
const paginationEnabled = computed(() => sheetViewSettings.value.pagination.enabled)
const sheetColumnFreezeFits = ref(false)
const sheetRowFreezeFits = ref(false)
let sheetFreezeMeasurementFrame: number | null = null
const configuredFrozenColumns = computed(() => normalizeFrozenColumnCount(
  sheetViewSettings.value.frozen_column_count,
  columnHeaders.value.length,
))
const fixedColumnsStart = computed(() => sheetColumnFreezeFits.value ? configuredFrozenColumns.value : 0)
const effectivePaginationEnabled = computed(() => (
  paginationEnabled.value && (pageCount.value > 1 || totalRowCount.value > pageSize.value)
))
const shouldRenderSheetContent = computed(() => (
  (props.sheetId != null || hasInlineDocument.value) && sheetContentReady.value
))
const sheetEmptyStateText = computed(() => (
  sheetLoadErrorText.value
    || (
      props.sheetId != null && !sheetContentReady.value && !sheetLoadSettled.value
        ? '正在连接工作表...'
        : props.emptyText
    )
))
const sheetWorkspaceView = ref<SheetWorkspaceView>('sheet')
const sheetHotViewportMountPending = ref(false)
const studentLookupGroup = ref('')
const studentLookupStudentKey = ref('')
const sheetWorkspaceViewStorageKey = computed(() => (
  `notes.sheet.${props.sheetId ?? 'inline'}.workbook.${props.workbookId ?? 'none'}.workspaceView.v1`
))
const studentLookupStorageKey = computed(() => (
  `notes.sheet.${props.sheetId ?? 'inline'}.workbook.${props.workbookId ?? 'none'}.studentLookup.v1`
))
function isStudentLookupColumnHidden(columnIndex: number) {
  const header = columnHeaders.value[columnIndex] ?? ''
  return !!header && columnConfigs.value[header]?.hidden === true
}

const studentLookupColumnIndexes = computed<StudentLookupColumnIndexes | null>(() => {
  const sequence = findHeaderIndex(columnHeaders.value, STUDENT_LOOKUP_SEQUENCE_HEADER)
  const group = findHeaderIndex(columnHeaders.value, STUDENT_LOOKUP_GROUP_HEADER)
  const trackingGroup = findHeaderIndex(columnHeaders.value, REGISTRATION_TRACKING_GROUP_HEADER)
  const trackingStatus = findHeaderIndex(columnHeaders.value, REGISTRATION_TRACKING_STATUS_HEADER)
  const course = findHeaderIndex(columnHeaders.value, STUDENT_LOOKUP_COURSE_HEADER)
  const submittedAt = findHeaderIndex(columnHeaders.value, STUDENT_LOOKUP_SUBMITTED_AT_HEADER)
  const number = findHeaderIndex(columnHeaders.value, STUDENT_LOOKUP_NUMBER_HEADER)
  const realName = findHeaderIndex(columnHeaders.value, STUDENT_LOOKUP_REAL_NAME_HEADER)
  const nickname = findHeaderIndex(columnHeaders.value, STUDENT_LOOKUP_NICKNAME_HEADER)
  const hasQuestionnaireSignal = STUDENT_LOOKUP_QUESTIONNAIRE_SIGNAL_HEADERS
    .some((header) => findHeaderIndex(columnHeaders.value, header) >= 0)
  const identityColumns = [
    { field: 'studentNumber', index: number, header: STUDENT_LOOKUP_NUMBER_HEADER },
    { field: 'studentName', index: realName, header: STUDENT_LOOKUP_REAL_NAME_HEADER },
    { field: 'nickname', index: nickname, header: STUDENT_LOOKUP_NICKNAME_HEADER },
  ].filter((column): column is StudentLookupIdentityColumn => column.index >= 0)
  const mode: StudentLookupMode = sequence >= 0 && hasQuestionnaireSignal ? 'questionnaire' : 'student'
  if (mode === 'student' && identityColumns.length === 0) {
    return null
  }
  return {
    mode,
    sequence,
    group,
    trackingGroup,
    trackingStatus,
    course,
    submittedAt,
    number,
    realName,
    nickname,
    identityColumns,
  }
})
const studentLookupOptions = computed<StudentLookupOption[]>(() => {
  const columns = studentLookupColumnIndexes.value
  if (!columns) {
    return []
  }

  return rows.value
    .map((row, rowIndex): StudentLookupOption | null => {
      const normalizedRow = normalizeRow(row, columnHeaders.value)
      const sequence = columns.sequence >= 0 ? normalizeCellValue(normalizedRow[columns.sequence]).trim() : ''
      const group = columns.group >= 0 && !isStudentLookupColumnHidden(columns.group)
        ? normalizeCellValue(normalizedRow[columns.group]).trim()
        : ''
      const trackingGroup = columns.trackingGroup >= 0
        ? normalizeCellValue(normalizedRow[columns.trackingGroup]).trim()
        : ''
      const trackingStatus = columns.trackingStatus >= 0
        ? normalizeCellValue(normalizedRow[columns.trackingStatus]).trim()
        : ''
      const course = columns.course >= 0 ? normalizeCellValue(normalizedRow[columns.course]).trim() : ''
      const submittedAt = columns.submittedAt >= 0 ? normalizeCellValue(normalizedRow[columns.submittedAt]).trim() : ''
      const studentNumber = columns.number >= 0 ? normalizeCellValue(normalizedRow[columns.number]).trim() : ''
      const studentName = columns.realName >= 0 ? normalizeCellValue(normalizedRow[columns.realName]).trim() : ''
      const nickname = columns.nickname >= 0 ? normalizeCellValue(normalizedRow[columns.nickname]).trim() : ''
      if (columns.mode === 'questionnaire' && !sequence) {
        return null
      }
      if (columns.mode === 'student' && !studentNumber && !studentName && !nickname) {
        return null
      }

      const identityValues = {
        studentNumber,
        studentName,
        nickname,
      } satisfies Record<StudentLookupIdentityField, string>
      const identity = columns.identityColumns
        .filter((column) => !isStudentLookupColumnHidden(column.index))
        .map((column) => identityValues[column.field])
        .filter(Boolean)
        .join(' ')
      const fallbackLabel = `第 ${getSheetRowHeaderLabel(getGridRowIndex(rowIndex))} 行`
      const label = columns.mode === 'questionnaire'
        ? sequence
        : identity || fallbackLabel
      const secondaryLabel = columns.mode === 'questionnaire'
        ? [studentNumber, studentName || nickname].filter(Boolean).join(' ')
        : group
      return {
        key: columns.mode === 'questionnaire'
          ? sequence
          : `${rowIndex}:${group}:${studentNumber}:${studentName}:${nickname}`,
        mode: columns.mode,
        rowIndex,
        sequence,
        group,
        trackingGroup,
        trackingStatus,
        course,
        submittedAt,
        studentNumber,
        studentName,
        nickname,
        label,
        secondaryLabel,
      }
    })
    .filter((option): option is StudentLookupOption => !!option)
})
const shouldShowStudentLookup = computed(() => (
  shouldRenderSheetContent.value
  && studentLookupColumnIndexes.value != null
  && studentLookupOptions.value.length > 0
))
function isStudentLookupArchivedOption(option: StudentLookupOption) {
  return (
    option.trackingGroup === REGISTRATION_FROZEN_GROUP
    || option.trackingStatus === REGISTRATION_FROZEN_STATUS
  )
}
const isStudentLookupViewActive = computed(() => (
  shouldShowStudentLookup.value && sheetWorkspaceView.value === 'lookup'
))
const isOriginalSheetViewActive = computed(() => (
  !shouldShowStudentLookup.value || sheetWorkspaceView.value === 'sheet'
))
const shouldMountOriginalHotTable = computed(() => (
  isOriginalSheetViewActive.value
  && shouldRenderSheetContent.value
  && !sheetHotViewportMountPending.value
))
const shouldShowOriginalSheetArea = computed(() => (
  props.sheetId == null || !shouldRenderSheetContent.value || isOriginalSheetViewActive.value
))
const studentLookupMode = computed<StudentLookupMode>(() => studentLookupColumnIndexes.value?.mode ?? 'student')
const isStudentLookupQuestionnaireMode = computed(() => studentLookupMode.value === 'questionnaire')
const studentLookupGroupOptions = computed(() => {
  if (isStudentLookupQuestionnaireMode.value) {
    return []
  }

  const groups = Array.from(new Set(
    studentLookupOptions.value
      .map((option) => option.group)
      .filter((group) => group.trim() !== ''),
  ))
  groups.sort((left, right) => STUDENT_LOOKUP_COLLATOR.compare(left, right))
  return groups
})
const studentLookupPanelTitle = computed(() => '速查')
const sheetWorkspaceViewOptions = computed<SheetWorkspaceViewOption[]>(() => {
  const options: SheetWorkspaceViewOption[] = [{ value: 'sheet', label: '表格' }]
  if (shouldShowStudentLookup.value) {
    options.push({ value: 'lookup', label: studentLookupPanelTitle.value })
  }
  return options
})
const shouldShowSheetWorkspaceViewSelect = computed(() => sheetWorkspaceViewOptions.value.length > 1)
const currentWorkbookTitle = computed(() => {
  const matchedWorkbook = sheetWorkbookItems.value.find((item) => item.id === props.workbookId)
  return normalizeCellValue(props.workbookTitle || matchedWorkbook?.title || sheetWorkbookItems.value[0]?.title || '').trim()
})
const isNianzhuChuangguanWorkbook = computed(() => (
  props.workbookId === NIANZHU_CHUANGGUAN_WORKBOOK_ID
  || currentWorkbookTitle.value.includes(NIANZHU_CHUANGGUAN_TITLE_KEYWORD)
))
const shouldShowExcelImportResetButton = computed(() => !isNianzhuChuangguanWorkbook.value)
const shouldShowExcelImportSyncButton = computed(() => sheetTitle.value.trim() === '报名表')
function resolveAttendanceCourseType(courseName: string): AttendanceCourseUpdateDataCourseType | null {
  if (courseName.includes('梵呗')) {
    return 'fanbei'
  }
  if (
    courseName.includes('念住')
    || courseName.includes('觉观')
    || courseName.includes('禅宗')
    || courseName.includes('修道班')
  ) {
    return 'nianzhu'
  }
  return null
}
const attendanceCourseUpdateTarget = computed(() => {
  const candidates = [currentWorkbookTitle.value, sheetTitle.value]
  for (const candidate of candidates) {
    const text = normalizeStudentLookupFeedbackCourseName(candidate)
    const courseType = resolveAttendanceCourseType(text)
    if (courseType) {
      return { courseName: text, courseType }
    }
  }
  return null
})
const studentLookupStudentPlaceholder = computed(() => {
  const columns = studentLookupColumnIndexes.value
  if (!columns) {
    return '点击此处下拉框可以选择查看自己的考勤数据'
  }
  if (columns.mode === 'questionnaire') {
    return '输入或选择序号'
  }

  return '点击此处下拉框可以选择查看自己的考勤数据'
})
const filteredStudentLookupOptions = computed(() => {
  if (isStudentLookupQuestionnaireMode.value || !studentLookupGroup.value) {
    return studentLookupOptions.value
  }
  return studentLookupOptions.value.filter((option) => option.group === studentLookupGroup.value)
})
const selectedStudentLookupOption = computed(() => (
  studentLookupOptions.value.find((option) => option.key === studentLookupStudentKey.value)
    ?? (
      isStudentLookupQuestionnaireMode.value
        ? studentLookupOptions.value.find((option) => option.sequence === studentLookupStudentKey.value.trim())
        : null
    )
    ?? null
))
const selectedStudentLookupDetail = computed(() => {
  const option = selectedStudentLookupOption.value
  return option ? buildRowDetail(option.rowIndex) : null
})
function normalizeStudentLookupFeedbackCourseName(value: unknown) {
  const text = normalizeCellValue(value).trim()
  if (!text) {
    return ''
  }
  const normalized = text
    .replace(/\s+/g, '')
    .replace(/[\/／\\|-]?(考勤表|问卷数据)$/u, '')
  return normalized || ''
}

const studentLookupFeedbackCourseName = computed(() => {
  const optionCourse = normalizeStudentLookupFeedbackCourseName(selectedStudentLookupOption.value?.course)
  if (optionCourse) {
    return optionCourse
  }

  const workbookTitle = normalizeStudentLookupFeedbackCourseName(currentWorkbookTitle.value)
  if (workbookTitle) {
    return workbookTitle
  }

  return normalizeStudentLookupFeedbackCourseName(sheetTitle.value)
})
const studentLookupFeedbackCorrectionExample = computed(() => (
  attendanceFeedbackCorrectionExample(studentLookupFeedbackCourseName.value)
))
const studentLookupFeedbackStudentId = computed(() => (
  normalizeCellValue(selectedStudentLookupOption.value?.studentNumber).trim()
))
const studentLookupFeedbackStudentName = computed(() => {
  const option = selectedStudentLookupOption.value
  return normalizeCellValue(option?.studentName).trim()
})
const studentLookupFeedbackNickname = computed(() => {
  const option = selectedStudentLookupOption.value
  return normalizeCellValue(option?.nickname).trim()
})
const canLoadStudentLookupFeedbackHistory = computed(() => Boolean(
  studentLookupFeedbackCourseName.value
  && studentLookupFeedbackStudentName.value,
))
const studentLookupFeedbackCurrentDraftKey = computed(() => JSON.stringify({
  course: studentLookupFeedbackCourseName.value,
  studentId: studentLookupFeedbackStudentId.value,
  studentName: studentLookupFeedbackStudentName.value,
  correctionRequest: studentLookupFeedbackCorrectionRequest.value.trim(),
}))
const hasSubmittedStudentLookupFeedbackDraft = computed(() => (
  studentLookupFeedbackLastSubmittedKey.value !== ''
  && studentLookupFeedbackLastSubmittedKey.value === studentLookupFeedbackCurrentDraftKey.value
))

function buildStudentLookupDetailSections(detail: SheetRowDetail | null) {
  if (!detail) {
    return []
  }

  return buildStudentLookupDetailSectionsFromItems(detail.items)
}

function buildStudentLookupDetailSectionsFromItems(items: SheetRowDetailItem[]) {
  return items.reduce<StudentLookupDetailSection[]>((sections, item) => {
    const title = getStudentLookupSectionTitle(item.columnIndex)
    const current = sections[sections.length - 1]
    if (current && current.title === title) {
      current.items.push(item)
    } else {
      sections.push({ title, items: [item] })
    }
    return sections
  }, [])
}

function compareStudentLookupOptionsBySequenceDesc(left: StudentLookupOption, right: StudentLookupOption) {
  const result = STUDENT_LOOKUP_COLLATOR.compare(right.sequence, left.sequence)
  return result !== 0 ? result : right.rowIndex - left.rowIndex
}

function getQuestionnaireLookupIdentityName(option: StudentLookupOption) {
  return normalizeCellValue(option.studentName || option.nickname).trim()
}

function getQuestionnaireRelatedOptions(option: StudentLookupOption) {
  if (option.mode !== 'questionnaire') {
    return [option]
  }

  const course = normalizeCellValue(option.course).trim()
  const identityName = getQuestionnaireLookupIdentityName(option)
  if (!course || !identityName) {
    return [option]
  }

  return studentLookupOptions.value
    .filter((candidate) => (
      candidate.mode === 'questionnaire'
      && normalizeCellValue(candidate.course).trim() === course
      && getQuestionnaireLookupIdentityName(candidate) === identityName
    ))
    .sort(compareStudentLookupOptionsBySequenceDesc)
}

function getQuestionnaireRecordTitle(option: StudentLookupOption) {
  const parts = [`序号 ${option.sequence || getSheetRowHeaderLabel(getGridRowIndex(option.rowIndex))}`]
  if (option.submittedAt) {
    parts.push(option.submittedAt)
  }
  return parts.join(' · ')
}

function getStudentLookupItemHeader(item: SheetRowDetailItem) {
  return normalizeCellValue(item.label).trim()
}

function getStudentLookupDetailItemValueMap(detail: SheetRowDetail) {
  const values = new Map<string, string>()
  detail.items.forEach((item) => {
    values.set(getStudentLookupItemHeader(item), normalizeCellValue(item.value).trim())
  })
  return values
}

function shouldShowQuestionnaireDetailItem(
  item: SheetRowDetailItem,
  selectedValues: Map<string, string>,
  current: boolean,
) {
  const header = getStudentLookupItemHeader(item)
  if (STUDENT_LOOKUP_QUESTIONNAIRE_TITLE_HEADERS.has(header)) {
    return false
  }
  if (item.empty) {
    return false
  }
  if (current) {
    return true
  }

  const value = normalizeCellValue(item.value).trim()
  const selectedValue = selectedValues.get(header) ?? ''
  if (
    (
      STUDENT_LOOKUP_QUESTIONNAIRE_CONTEXT_HEADERS.has(header)
      || STUDENT_LOOKUP_QUESTIONNAIRE_IDENTITY_HEADERS.has(header)
    )
    && value === selectedValue
  ) {
    return false
  }
  return true
}

const selectedStudentLookupDetailRecords = computed<StudentLookupDetailRecord[]>(() => {
  const option = selectedStudentLookupOption.value
  if (!option) {
    return []
  }

  const selectedDetail = buildRowDetail(option.rowIndex)
  const selectedValues = selectedDetail ? getStudentLookupDetailItemValueMap(selectedDetail) : new Map<string, string>()

  return getQuestionnaireRelatedOptions(option)
    .map((candidate): StudentLookupDetailRecord | null => {
      const detail = buildRowDetail(candidate.rowIndex)
      if (!detail) {
        return null
      }
      const current = candidate.key === option.key
      const items = candidate.mode === 'questionnaire'
        ? detail.items.filter((item) => shouldShowQuestionnaireDetailItem(item, selectedValues, current))
        : detail.items
      return {
        key: candidate.key || `${candidate.rowIndex}`,
        title: candidate.mode === 'questionnaire' ? getQuestionnaireRecordTitle(candidate) : '',
        current,
        sections: buildStudentLookupDetailSectionsFromItems(items),
      }
    })
    .filter((record): record is StudentLookupDetailRecord => !!record)
})

function getPercentileWidth(widths: number[], percentile: number) {
  if (!widths.length) {
    return 0
  }
  const sorted = [...widths].sort((a, b) => a - b)
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil(sorted.length * percentile) - 1))
  return sorted[index]
}

function getOutlierAwareContentWidth(widths: number[], minimumWidth: number) {
  if (!widths.length) {
    return minimumWidth
  }
  const p75 = getPercentileWidth(widths, 0.75)
  const p95 = getPercentileWidth(widths, 0.95)
  const readableWidth = Math.max(p75, Math.min(p95, p75 * 1.8))
  return Math.max(minimumWidth, Math.ceil(readableWidth))
}

function getStudentLookupValueFont(style: SheetResolvedCellValueStyle | null | undefined) {
  if (!style?.fontSize && !style?.fontFamily) {
    return STUDENT_LOOKUP_VALUE_FALLBACK_FONT
  }
  const fontSize = Number.parseFloat(style?.fontSize ?? '')
  const normalizedFontSize = Number.isFinite(fontSize) ? fontSize : DEFAULT_COLUMN_FONT_SIZE
  const fontFamily = style?.fontFamily || TABLE_FONT_FAMILY
  return `400 ${normalizedFontSize}px ${fontFamily}`
}

function getLongestStudentLookupValueLineWidth(item: SheetRowDetailItem) {
  const value = normalizeCellValue(item.value).trim()
  if (!value) {
    return 0
  }
  const font = getStudentLookupValueFont(item.valueStyle)
  return value
    .split(/\r?\n/)
    .reduce((width, line) => Math.max(width, measureTextWidth(line.trim(), font)), 0)
}

function getStudentLookupKeyContentWidth(item: SheetRowDetailItem) {
  const markerWidth = measureTextWidth(item.marker, STUDENT_LOOKUP_MARKER_FONT)
  const labelWidth = measureTextWidth(item.label, STUDENT_LOOKUP_KEY_FONT)
  return markerWidth
    + STUDENT_LOOKUP_KEY_MARKER_GAP
    + labelWidth
    + STUDENT_LOOKUP_KEY_HORIZONTAL_PADDING
}

function getStudentLookupLayoutStyle(records: StudentLookupDetailRecord[]) {
  const items = records.flatMap((record) => record.sections.flatMap((section) => section.items))
  const keyWidths = items.map(getStudentLookupKeyContentWidth)
  const valueWidths = items.map((item) => (
    getLongestStudentLookupValueLineWidth(item) + STUDENT_LOOKUP_VALUE_HORIZONTAL_PADDING
  ))
  const keyWidth = getOutlierAwareContentWidth(keyWidths, STUDENT_LOOKUP_KEY_MIN_WIDTH)
  const valueWidth = getOutlierAwareContentWidth(valueWidths, STUDENT_LOOKUP_VALUE_MIN_WIDTH)
  const panelWidth = keyWidth
    + valueWidth
    + STUDENT_LOOKUP_PANEL_HORIZONTAL_PADDING
    + STUDENT_LOOKUP_PANEL_BORDER_WIDTH
  return {
    '--sheet-student-lookup-key-width': `${keyWidth}px`,
    '--sheet-student-lookup-panel-width': `${Math.ceil(panelWidth)}px`,
  }
}

function normalizeSheetWorkspaceView(value: unknown): SheetWorkspaceView | null {
  const text = normalizeCellValue(value).trim()
  return text === 'lookup' || text === 'sheet' ? text : null
}

function readPersistedSheetWorkspaceView() {
  if (typeof window === 'undefined') {
    return null
  }

  try {
    return normalizeSheetWorkspaceView(window.localStorage.getItem(sheetWorkspaceViewStorageKey.value))
  } catch {
    window.localStorage.removeItem(sheetWorkspaceViewStorageKey.value)
    return null
  }
}

function persistSheetWorkspaceViewToLocalStorage(view: SheetWorkspaceView = sheetWorkspaceView.value) {
  if (typeof window === 'undefined' || !shouldShowStudentLookup.value) {
    return
  }
  window.localStorage.setItem(sheetWorkspaceViewStorageKey.value, view)
}

function getDefaultSheetWorkspaceView(): SheetWorkspaceView {
  const requestedView = normalizeSheetWorkspaceView(props.initialWorkspaceView)
  if (requestedView) {
    return requestedView
  }
  return shouldDefaultToStudentLookupView() ? 'lookup' : 'sheet'
}

function restoreSheetWorkspaceViewFromLocalStorage(options?: { applyInitialWorkspaceView?: boolean }) {
  const requestedView = options?.applyInitialWorkspaceView === true
    ? normalizeSheetWorkspaceView(props.initialWorkspaceView)
    : null
  const nextView = shouldShowStudentLookup.value
    ? requestedView ?? readPersistedSheetWorkspaceView() ?? getDefaultSheetWorkspaceView()
    : 'sheet'
  const previousView = sheetWorkspaceView.value
  sheetWorkspaceView.value = nextView
  if (nextView === 'sheet') {
    void nextTick(() => {
      void updateSheetViewportHeight('workspaceViewRestore').then((rendered) => {
        if (!rendered && previousView !== nextView) {
          renderCurrentHotWithReason('workspace-view-restore')
        }
      })
    })
  }
}

function setSheetWorkspaceView(view: SheetWorkspaceView) {
  if (view === 'lookup' && !shouldShowStudentLookup.value) {
    return
  }
  if (sheetWorkspaceView.value === view) {
    return
  }
  sheetWorkspaceView.value = view
  persistSheetWorkspaceViewToLocalStorage(view)
  if (view === 'sheet') {
    void updateSheetViewportHeight('workspaceViewSwitch').then((rendered) => {
      if (!rendered) {
        renderCurrentHotWithReason('workspace-view-switch')
      }
    })
  }
}

function handleSheetWorkspaceViewChange(value: unknown) {
  const view = normalizeSheetWorkspaceView(value)
  if (view) {
    setSheetWorkspaceView(view)
  }
}

function getSheetWorkspaceViewLabel(view: SheetWorkspaceView) {
  return sheetWorkspaceViewOptions.value.find((option) => option.value === view)?.label ?? (
    view === 'lookup' ? studentLookupPanelTitle.value : '表格'
  )
}

function closeSheetWorkspaceViewLinkMenu() {
  sheetWorkspaceViewLinkMenu.value.visible = false
}

function openSheetWorkspaceViewLinkMenu(event: MouseEvent, trigger: HTMLButtonElement) {
  if (!canReadSheet.value || typeof window === 'undefined') {
    return
  }

  event.preventDefault()
  event.stopPropagation()
  closeColumnNotePopover()
  closeColumnFilterPopover()

  const margin = 8
  const menuWidth = 180
  const menuItemCount = 2 + (canEditConfig.value ? 2 : 0) + (canManageAccess.value ? 1 : 0)
  const menuHeight = 8 + menuItemCount * 32
  const maxX = Math.max(margin, window.innerWidth - menuWidth - margin)
  const maxY = Math.max(margin, window.innerHeight - menuHeight - margin)
  const triggerRect = trigger.getBoundingClientRect()
  const targetX = triggerRect.left
  const targetY = triggerRect.bottom + 4
  sheetWorkspaceViewLinkMenu.value.x = Math.min(Math.max(targetX, margin), maxX)
  sheetWorkspaceViewLinkMenu.value.y = Math.min(Math.max(targetY, margin), maxY)
  sheetWorkspaceViewLinkMenu.value.visible = true
}

function buildSheetWorkspaceViewLink(view: SheetWorkspaceView) {
  if (typeof window === 'undefined') {
    return ''
  }

  const url = new URL(window.location.href)
  url.searchParams.delete('mode')
  url.searchParams.delete('sheetView')
  url.searchParams.set('view', view)
  return url.toString()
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

async function copySheetWorkspaceViewLink(view: SheetWorkspaceView) {
  try {
    await copyTextToClipboard(buildSheetWorkspaceViewLink(view))
    ElMessage.success(`已复制${getSheetWorkspaceViewLabel(view)}链接`)
  } catch (error) {
    console.warn('Failed to copy sheet workspace view link:', error)
    ElMessage.error('复制链接失败')
  } finally {
    closeSheetWorkspaceViewLinkMenu()
  }
}

function openSheetSettingsFromWorkspaceViewMenu() {
  closeSheetWorkspaceViewLinkMenu()
  openSheetSettings()
}

function downloadSheetExportFromWorkspaceViewMenu() {
  closeSheetWorkspaceViewLinkMenu()
  void downloadSheetExport()
}

async function renameSheetFromWorkspaceViewMenu() {
  closeSheetWorkspaceViewLinkMenu()
  if (props.sheetId == null) {
    return
  }
  if (!ensureCanEditConfig()) {
    return
  }

  let value = ''
  try {
    const result = await ElMessageBox.prompt('请输入工作表名称', '重命名工作表', {
      inputValue: sheetTitle.value,
      confirmButtonText: '保存',
      cancelButtonText: '取消',
      inputValidator: (inputValue) => inputValue.trim() ? true : '工作表名称不能为空',
    })
    value = result.value
  } catch {
    return
  }

  const nextTitle = value.trim()
  if (!nextTitle || nextTitle === sheetTitle.value) return

  try {
    await renameWorksheetTitle(nextTitle)
    ElMessage.success('已重命名')
  } catch (error) {
    console.warn('Failed to rename sheet:', error)
    if (getNoteSheetApiErrorStatus(error) === 409) {
      ElMessage.warning('工作表数据已由其他页面或系统任务更新，已保留本地状态，请刷新后合并')
    } else {
      ElMessage.error('重命名失败')
    }
  }
}

/** Title mutations advance the editor revision without replacing its undo history. */
async function renameWorksheetTitle(nextTitle: string) {
  const id = props.sheetId
  if (id == null || !ensureCanEditConfig()) throw new Error('没有权限重命名该工作表')
  if (nextTitle === sheetTitle.value) return
  const previousTitle = sheetTitle.value
  sheetTitle.value = nextTitle
  try {
    const saved = await updateNoteSheet(id, {
      title: nextTitle,
      base_version: Number(sheetVersion.value || 1),
    }, { workbookId: props.workbookId })
    sheetTitle.value = saved.title || nextTitle
    sheetVersion.value = Number(saved.version || sheetVersion.value)
    sheetRemoteConflictActive = false
    emitSheetSync(saved)
  } catch (error) {
    sheetTitle.value = previousTitle
    if (getNoteSheetApiErrorStatus(error) === 409) sheetRemoteConflictActive = true
    throw error
  }
}

function openSheetAccessFromWorkspaceViewMenu() {
  closeSheetWorkspaceViewLinkMenu()
  const { sheetId, workbookId } = props
  if (sheetId == null) {
    return
  }
  if (!canManageAccess.value) {
    warnReadOnlyAction()
    return
  }
  const accountGeneration = userStore.getGeneration()
  const request: NonNullable<SheetWorkspaceDialogs['access']> = {
    target: { type: 'sheet', id: sheetId, title: sheetTitle.value || '工作表' },
    current: () => sheetAccessDialog.value === request && props.sheetId === sheetId
      && props.workbookId === workbookId && userStore.getGeneration() === accountGeneration && canManageAccess.value,
    beforeSave: flush,
    close: () => { if (sheetAccessDialog.value === request) sheetAccessDialog.value = null },
    saved: handleSheetAccessSaved,
  }
  sheetAccessDialog.value = request
}

function handleSheetAccessSaved(access: NoteSheetResourceAccess) {
  remoteAccessCapabilities.value = access.capabilities
}
const showContextMenuFallbackButton = computed(() => (
  touchContextMenuFallbackEnabled.value
  && shouldRenderSheetContent.value
  && isOriginalSheetViewActive.value
  && shouldUseEnhancedSheetRenderSettings.value
  && (
    hasContextMenuFallbackSelection.value
    || !!formulaBarCell.value
    || !!selectedColumnMarkerBounds.value
  )
  && !workspaceLoading.value
))
const pageStatusText = computed(() => {
  if (props.sheetId == null) {
    return ''
  }

  const pageSizeText = effectivePaginationEnabled.value
    ? `，每页 ${formatSheetStatusNumber(pageSize.value)} 行`
    : ''
  const hasActiveFilters = activeColumnFilterEntries.value.length > 0 || externalRowFilterProgramActive.value
  if (!hasActiveFilters) {
    const total = effectivePaginationEnabled.value ? totalRowCount.value : pageWorkingRowCount.value
    return `共 ${formatSheetStatusNumber(total)} 行${pageSizeText}`
  }

  const filteredCount = effectivePaginationEnabled.value && pageRowIndexes.value !== null
    ? totalRowCount.value
    : filteredVisibleRowCount.value
  const sourceCount = effectivePaginationEnabled.value
    ? Math.max(unfilteredTotalRowCount.value, totalRowCount.value, pageLoadedRowCount.value, rows.value.length)
    : Math.max(rows.value.length, filteredVisibleRowCount.value)
  return `共 ${formatSheetStatusNumber(filteredCount)}/${formatSheetStatusNumber(sourceCount)} 行${pageSizeText}`
})

function formatSheetStatusNumber(value: unknown) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) {
    return '0'
  }
  return Math.max(0, Math.round(numeric)).toLocaleString('zh-CN')
}

const cellStyleDialogTitle = computed(() => {
  const count = cellStyleDialogCells.value.length
  return count > 1 ? `设置 ${count} 个单元格格式` : '设置单元格格式'
})

const formulaBarAddress = computed(() => {
  const cell = formulaBarCell.value
  if (!cell) {
    return ''
  }
  return getCellReferenceLabelForSheetRow(cell.documentGridRow, cell.column)
})

const duplicateHighlightMap = computed(() => {
  const highlightMap = new Map<string, string>()

  columnHeaders.value.forEach((header, columnIndex) => {
    const columnConfig = normalizeColumnConfig(columnConfigs.value[header])
    if (!columnConfig.duplicate_value_highlight) {
      return
    }

    const duplicateRows = new Map<string, number[]>()
    rows.value.forEach((row, rowIndex) => {
      const normalizedValue = normalizeCellValue(row?.[columnIndex] ?? '').trim()
      if (!normalizedValue) {
        return
      }

      const matchedRows = duplicateRows.get(normalizedValue)
      if (matchedRows) {
        matchedRows.push(rowIndex)
      } else {
        duplicateRows.set(normalizedValue, [rowIndex])
      }
    })

    duplicateRows.forEach((rowIndexes, cellValue) => {
      if (rowIndexes.length < 2) {
        return
      }

      const baseColor = getDuplicateHighlightBaseColor(cellValue)
      if (!baseColor) {
        return
      }

      rowIndexes.forEach((rowIndex) => {
        highlightMap.set(`${rowIndex}:${columnIndex}`, baseColor)
      })
    })
  })

  return highlightMap
})

const invalidValueHighlightMap = computed(() => {
  const highlightMap = new Map<string, string>()

  columnHeaders.value.forEach((header, columnIndex) => {
    const columnConfig = normalizeColumnConfig(columnConfigs.value[header])
    if (columnConfig.value_type === 'text' && columnConfig.text_rule === 'none' && columnConfig.allow_empty) {
      return
    }

    rows.value.forEach((row, rowIndex) => {
      if (isSyntheticEmptyDisplayRow(rowIndex)) {
        return
      }
      const rawValue = row?.[columnIndex] ?? ''
      const cellValue = getCellSemanticValue(rowIndex, columnIndex, rawValue)
      if (isColumnValueValidByConfig(cellValue, columnConfig)) {
        return
      }
      highlightMap.set(`${rowIndex}:${columnIndex}`, INVALID_VALUE_HIGHLIGHT_COLOR)
    })
  })

  return highlightMap
})

const cellAccentStyleMap = computed(() => {
  const styleMap = new Map<string, { backgroundColor: string }>()
  const duplicateMap = duplicateHighlightMap.value
  const invalidMap = invalidValueHighlightMap.value
  const keys = new Set<string>([
    ...duplicateMap.keys(),
    ...invalidMap.keys(),
  ])

  keys.forEach((key) => {
    const sourceColors = [
      duplicateMap.get(key),
      invalidMap.get(key),
    ].filter((color): color is string => !!color)
    const accentStyle = mixCellAccentStyle(sourceColors)
    if (accentStyle) {
      styleMap.set(key, accentStyle)
    }
  })

  return styleMap
})

const hasFormulaExpressions = computed(() => {
  const headers = normalizeHeaders(columnHeaders.value)
  return [
    ...getCurrentFormulaHeaderRows(headers),
    ...rows.value,
  ].some((row) => normalizeRow(row, headers).some(isFormulaExpression))
})

const formulaDisplayState = shallowRef<FormulaDisplayState>(createEmptyFormulaDisplayState())
const normalizedDocumentFormulaDisplayCache = new WeakMap<SheetDocument, FormulaDisplayState>()
const formulaDisplayStateSignatureCache = new Map<string, FormulaDisplayState>()
const normalizedDocumentCellMetaCache = new WeakMap<SheetDocument, SheetCellMetaMap>()

const activeColumnFilterEntries = computed(() => getActiveColumnFilterEntries())
const normalizedBaseExternalRowFilterPrograms = computed(() => {
  const programs = [
    props.baseRowFilterProgram,
    ...(Array.isArray(props.baseRowFilterPrograms) ? props.baseRowFilterPrograms : []),
  ]
  return programs
    .filter((program): program is ExternalSheetRowFilterProgram => !!program)
    .map((program) => normalizeExternalRowFilterProgram(program))
})
const normalizedExternalRowFilterProgram = computed(() => normalizeExternalRowFilterProgram(props.rowFilterProgram))
const baseExternalRowFilterProgramActive = computed(() => normalizedBaseExternalRowFilterPrograms.value.some(
  (program) => isExternalRowFilterProgramActive(program),
))
const rowExternalRowFilterProgramActive = computed(() => isExternalRowFilterProgramActive(normalizedExternalRowFilterProgram.value))
const externalRowFilterProgramActive = computed(() => (
  baseExternalRowFilterProgramActive.value
  || rowExternalRowFilterProgramActive.value
))
const filteredVisibleRowCount = computed(() => Math.max(0, rows.value.length - dataFilterHiddenRows.value.length))

const columnHashColorStyleMap = computed(() => {
  const styleMap = new Map<string, HashColorStyle>()
  const headers = normalizeHeaders(columnHeaders.value)
  if (!headers.length || !rows.value.length) {
    return styleMap
  }

  const normalizedRows = rows.value.map((row) => normalizeRow(row, headers))
  const normalizedConfigs = normalizeColumnConfigs(columnConfigs.value, headers)
  const displayState = formulaDisplayState.value
  headers.forEach((header, columnIndex) => {
    const config = normalizedConfigs[header]
    const mode = normalizeColumnHashColorMode(config?.hash_color_mode)
    if (mode === 'none') {
      return
    }

    const tone = normalizeColumnHashColorTone(config?.hash_color_tone)
    const seeds = Array.from(new Set(normalizedRows
      .map((row, rowIndex) => getCellDisplayText(
        rowIndex,
        columnIndex,
        row[columnIndex] ?? '',
        displayState,
        headers,
        normalizedConfigs,
      ).trim())
      .filter(Boolean))).sort(compareHashColorSeeds)
    if (!seeds.length) {
      return
    }

    const tokens = resolveStableVisualTokens(seeds, {
      ...getHashColorTokenOptions(mode, tone),
      minAdjacentHueDistance: HASH_COLOR_MIN_ADJACENT_HUE_DISTANCE,
      minHueDistance: HASH_COLOR_MIN_USED_HUE_DISTANCE,
    })
    seeds.forEach((seed, index) => {
      const key = createColumnHashColorStyleKey(columnIndex, mode, tone, seed)
      if (styleMap.has(key)) {
        return
      }

      const token = tokens[index]
      const style = token ? createHashColorStyleFromToken(mode, tone, token) : null
      if (style) {
        styleMap.set(key, style)
      }
    })
  })

  return styleMap
})

const columnFilterPopoverIsOptionMode = computed(() => {
  const columnIndex = columnFilterPopover.value.columnIndex
  return columnIndex != null && isColumnFilterOptionMode(columnIndex)
})
const columnFilterPopoverShouldUseGlobalOptions = computed(() => (
  columnFilterPopoverIsOptionMode.value
  && effectivePaginationEnabled.value
  && props.sheetId != null
))
const columnFilterPopoverIsDateMode = computed(() => {
  const columnIndex = columnFilterPopover.value.columnIndex
  return columnIndex != null && isColumnFilterDateMode(columnIndex)
})
const columnFilterPopoverIsNumberMode = computed(() => {
  const columnIndex = columnFilterPopover.value.columnIndex
  return columnIndex != null && isColumnFilterNumberMode(columnIndex)
})
const columnFilterPopoverOptions = computed<ColumnFilterOptionView[]>(() => {
  const columnIndex = columnFilterPopover.value.columnIndex
  if (columnIndex == null || !columnFilterPopoverIsOptionMode.value) {
    return []
  }

  const excludedSet = new Set(columnFilterPopover.value.draftExcludedValues)
  if (columnFilterPopoverShouldUseGlobalOptions.value && !columnFilterPopover.value.globalOptionsLoaded) {
    return []
  }

  const sourceOptions = columnFilterPopoverShouldUseGlobalOptions.value
    ? columnFilterPopover.value.globalOptions
    : getColumnFilterOptions(columnIndex)
  return sourceOptions.map((option) => ({
    ...option,
    selected: !excludedSet.has(option.value),
  }))
})
const columnFilterPopoverOptionEntries = computed<ColumnFilterOptionListEntry[]>(() => (
  buildColumnFilterOptionEntries(columnFilterPopoverOptions.value)
))
const columnFilterPopoverOptionScopeText = computed(() => {
  if (!columnFilterPopoverIsOptionMode.value) {
    return ''
  }
  if (columnFilterPopoverShouldUseGlobalOptions.value) {
    if (columnFilterPopover.value.globalOptionsLoading) {
      return '读取全表选项...'
    }
    if (columnFilterPopover.value.globalOptionsLoaded) {
      return `全表 ${formatColumnFilterCount(columnFilterPopover.value.globalOptionTotalRows)}行`
    }
    if (columnFilterPopover.value.globalOptionsError) {
      return '全表读取失败'
    }
    return '读取全表选项...'
  }

  if (effectivePaginationEnabled.value) {
    return '当前页'
  }
  return ''
})
const columnFilterPopoverOptionEmptyText = computed(() => {
  if (!columnFilterPopoverIsOptionMode.value) {
    return ''
  }
  if (!columnFilterPopoverShouldUseGlobalOptions.value) {
    return '暂无选项'
  }
  if (columnFilterPopover.value.globalOptionsError) {
    return '全表选项读取失败'
  }
  if (!columnFilterPopover.value.globalOptionsLoaded || columnFilterPopover.value.globalOptionsLoading) {
    return '正在读取全表选项...'
  }
  return '暂无选项'
})

const hiddenColumnIndexes = computed(() => (
  columnHeaders.value
    .map((header, index) => (columnConfigs.value[header]?.hidden === true ? index : -1))
    .filter((index) => index >= 0)
))

const hiddenColumnIndexSet = computed(() => new Set(hiddenColumnIndexes.value))

const hiddenColumnsForSettings = computed(() => (
  columnHeaders.value
    .map((header, index) => ({
      header,
      index,
      markerLabel: getColumnMarkerLabel(index),
      hidden: columnConfigs.value[header]?.hidden === true,
    }))
    .filter((item) => item.hidden)
))

const normalizedHeaderGroups = computed(() => normalizeHeaderGroups(headerGroups.value, columnHeaders.value.length))
const columnNoteDisplayMode = computed(() => sheetViewSettings.value.column_note_display)
const columnHeaderLevel = computed(() => normalizedHeaderGroups.value.length)
const columnNoteEntityHeaderLevel = computed(() => columnHeaderLevel.value + 1)
const hasMaterializedColumnNoteRow = computed(() => (
  sheetHeaderPrefixRows.value.length > columnNoteEntityHeaderLevel.value
))
const hasColumnNoteEntityRow = computed(() => (
  hasMaterializedColumnNoteRow.value
  || columnNoteDisplayMode.value !== 'none'
))
const shouldShowColumnNoteRow = computed(() => columnNoteDisplayMode.value === 'row' && hasColumnNoteEntityRow.value)
const columnNoteHeaderLevel = computed(() => (hasColumnNoteEntityRow.value ? columnNoteEntityHeaderLevel.value : -1))
const sheetHeaderRowCount = computed(() => (
  normalizedHeaderGroups.value.length
  + 1
  + (hasColumnNoteEntityRow.value ? 1 : 0)
))
const columnNoteHiddenRows = computed(() => {
  const noteRowIndex = columnNoteHeaderLevel.value
  if (noteRowIndex < 0 || shouldShowColumnNoteRow.value) {
    return []
  }
  return [noteRowIndex]
})
const columnFilterHiddenRows = computed(() => {
  if (activeColumnFilterEntries.value.length === 0) return []

  const hiddenRows: number[] = []
  rows.value.forEach((row, rowIndex) => {
    if (!doesRowMatchColumnFilters(row, rowIndex)) {
      hiddenRows.push(sheetHeaderRowCount.value + rowIndex)
    }
  })
  return hiddenRows
})
const externalRowFilterHiddenRows = computed(() => {
  if (!externalRowFilterProgramActive.value) return []

  const hiddenRows: number[] = []
  rows.value.forEach((row, rowIndex) => {
    if (
      (
        baseExternalRowFilterProgramActive.value
        && normalizedBaseExternalRowFilterPrograms.value.some((program) => (
          isExternalRowFilterProgramActive(program)
          && !doesRowMatchExternalRowFilterProgram(row, rowIndex, program)
        ))
      )
      || (
        rowExternalRowFilterProgramActive.value
        && !doesRowMatchExternalRowFilterProgram(row, rowIndex, normalizedExternalRowFilterProgram.value)
      )
    ) {
      hiddenRows.push(sheetHeaderRowCount.value + rowIndex)
    }
  })
  return hiddenRows
})
const dataFilterHiddenRows = computed(() => {
  const hiddenRowSet = new Set<number>([
    ...columnFilterHiddenRows.value,
    ...externalRowFilterHiddenRows.value,
  ])
  return [...hiddenRowSet].sort((left, right) => left - right)
})
const sheetFilterHiddenRows = computed(() => {
  const hiddenRowSet = new Set<number>([
    ...columnNoteHiddenRows.value,
    ...dataFilterHiddenRows.value,
  ])
  return [...hiddenRowSet].sort((left, right) => left - right)
})
const rowMarkerColumnCount = computed(() => (sheetViewSettings.value.show_row_numbers ? 1 : 0))

function isRowMarkerHotColumn(hotColumnIndex: number) {
  return rowMarkerColumnCount.value > 0 && hotColumnIndex === 0
}

function toHotColumnIndex(columnIndex: number) {
  return columnIndex + rowMarkerColumnCount.value
}

function toSheetColumnIndex(hotColumnIndex: number) {
  return hotColumnIndex - rowMarkerColumnCount.value
}

function getSheetColumnRangeFromHotRange(startHotColumn: number, endHotColumn: number) {
  const startHot = Math.min(startHotColumn, endHotColumn)
  const endHot = Math.max(startHotColumn, endHotColumn)
  const start = Math.max(toSheetColumnIndex(startHot), 0)
  const end = Math.min(toSheetColumnIndex(endHot), columnHeaders.value.length - 1)
  if (start > end) {
    return null
  }
  return { start, end }
}

function hotRangeIncludesRowMarker(startHotColumn: number, endHotColumn: number) {
  return rowMarkerColumnCount.value > 0
    && Math.min(startHotColumn, endHotColumn) <= 0
    && Math.max(startHotColumn, endHotColumn) >= 0
}

function getHotColumnCount() {
  return rowMarkerColumnCount.value + columnHeaders.value.length
}

const sheetColumnHeaders = computed<false | ((index: number) => string)>(() => {
  if (!sheetViewSettings.value.show_column_markers) {
    return false
  }
  return (hotColumnIndex: number) => {
    if (isRowMarkerHotColumn(hotColumnIndex)) {
      return ''
    }
    const columnIndex = toSheetColumnIndex(hotColumnIndex)
    return columnIndex >= 0 ? getColumnMarkerLabel(columnIndex) : ''
  }
})

const rowHeightLayoutState = computed(() => {
  let singleLineHeight = TABLE_LINE_HEIGHT
  let hasWrappedColumns = false
  const wrappedColumns: Array<{ index: number; fontSize: number; fontFamily: ColumnFontFamily; lineHeight: number }> = []

  columnHeaders.value.forEach((header, index) => {
    const config = columnConfigs.value[header]
    if (config?.hidden === true) {
      return
    }

    const fontSize = getColumnFontSizeFromConfig(config)
    const fontFamily = getColumnFontFamilyFromConfig(config)
    const lineHeight = getColumnLineHeightFromFontSize(fontSize)
    singleLineHeight = Math.max(singleLineHeight, lineHeight)

    if (normalizeColumnDisplayMode(config?.display_mode) !== 'single_line') {
      hasWrappedColumns = true
      wrappedColumns.push({ index, fontSize, fontFamily, lineHeight })
    }
  })

  return {
    hasWrappedColumns,
    singleLineHeight: singleLineHeight + TABLE_CELL_VERTICAL_PADDING * 2 + TABLE_CELL_BORDER_WIDTH,
    wrappedColumns,
  }
})

function expandHeaderGroupLabels(row: SheetHeaderGroupCell[], columnCount: number) {
  const labels: string[] = []
  for (const cell of row) {
    const colspan = Math.max(1, cell.colspan ?? 1)
    labels.push(cell.label)
    for (let index = 1; index < colspan && labels.length < columnCount; index += 1) {
      labels.push('')
    }
    if (labels.length >= columnCount) {
      break
    }
  }
  while (labels.length < columnCount) {
    labels.push('')
  }
  return labels
}

function getColumnNoteFromHeaderPrefixRow(columnIndex: number, headers = columnHeaders.value) {
  const noteRowIndex = columnNoteEntityHeaderLevel.value
  if (noteRowIndex < 0 || noteRowIndex >= sheetHeaderPrefixRows.value.length) {
    return ''
  }
  return normalizeColumnNote(normalizeRow(sheetHeaderPrefixRows.value[noteRowIndex], headers)[columnIndex])
}

function materializeColumnNotePrefixRow(noteOverrides: Record<number, string> = {}) {
  const headers = columnHeaders.value
  const noteRowIndex = columnNoteEntityHeaderLevel.value
  if (!headers.length || noteRowIndex < 0) {
    return false
  }

  const nextPrefixRows = sheetHeaderPrefixRows.value.map((row) => normalizeRow(row, headers))
  while (nextPrefixRows.length <= noteRowIndex) {
    nextPrefixRows.push(createEmptyRow(headers.length))
  }
  const noteRow = normalizeRow(nextPrefixRows[noteRowIndex], headers)
  headers.forEach((_, index) => {
    const hasOverride = Object.prototype.hasOwnProperty.call(noteOverrides, index)
    noteRow[index] = hasOverride
      ? normalizeColumnNote(noteOverrides[index])
      : (getColumnNote(index) || normalizeColumnNote(noteRow[index]))
  })
  nextPrefixRows[noteRowIndex] = noteRow
  sheetHeaderPrefixRows.value = nextPrefixRows
  return true
}

function syncColumnNotesFromHeaderPrefixRows() {
  if (!sheetHeaderPrefixRows.value.length || !columnHeaders.value.length) {
    return false
  }

  const mergedConfigs = mergeGridNoteRowIntoColumnConfigs(
    columnConfigs.value,
    sheetHeaderPrefixRows.value,
    columnHeaders.value,
    normalizedHeaderGroups.value.length,
    sheetHeaderPrefixRows.value.length,
  )
  if (mergedConfigs === columnConfigs.value) {
    return false
  }
  columnConfigs.value = mergedConfigs
  return true
}

const sheetGridRows = computed<SheetRow[]>(() => {
  const headers = columnHeaders.value
  const headerRows = normalizedHeaderGroups.value.map((row) => expandHeaderGroupLabels(row, headers.length))
  headerRows.push([...headers])
  if (hasColumnNoteEntityRow.value) {
    headerRows.push(headers.map((_, index) => (
      hasMaterializedColumnNoteRow.value
        ? getColumnNoteFromHeaderPrefixRow(index, headers)
        : getColumnNote(index)
    )))
  }
  return [
    ...headerRows,
    ...rows.value.map((row) => normalizeRow(row, headers)),
  ]
})

const configuredFrozenRows = computed(() => Math.min(
  Math.max(
    sheetHeaderRowCount.value,
    normalizeFrozenRowCount(sheetViewSettings.value.frozen_row_count, sheetGridRows.value.length),
  ),
  sheetGridRows.value.length,
))
const fixedRowsTop = computed(() => sheetRowFreezeFits.value ? configuredFrozenRows.value : 0)

const sheetHotGridRows = computed<SheetRow[]>(() => {
  if (rowMarkerColumnCount.value <= 0) {
    return sheetGridRows.value
  }
  return sheetGridRows.value.map((row) => [
    '',
    ...row,
  ])
})

const hotTableInstanceKey = computed(() => `sheet-${props.workbookId ?? 'standalone'}-${props.sheetId ?? 'inline'}`)

const rowMarkerColumnWidth = computed(() => {
  if (rowMarkerColumnCount.value <= 0) {
    return 0
  }

  const rowIndexes = new Set<number>()
  const gridRowCount = sheetGridRows.value.length
  for (let rowIndex = 0; rowIndex < Math.min(gridRowCount, sheetHeaderRowCount.value + 80); rowIndex += 1) {
    rowIndexes.add(rowIndex)
  }
  if (gridRowCount > 0) {
    rowIndexes.add(gridRowCount - 1)
  }

  const maxTextWidth = Array.from(rowIndexes).reduce((maxWidth, rowIndex) => (
    Math.max(maxWidth, measureTextWidth(getSheetRowHeaderLabel(rowIndex), TABLE_FONT))
  ), 0)
  return Math.min(
    Math.max(Math.ceil(maxTextWidth) + ROW_MARKER_WIDTH_PADDING, ROW_MARKER_MIN_COLUMN_WIDTH),
    ROW_MARKER_MAX_COLUMN_WIDTH,
  )
})

const sheetHotColumnWidths = computed(() => (
  rowMarkerColumnCount.value > 0
    ? [rowMarkerColumnWidth.value, ...columnWidths.value]
    : [...columnWidths.value]
))

const hotHiddenColumnIndexes = computed(() => (
  hiddenColumnIndexes.value.map((index) => toHotColumnIndex(index))
))

const hotHiddenColumnIndexSet = computed(() => new Set(hotHiddenColumnIndexes.value))

const sheetHotHiddenColumnsSettings = computed(() => ({
  columns: hotHiddenColumnIndexes.value,
  indicators: false,
}))

function handleModifyColWidth(width: number | undefined, hotColumn: number) {
  // Handsontable's Walkontable layer treats a width of 0 as "unset" and
  // replaces it with the 50px default. Keep hidden columns effectively at
  // zero while using a truthy value so they are not expanded again.
  return hotHiddenColumnIndexSet.value.has(hotColumn) ? 0.1 : width
}

function handleAfterHotInit() {
  queueMicrotask(() => {
    const hot = getHotInstance()
    if (!hot) {
      return
    }
    // Run after HiddenColumns (priority 2), whose 0px result would otherwise
    // be interpreted by Walkontable as the default 50px width.
    hot.addHook('modifyColWidth', handleModifyColWidth, 3)
    renderHotWithReason(hot, 'hidden-columns-width-hook')
  })
}

const sheetHotHiddenRowsSettings = computed(() => ({
  rows: sheetFilterHiddenRows.value,
  indicators: false,
}))

const sheetContentWidth = computed(() => {
  const hiddenHotColumnSet = new Set(hotHiddenColumnIndexes.value)
  const visibleWidth = sheetHotColumnWidths.value.reduce((total, width, index) => (
    hiddenHotColumnSet.has(index) ? total : total + normalizeColumnWidthValue(width)
  ), 0)
  return Math.max(240, Math.ceil(visibleWidth) + 2)
})

const sheetWorkspaceStyle = computed(() => (
  isContentHeightMode.value
    ? { '--sheet-content-width': `${sheetContentWidth.value}px` }
    : {}
))

const fixedHotColumnsStart = computed(() => (
  rowMarkerColumnCount.value > 0 || fixedColumnsStart.value > 0
    ? rowMarkerColumnCount.value + fixedColumnsStart.value
    : 0
))
const SHEET_HOT_MIN_COLUMN_RENDERING_OFFSET = 3
const SHEET_HOT_FROZEN_COLUMN_RENDERING_BUFFER = 2
const sheetHotViewportColumnRenderingOffset = computed(() => Math.max(
  SHEET_HOT_MIN_COLUMN_RENDERING_OFFSET,
  fixedHotColumnsStart.value + SHEET_HOT_FROZEN_COLUMN_RENDERING_BUFFER,
))

function getDocumentColumnNote(header: string, sourceConfigs: Record<string, SheetColumnConfig>) {
  return normalizeColumnNote(sourceConfigs[header]?.note)
}

function shouldIncludeFormulaNoteRow(
  settings: Required<SheetViewSettings>,
) {
  return settings.column_note_display !== 'none'
}

function getFormulaHeaderRowsForDocument(
  headers: string[],
  groups: SheetHeaderGroupCell[][],
  sourceConfigs: Record<string, SheetColumnConfig>,
  settings: Required<SheetViewSettings>,
) {
  const headerRows = groups.map((row) => expandHeaderGroupLabels(row, headers.length))
  headerRows.push([...headers])
  if (shouldIncludeFormulaNoteRow(settings)) {
    headerRows.push(headers.map((header) => getDocumentColumnNote(header, sourceConfigs)))
  }
  return headerRows
}

function getCurrentFormulaHeaderRows(headers = columnHeaders.value) {
  return sheetGridRows.value
    .slice(0, sheetHeaderRowCount.value)
    .map((row) => normalizeRow(row, headers))
}

function getSheetHeaderRowCountForColumnNoteEntity(shouldHaveColumnNoteEntityRow: boolean) {
  return normalizedHeaderGroups.value.length + 1 + (shouldHaveColumnNoteEntityRow ? 1 : 0)
}

function shouldHaveColumnNoteEntityRowForSettings(
  settings: Required<SheetViewSettings>,
) {
  return hasColumnNoteEntityRow.value || settings.column_note_display !== 'none'
}

function getSheetHeaderRowCountForSettings(settings: Required<SheetViewSettings>) {
  return getSheetHeaderRowCountForColumnNoteEntity(
    shouldHaveColumnNoteEntityRowForSettings(settings),
  )
}

const normalizedSheetMergedCells = computed(() => getNormalizedSheetMergedCells())

const sheetMergeCells = computed(() => {
  return getRenderableMergedCells()
})

const sheetHotMergeCells = computed(() => (
  rowMarkerColumnCount.value > 0
    ? sheetMergeCells.value.map((cell) => ({ ...cell, col: cell.col + rowMarkerColumnCount.value }))
    : sheetMergeCells.value
))

const shouldUseEnhancedSheetRenderSettings = computed(() => sheetRenderPhase.value !== 'core')

const sheetHotRenderMergeCells = computed(() => {
  if (!shouldUseEnhancedSheetRenderSettings.value) {
    return false
  }
  return sheetHotMergeCells.value.length ? sheetHotMergeCells.value : false
})

const sheetHotRenderManualColumnResize = computed(() => (
  shouldUseEnhancedSheetRenderSettings.value && canEditConfig.value
))

const sheetHotRenderManualColumnMove = computed(() => (
  shouldUseEnhancedSheetRenderSettings.value && canEditConfig.value
))

const sheetHotRenderManualRowResize = computed(() => shouldUseEnhancedSheetRenderSettings.value)

const sheetHotRenderManualRowMove = computed(() => (
  shouldUseEnhancedSheetRenderSettings.value && canEditData.value
))

const sheetHotRenderReadOnly = computed(() => !shouldUseEnhancedSheetRenderSettings.value)

const sheetHotRenderCellMetaResolver = computed(() => (
  shouldUseEnhancedSheetRenderSettings.value ? resolveCellMeta : resolveCoreCellMeta
))

const sheetHotRenderRowHeightResolver = computed(() => (
  shouldUseEnhancedSheetRenderSettings.value ? resolveRowHeight : resolveCoreRowHeight
))

const sheetHotRenderAfterRenderer = computed(() => (
  shouldUseEnhancedSheetRenderSettings.value ? handleAfterRenderer : handleCoreAfterRenderer
))

function getDocumentGridRowIndex(gridRowIndex: number) {
  if (gridRowIndex < sheetHeaderRowCount.value) {
    return gridRowIndex
  }
  return sheetHeaderRowCount.value + getDocumentRowIndex(getDataRowIndex(gridRowIndex))
}

function getCurrentGridRowIndexFromDocumentRow(documentGridRow: number) {
  if (documentGridRow < sheetHeaderRowCount.value) {
    return documentGridRow
  }
  const dataRow = documentGridRow - sheetHeaderRowCount.value
  if (pageRowIndexes.value !== null) {
    const pageLocalRow = pageRowIndexes.value.indexOf(dataRow)
    return pageLocalRow >= 0 ? sheetHeaderRowCount.value + pageLocalRow : -1
  }
  const pageLocalRow = dataRow - (effectivePaginationEnabled.value ? pageRowOffset.value : 0)
  return pageLocalRow >= 0 && pageLocalRow < rows.value.length
    ? sheetHeaderRowCount.value + pageLocalRow
    : -1
}

function getLocalDataRowIndexFromDocumentDataIndex(documentDataIndex: number) {
  if (documentDataIndex < 0) {
    return -1
  }
  if (pageRowIndexes.value !== null) {
    return pageRowIndexes.value.indexOf(documentDataIndex)
  }
  const localIndex = documentDataIndex - (effectivePaginationEnabled.value ? pageRowOffset.value : 0)
  return localIndex >= 0 && localIndex < rows.value.length ? localIndex : -1
}

function getDocumentRowEntityId(documentRow: number) {
  if (documentRow < 0) {
    return ''
  }
  if (documentRow < sheetHeaderRowCount.value) {
    return headerRowEntityIds.value[documentRow] ?? ''
  }

  const localDataIndex = getLocalDataRowIndexFromDocumentDataIndex(documentRow - sheetHeaderRowCount.value)
  return localDataIndex >= 0 ? dataRowEntityIds.value[localDataIndex] ?? '' : ''
}

function ensureDocumentRowEntityId(documentRow: number) {
  const existingId = getDocumentRowEntityId(documentRow)
  if (existingId || documentRow < sheetHeaderRowCount.value) {
    return existingId
  }

  const localDataIndex = getLocalDataRowIndexFromDocumentDataIndex(documentRow - sheetHeaderRowCount.value)
  if (localDataIndex < 0 || localDataIndex >= rows.value.length) {
    return ''
  }

  const rowId = createSheetEntityId('row')
  const nextIds = [...dataRowEntityIds.value]
  nextIds[localDataIndex] = rowId
  dataRowEntityIds.value = nextIds
  return rowId
}

function getColumnEntityId(columnIndex: number) {
  return columnEntityIds.value[columnIndex] ?? ''
}

function getEntityCellAt(documentRow: number, columnIndex: number) {
  const rowId = getDocumentRowEntityId(documentRow)
  const columnId = getColumnEntityId(columnIndex)
  return rowId && columnId ? entityCells.value[rowId]?.[columnId] ?? null : null
}

function updateEntityCellEntry(
  documentRow: number,
  columnIndex: number,
  updater: (entry: SheetEntityCell) => SheetEntityCell | null,
) {
  const rowId = getDocumentRowEntityId(documentRow)
  const columnId = getColumnEntityId(columnIndex)
  if (!rowId || !columnId) {
    return
  }

  const nextCells: SheetEntityCellMap = { ...entityCells.value }
  const nextRowCells: Record<string, SheetEntityCell> = { ...(nextCells[rowId] ?? {}) }
  const nextEntry = normalizeEntityCellEntry(updater({ ...(nextRowCells[columnId] ?? {}) }))
  if (nextEntry) {
    nextRowCells[columnId] = nextEntry
  } else {
    delete nextRowCells[columnId]
  }

  if (Object.keys(nextRowCells).length) {
    nextCells[rowId] = nextRowCells
  } else {
    delete nextCells[rowId]
  }
  entityCells.value = nextCells
}

function setEntityCellRawValue(documentRow: number, columnIndex: number, value: string) {
  updateEntityCellEntry(documentRow, columnIndex, (entry) => {
    const nextEntry = { ...entry }
    const normalizedValue = normalizeCellValue(value)
    if (normalizedValue) {
      nextEntry.value = normalizedValue
    } else {
      delete nextEntry.value
    }
    return nextEntry
  })
}

function getHeaderEntityRowsForSnapshot(headerRows: SheetRow[]) {
  const used = new Set<string>()
  const sourceIds = [...headerRowEntityIds.value]
  const nextIds = headerRows.map((row, rowIndex) => (
    ensureUniqueSheetEntityId(
      normalizeSheetEntityId(sourceIds[rowIndex])
        || createFallbackSheetEntityId(
          getSheetEntityRowKind(rowIndex, columnHeaderLevel.value, headerRows.length),
          rowIndex,
          row.join('\u001f'),
        ),
      used,
      getSheetEntityRowKind(rowIndex, columnHeaderLevel.value, headerRows.length),
    )
  ))
  headerRowEntityIds.value = nextIds
  return nextIds.map((id, rowIndex) => {
    const row: SheetEntityRow = {
      id,
      kind: getSheetEntityRowKind(rowIndex, columnHeaderLevel.value, headerRows.length),
    }
    if (rowIndex === columnNoteHeaderLevel.value && columnNoteDisplayMode.value !== 'row') {
      row.hidden = true
    }
    return row
  })
}

function getColumnEntitiesForSnapshot(headers: string[]) {
  const used = new Set<string>()
  const sourceIds = [...columnEntityIds.value]
  const nextIds = headers.map((header, columnIndex) => (
    ensureUniqueSheetEntityId(
      normalizeSheetEntityId(sourceIds[columnIndex])
        || createFallbackSheetEntityId('col', columnIndex, header),
      used,
      'col',
    )
  ))
  columnEntityIds.value = nextIds
  return headers.map((header, index) => ({
    id: nextIds[index],
    header,
  }))
}

function getDataEntityRowsForSnapshot(normalizedRows: SheetRow[]) {
  const used = new Set(headerRowEntityIds.value)
  const sourceIds = [...dataRowEntityIds.value]
  const nextIds = normalizedRows.map((row, rowIndex) => (
    ensureUniqueSheetEntityId(
      normalizeSheetEntityId(sourceIds[rowIndex])
        || createFallbackSheetEntityId('row', getDocumentRowIndex(rowIndex), row.join('\u001f')),
      used,
      'row',
    )
  ))
  dataRowEntityIds.value = nextIds
  return nextIds.map((id) => ({ id, kind: 'data' as const }))
}

function buildLegacyCellMetaFromEntitySnapshot(
  entityRows: SheetEntityRow[],
  entityColumns: SheetEntityColumn[],
  cells: SheetEntityCellMap,
  sourceMeta: SheetCellMetaMap,
  getDocumentRow: (entityRowIndex: number) => number,
) {
  const nextMeta: SheetCellMetaMap = { ...normalizeCellMetaMap(sourceMeta, entityColumns.length) }
  entityRows.forEach((row, rowIndex) => {
    entityColumns.forEach((column, columnIndex) => {
      const key = createCellMetaKey(getDocumentRow(rowIndex), columnIndex)
      const meta = getEntityCellMeta(cells[row.id]?.[column.id])
      if (meta) {
        nextMeta[key] = meta
      } else {
        delete nextMeta[key]
      }
    })
  })
  return normalizeCellMetaMap(nextMeta, entityColumns.length)
}

function buildRowsWithInlineLinks(
  normalizedRows: SheetRow[],
  entityRows: SheetEntityRow[],
  entityColumns: SheetEntityColumn[],
  cells: SheetEntityCellMap,
  headerRowCount: number,
): SheetStoredRow[] {
  return normalizedRows.map((row, dataRowIndex) => {
    const entityRow = entityRows[headerRowCount + dataRowIndex]
    if (!entityRow) {
      return row
    }

    let changed = false
    const nextRow = row.map((value, columnIndex): SheetStoredCell => {
      const entityColumn = entityColumns[columnIndex]
      const link = entityColumn ? cells[entityRow.id]?.[entityColumn.id]?.link : null
      if (!link) {
        return value
      }
      changed = true
      return { value, link }
    })
    return changed ? nextRow : row
  })
}

function buildGridRowsWithInlineLinks(
  normalizedRows: SheetRow[],
  entityRows: SheetEntityRow[],
  entityColumns: SheetEntityColumn[],
  cells: SheetEntityCellMap,
): SheetStoredRow[] {
  return normalizedRows.map((row, rowIndex) => {
    const entityRow = entityRows[rowIndex]
    if (!entityRow) {
      return row
    }

    let changed = false
    const nextRow = row.map((value, columnIndex): SheetStoredCell => {
      const entityColumn = entityColumns[columnIndex]
      const link = entityColumn ? cells[entityRow.id]?.[entityColumn.id]?.link : null
      if (!link) {
        return value
      }
      changed = true
      return { value, link }
    })
    return changed ? nextRow : row
  })
}

function buildCurrentEntitySnapshot(headers: string[], normalizedRows: SheetRow[]) {
  const headerRows = sheetGridRows.value
    .slice(0, sheetHeaderRowCount.value)
    .map((row) => normalizeRow(row, headers))
  const entityColumns = getColumnEntitiesForSnapshot(headers)
  const headerEntityRows = getHeaderEntityRowsForSnapshot(headerRows)
  const dataEntityRows = getDataEntityRowsForSnapshot(normalizedRows)
  const entityRows = [...headerEntityRows, ...dataEntityRows]
  const documentRows = [...headerRows, ...normalizedRows]
  const getDocumentRow = (entityRowIndex: number) => (
    entityRowIndex < headerRows.length
      ? entityRowIndex
      : headerRows.length + getDocumentRowIndex(entityRowIndex - headerRows.length)
  )
  const nextCells: SheetEntityCellMap = {}

  entityRows.forEach((row, rowIndex) => {
    const sourceRowCells = entityCells.value[row.id] ?? {}
    const nextRowCells: Record<string, SheetEntityCell> = {}
    entityColumns.forEach((column, columnIndex) => {
      const existingCell = sourceRowCells[column.id]
      const existingMeta = getEntityCellMeta(existingCell)
      const legacyMeta = cellMeta.value[createCellMetaKey(getDocumentRow(rowIndex), columnIndex)] ?? null
      const cell = extractEntityCellForSave(
        documentRows[rowIndex]?.[columnIndex] ?? '',
        mergeCellMetaEntries(legacyMeta, existingMeta),
      )
      if (cell) {
        nextRowCells[column.id] = cell
      }
    })
    if (Object.keys(nextRowCells).length) {
      nextCells[row.id] = nextRowCells
    }
  })

  entityCells.value = nextCells
  return {
    entity_columns: entityColumns,
    entity_rows: entityRows,
    entity_cells: nextCells,
    cell_meta: buildLegacyCellMetaFromEntitySnapshot(entityRows, entityColumns, nextCells, cellMeta.value, getDocumentRow),
    rows: buildRowsWithInlineLinks(normalizedRows, entityRows, entityColumns, nextCells, headerRows.length),
  }
}

function getRenderableMergedCells() {
  const normalized = normalizedSheetMergedCells.value

  const rendered: SheetMergedCell[] = []
  const seen = new Set<string>()
  normalized.forEach((cell) => {
    const isHeaderMerge = cell.row < sheetHeaderRowCount.value
    if (isHeaderMerge) {
      if (cell.row + cell.rowspan > sheetHeaderRowCount.value) {
        return
      }
      const key = `${cell.row}:${cell.col}`
      if (!seen.has(key)) {
        seen.add(key)
        rendered.push(cell)
      }
      return
    }

    const row = getCurrentGridRowIndexFromDocumentRow(cell.row)
    if (row < sheetHeaderRowCount.value) {
      return
    }
    if (cell.rowspan > 1) {
      const allRowsVisible = Array.from({ length: cell.rowspan }, (_, offset) => (
        getCurrentGridRowIndexFromDocumentRow(cell.row + offset)
      )).every((gridRow, index) => gridRow === row + index)
      if (!allRowsVisible) {
        return
      }
    }
    const key = `${row}:${cell.col}`
    if (!seen.has(key)) {
      seen.add(key)
      rendered.push({ ...cell, row })
    }
  })
  return rendered
}

function getNormalizedSheetMergedCells() {
  return normalizeMergedCells(
    [
      ...getHeaderGroupMergeCells(normalizedHeaderGroups.value),
      ...mergedCells.value,
    ],
    Math.max(sheetHeaderRowCount.value + totalRowCount.value, sheetGridRows.value.length),
    columnHeaders.value.length,
  )
}

function findMergedCellAtDocumentCell(documentRow: number, columnIndex: number) {
  return normalizedSheetMergedCells.value.find((cell) => (
    documentRow >= cell.row
    && documentRow < cell.row + cell.rowspan
    && columnIndex >= cell.col
    && columnIndex < cell.col + cell.colspan
  )) ?? null
}

function findMergedCellAtGridCell(gridRowIndex: number, columnIndex: number) {
  const documentRow = getDocumentGridRowIndex(gridRowIndex)
  return findMergedCellAtDocumentCell(documentRow, columnIndex)
}

function getMergeAnchorForGridCell(gridRowIndex: number, columnIndex: number) {
  const merge = findMergedCellAtGridCell(gridRowIndex, columnIndex)
  if (!merge) {
    return { row: gridRowIndex, column: columnIndex, documentRow: getDocumentGridRowIndex(gridRowIndex) }
  }
  const row = getCurrentGridRowIndexFromDocumentRow(merge.row)
  return {
    row: row >= 0 ? row : gridRowIndex,
    column: merge.col,
    documentRow: merge.row,
  }
}

function getMergeAnchorForDocumentCell(documentRow: number, columnIndex: number) {
  const merge = findMergedCellAtDocumentCell(documentRow, columnIndex)
  if (!merge) {
    return {
      row: getCurrentGridRowIndexFromDocumentRow(documentRow),
      column: columnIndex,
      documentRow,
    }
  }
  return {
    row: getCurrentGridRowIndexFromDocumentRow(merge.row),
    column: merge.col,
    documentRow: merge.row,
  }
}

function normalizeSheetCellToMergeAnchor(cell: SelectedSheetCell): SelectedSheetCell {
  const anchor = getMergeAnchorForDocumentCell(cell.documentRow, cell.column)
  return {
    row: anchor.row >= 0 ? anchor.row : cell.row,
    column: anchor.column,
    documentRow: anchor.documentRow,
  }
}

function normalizeSheetCellsToMergeAnchors(cells: SelectedSheetCell[]) {
  const normalized: SelectedSheetCell[] = []
  const seen = new Set<string>()
  cells.forEach((cell) => {
    const anchor = normalizeSheetCellToMergeAnchor(cell)
    const key = createCellMetaKey(anchor.documentRow, anchor.column)
    if (seen.has(key)) {
      return
    }
    seen.add(key)
    normalized.push(anchor)
  })
  return normalized
}

function getGridCellRawValue(gridRowIndex: number, columnIndex: number) {
  return normalizeCellValue(sheetGridRows.value[gridRowIndex]?.[columnIndex] ?? '')
}

function getLiveGridCellRawValue(gridRowIndex: number, columnIndex: number) {
  const hot = getHotInstance()
  if (!hot || gridRowIndex < 0 || columnIndex < 0) {
    return ''
  }

  return normalizeCellValue(hot.getSourceDataAtCell?.(gridRowIndex, toHotColumnIndex(columnIndex)) ?? '')
}

function getGridCellRenderSourceValue(gridRowIndex: number, columnIndex: number) {
  const rawValue = getGridCellRawValue(gridRowIndex, columnIndex)
  if (rawValue || gridRowIndex >= columnHeaderLevel.value) {
    return rawValue
  }

  const merge = findMergedCellAtGridCell(gridRowIndex, columnIndex)
  if (!merge || merge.row >= columnHeaderLevel.value) {
    return rawValue
  }
  return inferBlankHeaderMergeLabel(sheetGridRows.value, columnHeaders.value, merge, columnHeaderLevel.value)
}

const nestedHeaderStyleRows = computed<(SheetHeaderCellStyle | null)[][]>(() => {
  const rows: (SheetHeaderCellStyle | null)[][] = []
  const themeCells = getTopHeaderThemeCells(normalizedHeaderGroups.value, columnHeaders.value)
  const depth = normalizedHeaderGroups.value.length + 1
  const useAutoTheme = normalizedHeaderGroups.value.length > 0

  normalizedHeaderGroups.value.forEach((row, level) => {
    rows.push(resolveHeaderStyleRow(
      expandHeaderGroupStyles(row, columnHeaders.value.length),
      themeCells,
      level,
      depth,
      useAutoTheme,
    ))
  })

  const fieldHeaderStyleRow = resolveHeaderStyleRow(
    columnHeaders.value.map((header) => getColumnHeaderStyle(columnConfigs.value[header])),
    themeCells,
    normalizedHeaderGroups.value.length,
    depth,
    useAutoTheme,
  )
  rows.push(resolveFieldHeaderStyleRow(fieldHeaderStyleRow, rows))
  return rows
})

const sheetRowHeaders = computed<false | ((index: number) => string)>(() => (
  sheetViewSettings.value.show_row_numbers ? getSheetRowHeaderLabel : false
))
const runtimeSheetHeightMode = computed(() => normalizeSheetHeightMode(
  props.runtimeHeightMode,
  sheetViewSettings.value.height_mode,
))
const isContentHeightMode = computed(() => runtimeSheetHeightMode.value === 'content')

function findColumnIndexByBinding(binding: { header: string, fallbackIndex: number }) {
  const headerIndex = columnHeaders.value.findIndex((header) => normalizeCellValue(header).trim() === binding.header)
  if (headerIndex >= 0) {
    return headerIndex
  }
  return binding.fallbackIndex >= 0 && binding.fallbackIndex < columnHeaders.value.length
    ? binding.fallbackIndex
    : -1
}

function isRegistrationStandardUserIdHeaderColumn(column: number, headerLevel: number) {
  if (headerLevel !== normalizedHeaderGroups.value.length) {
    return false
  }
  const header = normalizeCellValue(columnHeaders.value[column] ?? '').trim()
  if (!REGISTRATION_STANDARD_USER_ID_HEADERS.has(header)) {
    return false
  }
  const headers = new Set(columnHeaders.value.map((item) => normalizeCellValue(item).trim()))
  return headers.has('匹配得分') && headers.has('参考信息')
}

const attendanceCompletedColumnIndex = computed(() => findColumnIndexByBinding(ATTENDANCE_FIELD_BINDINGS.completedDate))

const sheetGridHeight = computed(() => {
  if (isContentHeightMode.value || sheetViewportHeight.value === 'auto') {
    return 'auto'
  }
  const maxGridHeight = Math.floor(Number(props.runtimeMaxGridHeight))
  const constrainedHeight = Number.isFinite(maxGridHeight) && maxGridHeight > 0
    ? Math.min(sheetViewportHeight.value, maxGridHeight)
    : sheetViewportHeight.value
  return Math.max(constrainedHeight, 80)
})

let suppressPersistence = false
let saveTimer: ReturnType<typeof setTimeout> | null = null
let sheetFilterReloadTimer: ReturnType<typeof setTimeout> | null = null
let pendingSheetFilterReloadKey = ''
let activeSheetFilterReloadKey = ''
let completedSheetFilterReloadKey = ''
let failedSheetFilterReloadKey = ''
let changeSerial = 0
let lastQueuedSerial = 0
let savedChangeSerial = 0
let saveInFlight = false
let saveInFlightPromise: Promise<void> | null = null
let sheetRemoteConflictActive = false
let cellPatchQueue: Promise<void> = Promise.resolve()
let cellPatchInFlight = false
let documentSaveAfterCellPatches = false
let suppressNextRemoteSaveWatcher = false
let suppressNextFormulaDisplayStructureWatcher = false
let loadedSheetContentIdentity = ''
let hotInitialDataLoadedContentIdentity = ''
let hotInitialDataLoadedInstance: Handsontable | null = null
let hotRuntimeHiddenRowsContentIdentity = ''
let hotRuntimeHiddenRowsSignature = ''
let sheetResourceSocket: WebSocket | null = null
let sheetResourceReconnectTimer: ReturnType<typeof setTimeout> | null = null
let sheetResourceReconnectAttempt = 0
let sheetResourceSocketCloseRequested = false
let sheetLayoutObserver: ResizeObserver | null = null
let pendingSheetViewportHeightUpdate: Promise<void> | null = null
let pendingSheetViewportHeightUpdateReasons = new Set<string>()
let editingHeaderInputEl: HTMLInputElement | null = null
let formulaEngineImportPromise: Promise<FormulaEngineClass | null> | null = null
let sheetFormulaPluginRegistered = false
const FORMULA_ENGINE_INITIAL_PRELOAD_BUDGET_MS = 45
let columnMarkerSelectionAnchor: number | null = null
let userMatchRunPollTimer: ReturnType<typeof setTimeout> | null = null
let initialSheetActionStatusRefreshTimer: ReturnType<typeof setTimeout> | null = null

function shouldGateHotMountForViewportHeight() {
  return !isContentHeightMode.value
}

function beginSheetHotViewportMountGate() {
  sheetHotViewportMountPending.value = shouldGateHotMountForViewportHeight()
}

function clearSheetHotViewportMountGate() {
  sheetHotViewportMountPending.value = false
}

function markSheetContentReadyForHotMount() {
  beginSheetHotViewportMountGate()
  sheetContentReady.value = true
}

function markSheetContentNotReady() {
  clearSheetHotViewportMountGate()
  sheetContentReady.value = false
}
let lastNotifiedUserMatchRunId = ''
let lastNotifiedUserMatchRunStatus = ''
let clockinLinkDetectionRunPollTimer: ReturnType<typeof setTimeout> | null = null
let lastNotifiedClockinLinkDetectionRunId = ''
let lastNotifiedClockinLinkDetectionRunStatus = ''
let pendingColumnInsertionTemplate: ColumnInsertionTemplate | null = null
let pendingRowInsertionTemplate: RowInsertionTemplate | null = null
let cutRowBounds: { start: number; end: number } | null = null
let contextMenuRowInsertAmount = 1
let contextMenuColumnInsertAmount = 1
let suppressLocalHistory = false

const localHistory = createSheetEditHistory({
  limit: LOCAL_UNDO_STACK_LIMIT,
  capture: buildLocalHistorySnapshot,
  restore: restoreLocalHistorySnapshot,
  getNativeHistory: getUndoRedoPlugin,
})

const ROW_INSERT_AMOUNT_MIN = 1
const ROW_INSERT_AMOUNT_MAX = 1000
const COLUMN_INSERT_AMOUNT_MIN = 1
const COLUMN_INSERT_AMOUNT_MAX = 1000

function normalizeRowInsertAmount(value: unknown) {
  const numeric = Math.floor(Number(value))
  if (!Number.isFinite(numeric)) {
    return ROW_INSERT_AMOUNT_MIN
  }
  return Math.min(Math.max(numeric, ROW_INSERT_AMOUNT_MIN), ROW_INSERT_AMOUNT_MAX)
}

function normalizeColumnInsertAmount(value: unknown) {
  const numeric = Math.floor(Number(value))
  if (!Number.isFinite(numeric)) {
    return COLUMN_INSERT_AMOUNT_MIN
  }
  return Math.min(Math.max(numeric, COLUMN_INSERT_AMOUNT_MIN), COLUMN_INSERT_AMOUNT_MAX)
}

function canUseBrowserLocalStorage() {
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined'
}

function stopInsertMenuEvent(event: Event) {
  event.stopPropagation()
}

function commitRowInsertAmountInput(input: HTMLInputElement) {
  const amount = normalizeRowInsertAmount(input.value)
  contextMenuRowInsertAmount = amount
  input.value = String(amount)
  return amount
}

function executeContextMenuRowInsertion(side: 'above' | 'below', input?: HTMLInputElement) {
  const amount = input
    ? commitRowInsertAmountInput(input)
    : normalizeRowInsertAmount(contextMenuRowInsertAmount)
  contextMenuRowInsertAmount = amount
  getContextMenuPlugin()?.close?.()
  insertRowFromSelection(side, amount)
}

function commitColumnInsertAmountInput(input: HTMLInputElement) {
  const amount = normalizeColumnInsertAmount(input.value)
  contextMenuColumnInsertAmount = amount
  input.value = String(amount)
  return amount
}

function executeContextMenuColumnInsertion(side: 'left' | 'right', input?: HTMLInputElement) {
  const amount = input
    ? commitColumnInsertAmountInput(input)
    : normalizeColumnInsertAmount(contextMenuColumnInsertAmount)
  contextMenuColumnInsertAmount = amount
  getContextMenuPlugin()?.close?.()
  insertColumnFromSelection(side, amount)
}

function createRowInsertMenuRenderer() {
  return (
    _hot: Handsontable,
    _wrapper: HTMLElement,
    _row: number,
    _col: number,
    _prop: number | string,
    _itemValue: string,
  ) => {
    const root = document.createElement('div')
    root.className = 'note-sheet-insert-menu note-sheet-insert-menu--submenu'
    root.addEventListener('mousedown', stopInsertMenuEvent)
    root.addEventListener('mouseup', stopInsertMenuEvent)
    root.addEventListener('click', stopInsertMenuEvent)
    root.addEventListener('dblclick', stopInsertMenuEvent)

    const label = document.createElement('button')
    label.className = 'note-sheet-insert-menu-action'
    label.type = 'button'
    label.textContent = '添加行'

    const input = document.createElement('input')
    input.className = 'note-sheet-insert-menu-input'
    input.type = 'number'
    input.min = String(ROW_INSERT_AMOUNT_MIN)
    input.max = String(ROW_INSERT_AMOUNT_MAX)
    input.step = '1'
    input.value = String(contextMenuRowInsertAmount)
    input.inputMode = 'numeric'
    input.ariaLabel = `${label.textContent}数量`
    input.addEventListener('input', () => {
      const rawValue = Number(input.value)
      if (Number.isFinite(rawValue)) {
        contextMenuRowInsertAmount = normalizeRowInsertAmount(rawValue)
      }
    })
    input.addEventListener('change', () => {
      commitRowInsertAmountInput(input)
    })
    input.addEventListener('keydown', (event) => {
      event.stopPropagation()
      if (event.key === 'Enter') {
        event.preventDefault()
        executeContextMenuRowInsertion('above', input)
      }
    })
    label.addEventListener('click', (event) => {
      event.preventDefault()
      event.stopPropagation()
      executeContextMenuRowInsertion('above', input)
    })

    root.append(label, input)
    return root
  }
}

function createColumnInsertMenuRenderer() {
  return (
    _hot: Handsontable,
    _wrapper: HTMLElement,
    _row: number,
    _col: number,
    _prop: number | string,
    _itemValue: string,
  ) => {
    const root = document.createElement('div')
    root.className = 'note-sheet-insert-menu note-sheet-insert-menu--submenu'
    root.addEventListener('mousedown', stopInsertMenuEvent)
    root.addEventListener('mouseup', stopInsertMenuEvent)
    root.addEventListener('click', stopInsertMenuEvent)
    root.addEventListener('dblclick', stopInsertMenuEvent)

    const label = document.createElement('button')
    label.className = 'note-sheet-insert-menu-action'
    label.type = 'button'
    label.textContent = '插入列'

    const input = document.createElement('input')
    input.className = 'note-sheet-insert-menu-input'
    input.type = 'number'
    input.min = String(COLUMN_INSERT_AMOUNT_MIN)
    input.max = String(COLUMN_INSERT_AMOUNT_MAX)
    input.step = '1'
    input.value = String(contextMenuColumnInsertAmount)
    input.inputMode = 'numeric'
    input.ariaLabel = `${label.textContent}数量`
    input.addEventListener('input', () => {
      const rawValue = Number(input.value)
      if (Number.isFinite(rawValue)) {
        contextMenuColumnInsertAmount = normalizeColumnInsertAmount(rawValue)
      }
    })
    input.addEventListener('change', () => {
      commitColumnInsertAmountInput(input)
    })
    input.addEventListener('keydown', (event) => {
      event.stopPropagation()
      if (event.key === 'Enter') {
        event.preventDefault()
        executeContextMenuColumnInsertion('left', input)
      }
    })
    label.addEventListener('click', (event) => {
      event.preventDefault()
      event.stopPropagation()
      executeContextMenuColumnInsertion('left', input)
    })

    root.append(label, input)
    return root
  }
}

const contextMenu = {
  items: {
    row_detail: {
      name: '单独显示此条',
      hidden: () => !canOpenSelectedRowDetailDialog(),
      callback: () => {
        openSelectedRowDetailDialog()
      },
    },
    check_refunded_amounts: {
      name: () => (attendanceRefundedCheckRunning.value ? '检查已返款中...' : '检查已返款'),
      hidden: () => getSelectedAttendanceRefundedColumnIndex() == null,
      disabled: () => !canCheckAttendanceRefundedAmountsFromSelection(),
      callback: () => {
        void checkSelectedAttendanceRefundedAmounts()
      },
    },
    hsep_row_detail: {
      name: '---------',
      hidden: () => !((canOpenSelectedRowDetailDialog() && canEditData.value) || getSelectedAttendanceRefundedColumnIndex() != null),
    },
    row_insert: {
      name: '添加行',
      isCommand: false,
      hidden: () => !shouldShowRowActions() || !canEditData.value,
      renderer: createRowInsertMenuRenderer(),
      submenu: {
        items: [
          {
            key: 'row_insert:above',
            name: '上方添加行',
            callback: () => {
              executeContextMenuRowInsertion('above')
            },
          },
          {
            key: 'row_insert:below',
            name: '下方添加行',
            callback: () => {
              executeContextMenuRowInsertion('below')
            },
          },
        ],
      },
    },
    cut_row: {
      name: '剪切行',
      hidden: () => !shouldShowCutRowAction() || !canEditData.value,
      callback: () => {
        cutSelectedRows()
      },
    },
    paste_cut_row_above: {
      name: '在上方插入剪切行',
      hidden: () => !shouldShowPasteCutRowAction() || !canEditData.value,
      callback: () => {
        pasteCutRowsFromSelection('above')
      },
    },
    paste_cut_row_below: {
      name: '在下方插入剪切行',
      hidden: () => !shouldShowPasteCutRowAction() || !canEditData.value,
      callback: () => {
        pasteCutRowsFromSelection('below')
      },
    },
    hsep1: {
      name: '---------',
      hidden: () => !(
        shouldShowRowActions()
        && canEditData.value
        && shouldShowColumnActions()
        && canEditConfig.value
      ),
    },
    column_insert: {
      name: '插入列',
      isCommand: false,
      hidden: () => !shouldShowColumnActions() || !canEditConfig.value,
      renderer: createColumnInsertMenuRenderer(),
      submenu: {
        items: [
          {
            key: 'column_insert:left',
            name: '左方插入列',
            callback: () => {
              executeContextMenuColumnInsertion('left')
            },
          },
          {
            key: 'column_insert:right',
            name: '右方插入列',
            callback: () => {
              executeContextMenuColumnInsertion('right')
            },
          },
        ],
      },
    },
    column_sort: {
      name: '排序',
      hidden: () => !hasSingleColumnHeaderSelection(),
      callback: () => {
        void handleSelectedColumnSort('asc')
      },
      submenu: {
        items: [
          {
            key: 'column_sort:asc',
            name: '升序',
            callback: () => {
              void handleSelectedColumnSort('asc')
            },
          },
          {
            key: 'column_sort:desc',
            name: '降序',
            callback: () => {
              void handleSelectedColumnSort('desc')
            },
          },
        ],
      },
    },
    column_settings: {
      name: '设置字段',
      hidden: () => !hasColumnSettingsContextSelection() || !canEditConfig.value,
      callback: () => {
        openSelectedColumnSettings()
      },
    },
    hide_column: {
      name: '隐藏字段',
      hidden: () => !shouldShowHideColumnAction() || !canEditConfig.value,
      callback: () => {
        hideSelectedColumns()
      },
    },
    show_column: {
      name: '显示字段',
      hidden: () => !shouldShowShowColumnAction() || !canEditConfig.value,
      callback: () => {
        showHiddenColumnsFromSelection()
      },
    },
    remove_col: {
      name: '删除列',
      hidden: () => !shouldShowRemoveColumnAction() || !canEditConfig.value,
      callback: () => {
        removeSelectedColumns()
      },
    },
    remove_row: {
      name: '删除行',
      hidden: () => !shouldShowRemoveRowAction() || !canEditData.value,
      callback: () => {
        removeSelectedRows()
      },
    },
    hsep_registration_user_id_detection: {
      name: '---------',
      hidden: () => !canDetectRegistrationUserIdFromSelection() || !canRunSheetActions.value || !canEditData.value,
    },
    detect_registration_user_id: {
      name: '检测用户ID',
      hidden: () => !canDetectRegistrationUserIdFromSelection() || !canRunSheetActions.value || !canEditData.value,
      disabled: () => workspaceLoading.value,
      callback: () => {
        void handleDetectRegistrationUserIdFromSelection()
      },
    },
    hsep_mobile_text_clipboard: {
      name: '---------',
      hidden: () => !shouldShowMobileTextClipboardContextMenuGroup(),
    },
    mobile_text_clipboard: {
      name: '文本',
      hidden: () => !shouldShowMobileTextClipboardContextMenuGroup(),
      submenu: {
        items: [
          {
            key: 'mobile_text_clipboard:copy',
            name: '复制',
            hidden: () => !hasSheetCellSelection(),
            callback: () => {
              copySelectedTextFromMobileMenu()
            },
          },
          {
            key: 'mobile_text_clipboard:paste',
            name: '粘贴',
            hidden: () => !hasSheetCellSelection(),
            disabled: () => !canPasteTextFromMobileMenu(),
            callback: () => {
              void pasteTextFromMobileMenu()
            },
          },
        ],
      },
    },
    hsep_sheet_advanced: {
      name: '---------',
      hidden: () => !canEditConfig.value,
    },
    sheet_advanced: {
      name: '高级功能',
      hidden: () => !canEditConfig.value,
      submenu: {
        items: [
          {
            key: 'sheet_advanced:freeze_pane',
            name: '在此处冻结窗口',
            hidden: () => !canFreezePaneAtSelection(),
            callback: () => {
              freezePanesAtSelectedCell()
            },
          },
          {
            key: 'sheet_advanced:unfreeze_pane',
            name: '取消冻结窗口',
            hidden: () => !canUnfreezePanesFromSelection(),
            callback: () => {
              unfreezePanes()
            },
          },
          {
            key: 'sheet_advanced:hide_empty_columns',
            name: '隐藏空列',
            callback: () => {
              hideEmptyColumns()
            },
          },
          {
            key: 'sheet_advanced:detect_option_filters',
            name: '检测并设置选项筛选',
            callback: () => {
              detectAndSetOptionFilters()
            },
          },
        ],
      },
    },
    hsep_attendance_wjx_ai_precheck: {
      name: '---------',
      hidden: () => !canRunAttendanceWjxAiPrecheckFromSelection() || !canRunSheetActions.value,
    },
    attendance_wjx_ai_precheck: {
      name: '填写AI初判',
      hidden: () => !canRunAttendanceWjxAiPrecheckFromSelection() || !canRunSheetActions.value,
      disabled: () => workspaceLoading.value || attendanceWjxAiPrecheckRunning.value,
      callback: () => {
        void handleRunAttendanceWjxAiPrecheckFromSelection()
      },
    },
    attendance_wjx_ai_precheck_repair: {
      name: 'AI初判并尝试修复',
      hidden: () => !canRunAttendanceWjxAiPrecheckFromSelection() || !canRunSheetActions.value,
      disabled: () => workspaceLoading.value || attendanceWjxAiPrecheckRunning.value,
      callback: () => {
        void handleRunAttendanceWjxAiPrecheckFromSelection({ autoRepair: true })
      },
    },
    hsep_attendance_completion: {
      name: '---------',
      hidden: () => !canSetAttendanceCompletedFromSelection() || !canRunSheetActions.value,
    },
    set_attendance_completed: {
      name: '设置完结',
      hidden: () => !canSetAttendanceCompletedFromSelection() || !canRunSheetActions.value,
      callback: () => {
        void handleSetAttendanceCompletedFromSelection()
      },
    },
    hsep_attendance_video_revision: {
      name: '---------',
      hidden: () => !canRunAttendanceVideoRevisionFromSelection() || !canRunSheetActions.value || !canEditData.value,
    },
    revise_attendance_video: {
      name: '修订',
      hidden: () => !canRunAttendanceVideoRevisionFromSelection() || !canRunSheetActions.value || !canEditData.value,
      disabled: () => isAttendanceVideoRevisionRunning(),
      submenu: {
        items: ATTENDANCE_VIDEO_REVISION_LABELS.map((label) => ({
          key: `revise_attendance_video:${label}`,
          name: label,
          hidden: () => !canRunAttendanceVideoRevisionLabelFromSelection(label),
          disabled: () => isAttendanceVideoRevisionRunning(),
          callback: () => {
            void handleAttendanceVideoRevisionFromSelection(label)
          },
        })),
      },
    },
    hsep_attendance_course_template: {
      name: '---------',
      hidden: () => !canGenerateAttendanceCourseTemplateFromSelection() || !canRunSheetActions.value,
    },
    generate_attendance_course_template: {
      name: '生成新课模板',
      hidden: () => !canGenerateAttendanceCourseTemplateFromSelection() || !canRunSheetActions.value,
      callback: () => {
        void handleGenerateAttendanceCourseTemplateFromSelection()
      },
    },
    hsep_attendance_course_script: {
      name: '---------',
      hidden: () => !canRunSheetActions.value || (
        !canGenerateAttendanceCourseScriptFromSelection()
        && !canOrganizeAttendanceCourseScriptsFromColumn()
      ),
    },
    generate_attendance_course_script: {
      name: '生成py脚本',
      hidden: () => !canGenerateAttendanceCourseScriptFromSelection() || !canRunSheetActions.value,
      callback: () => {
        void handleGenerateAttendanceCourseScriptFromSelection()
      },
    },
    organize_attendance_course_scripts: {
      name: '整理py脚本',
      hidden: () => !canOrganizeAttendanceCourseScriptsFromColumn() || !canRunSheetActions.value,
      callback: () => {
        void handleOrganizeAttendanceCourseScriptsFromColumn()
      },
    },
    hsep_attendance_link_counts: {
      name: '---------',
      hidden: () => !canRunSheetActions.value || (
        !canUpdateAttendanceLinkCountsFromSelection('lesson_links')
        && !canUpdateAttendanceLinkCountsFromSelection('clockin_links')
      ),
    },
    update_attendance_lesson_link_counts: {
      name: '更新数据',
      hidden: () => !canUpdateAttendanceLinkCountsFromSelection('lesson_links') || !canRunSheetActions.value,
      callback: () => {
        void handleUpdateAttendanceLinkCountsFromSelection('lesson_links')
      },
    },
    update_attendance_clockin_link_counts: {
      name: '更新数据',
      hidden: () => !canUpdateAttendanceLinkCountsFromSelection('clockin_links') || !canRunSheetActions.value,
      callback: () => {
        void handleUpdateAttendanceLinkCountsFromSelection('clockin_links')
      },
    },
    hsep_attendance_course_update_data: {
      name: '---------',
      hidden: () => !canRunAttendanceCourseUpdateDataFromSelection(),
    },
    attendance_course_update_data: {
      name: 'step2,3:重新加载数据并重算应返款',
      hidden: () => !canRunAttendanceCourseUpdateDataFromSelection(),
      disabled: () => workspaceLoading.value || sheetCellActionRunning.value === SHEET_CELL_ACTION_ATTENDANCE_COURSE_UPDATE_DATA,
      callback: () => {
        void updateAttendanceCourseData()
      },
    },
    hsep_style: {
      name: '---------',
      hidden: () => !shouldShowStyleContextMenuGroup(),
    },
    cell_format: {
      name: '单元格格式',
      hidden: () => !shouldShowStyleContextMenuGroup(),
      callback: () => {
        openSelectedCellStyleDialog()
      },
      submenu: {
        items: [
          {
            key: 'cell_format:set',
            name: () => (getSelectedSheetCells().length > 1 ? '设置选区格式' : '设置'),
            hidden: () => !hasSheetCellSelection() || !canEditConfig.value,
            callback: () => {
              openSelectedCellStyleDialog()
            },
          },
          {
            key: 'cell_format:copy',
            name: '复制',
            hidden: () => !hasSingleSheetCellSelection(),
            callback: () => {
              copySelectedCellFormat()
            },
          },
          {
            key: 'cell_format:paste',
            name: () => (getSelectedSheetCells().length > 1 ? '粘贴到选区' : '粘贴'),
            hidden: () => !hasSheetCellSelection() || !canEditConfig.value || !hasCopiedCellFormat(),
            callback: () => {
              pasteCellFormatToSelectedCells()
            },
          },
          {
            key: 'cell_format:merge',
            name: '合并单元格',
            hidden: () => !hasSheetCellSelection() || !canEditConfig.value || !canMergeSelectedCells(),
            callback: () => {
              mergeSelectedCells()
            },
          },
          {
            key: 'cell_format:unmerge',
            name: '取消合并单元格',
            hidden: () => !hasSelectedMergedCell() || !canEditConfig.value,
            callback: () => {
              unmergeSelectedCells()
            },
          },
        ],
      },
    },
    hsep_link: {
      name: '---------',
      hidden: () => !shouldShowLinkContextMenuGroup(),
    },
    open_cell_link: {
      name: '打开超链接',
      hidden: () => !shouldShowLinkContextMenuGroup(),
      callback: () => {
        openSelectedCellLinkDefault()
      },
      submenu: {
        items: [
          {
            key: 'open_cell_link:set',
            name: '设置',
            hidden: () => !hasSingleLinkTargetSelection() || !canEditConfig.value,
            callback: () => {
              openSelectedCellLinkDialog()
            },
          },
          {
            key: 'open_cell_link:copy',
            name: '复制',
            hidden: () => !hasSelectedCellLink(),
            callback: () => {
              void copySelectedCellLink()
            },
          },
          {
            key: 'open_cell_link:current',
            name: '在当前域名打开',
            hidden: () => !canOpenSelectedCellLinkVariant('current'),
            callback: () => {
              openSelectedCellLinkVariant('current')
            },
          },
          {
            key: 'open_cell_link:public',
            name: '在 code4101.com 打开',
            hidden: () => !canOpenSelectedCellLinkVariant('public'),
            callback: () => {
              openSelectedCellLinkVariant('public')
            },
          },
        ],
      },
    },
  },
}

type SheetContextMenuConfig = typeof contextMenu
type SheetContextMenuItemConfig = Record<string, any>

function resolveContextMenuItemName(name: unknown, thisArg: unknown, args: unknown[]) {
  if (typeof name === 'function') {
    return String(name.apply(thisArg, args))
  }
  return String(name ?? '')
}

function isContextMenuItemHidden(item: SheetContextMenuItemConfig) {
  return typeof item.hidden === 'function' ? !!item.hidden() : !!item.hidden
}

function isContextMenuItemDisabled(item: SheetContextMenuItemConfig) {
  return typeof item.disabled === 'function' ? !!item.disabled() : !!item.disabled
}

function createTouchTreeContextMenu(baseMenu: SheetContextMenuConfig) {
  const items: SheetContextMenuItemConfig = {}
  Object.entries(baseMenu.items).forEach(([key, item]) => {
    const submenuItems = Array.isArray(item.submenu?.items) ? item.submenu.items : null
    if (!submenuItems?.length) {
      items[key] = item
      return
    }

    const hidden = () => isContextMenuItemHidden(item)
      || submenuItems.every((child: SheetContextMenuItemConfig) => isContextMenuItemHidden(child))
    if (typeof item.callback === 'function') {
      const { submenu: _submenu, ...parentItem } = item
      items[key] = {
        ...parentItem,
        hidden,
        disabled: () => isContextMenuItemDisabled(item),
      }
    } else {
      items[`${key}__group`] = {
        name: item.name,
        disabled: true,
        isCommand: false,
        hidden,
      }
    }

    submenuItems.forEach((child: SheetContextMenuItemConfig, index: number) => {
      // Handsontable treats ":" in command keys as submenu syntax. Touch fallback
      // flattens submenus, so flattened child keys must be plain top-level keys.
      const childKey = `${key}__touch_child_${index}`
      items[childKey] = {
        ...child,
        key: childKey,
        name(this: unknown, ...args: unknown[]) {
          return `\u00A0\u00A0${resolveContextMenuItemName(child.name, this, args)}`
        },
        hidden: () => isContextMenuItemHidden(item) || isContextMenuItemHidden(child),
      }
    })
  })
  return {
    ...baseMenu,
    items,
  }
}

const sheetHotRenderContextMenu = computed(() => (
  shouldUseEnhancedSheetRenderSettings.value
    ? (shouldEnableTouchContextMenuFallback() ? createTouchTreeContextMenu(contextMenu) : contextMenu)
    : false
))

function getCurrentSheetHotRenderSettings() {
  return {
    mergeCells: sheetHotRenderMergeCells.value,
    manualColumnResize: sheetHotRenderManualColumnResize.value,
    manualColumnMove: sheetHotRenderManualColumnMove.value,
    manualRowResize: sheetHotRenderManualRowResize.value,
    manualRowMove: sheetHotRenderManualRowMove.value,
    readOnly: sheetHotRenderReadOnly.value,
    contextMenu: sheetHotRenderContextMenu.value,
    cells: sheetHotRenderCellMetaResolver.value,
    rowHeights: sheetHotRenderRowHeightResolver.value,
    afterRenderer: sheetHotRenderAfterRenderer.value,
  }
}

function clearHotMergeCellsPlugin(hot: Handsontable | null | undefined) {
  if (!hot) {
    return
  }
  try {
    const plugin = (hot as unknown as { getPlugin?: (name: string) => unknown }).getPlugin?.('mergeCells') as SheetHotMergeCellsPlugin | undefined
    if (!plugin?.mergedCellsCollection?.clear) {
      return
    }
    plugin.clearCollections?.()
  } catch (error) {
    console.warn('Failed to clear sheet merged cells plugin state:', error)
  }
}

function shouldClearHotMergeCellsBeforeSettings(settings: Record<string, unknown>) {
  if (!Object.prototype.hasOwnProperty.call(settings, 'mergeCells')) {
    return false
  }
  const mergeCellsSetting = settings.mergeCells
  return mergeCellsSetting === false || (Array.isArray(mergeCellsSetting) && mergeCellsSetting.length === 0)
}

function updateHotSettingsWithMergeReset(hot: Handsontable, settings: Record<string, unknown>) {
  if (shouldClearHotMergeCellsBeforeSettings(settings)) {
    clearHotMergeCellsPlugin(hot)
  }
  hot.updateSettings(settings)
  if (shouldClearHotMergeCellsBeforeSettings(settings)) {
    clearHotMergeCellsPlugin(hot)
  }
}

function loadCurrentHotGridRows(hot: Handsontable | null | undefined) {
  if (!hot) {
    return
  }
  const rows = sheetHotGridRows.value
  markBootPerf('note-sheet-workspace.hot.loadData.start', {
    rows: rows.length,
    columns: rows[0]?.length ?? 0,
  })
  try {
    hot.loadData(rows)
  } finally {
    markBootPerf('note-sheet-workspace.hot.loadData.end')
  }
}

function isCurrentHotGridRowsAlreadyLoaded(hot: Handsontable | null | undefined) {
  if (!hot) {
    return false
  }
  const rows = sheetHotGridRows.value
  return (
    hot.countRows() === rows.length
    && hot.countCols() === (rows[0]?.length ?? 0)
  )
}

function resetHotInitialGridRowsLoaded() {
  hotInitialDataLoadedContentIdentity = ''
  hotInitialDataLoadedInstance = null
  hotRuntimeHiddenRowsContentIdentity = ''
  hotRuntimeHiddenRowsSignature = ''
}

function hasLoadedCurrentHotInitialGridRows(hot: Handsontable | null | undefined) {
  return !!(
    hot
    && loadedSheetContentIdentity
    && hotInitialDataLoadedInstance === hot
    && hotInitialDataLoadedContentIdentity === loadedSheetContentIdentity
  )
}

function getHiddenRowsSignature(hiddenRows: readonly number[]) {
  return hiddenRows.join(',')
}

function markRuntimeHiddenRowsApplied(hiddenRows: readonly number[]) {
  if (!loadedSheetContentIdentity) {
    return
  }
  hotRuntimeHiddenRowsContentIdentity = loadedSheetContentIdentity
  hotRuntimeHiddenRowsSignature = getHiddenRowsSignature(hiddenRows)
}

function ensureHotInitialGridRowsLoaded(reason: string) {
  const hot = getHotInstance()
  if (!hot || !sheetContentReady.value || !loadedSheetContentIdentity) {
    return false
  }
  if (hasLoadedCurrentHotInitialGridRows(hot)) {
    return true
  }
  const alreadyLoaded = isCurrentHotGridRowsAlreadyLoaded(hot)
  if (!alreadyLoaded) {
    loadCurrentHotGridRows(hot)
  }
  hotInitialDataLoadedInstance = hot
  hotInitialDataLoadedContentIdentity = loadedSheetContentIdentity
  markRuntimeHiddenRowsApplied(sheetFilterHiddenRows.value)
  markBootPerf('note-sheet-workspace.hot.initialLoadData.done', {
    reason,
    identity: loadedSheetContentIdentity,
    alreadyLoaded,
    rows: sheetHotGridRows.value.length,
    columns: sheetHotGridRows.value[0]?.length ?? 0,
  })
  recordSheetPerfEvent('handsontable.initialLoadData', {
    detail: {
      reason,
      identity: loadedSheetContentIdentity,
      alreadyLoaded,
      gridRows: sheetHotGridRows.value.length,
      gridColumns: sheetHotGridRows.value[0]?.length ?? 0,
    },
  })
  return true
}

async function waitForHotInitialGridRowsLoaded(reason: string) {
  if (ensureHotInitialGridRowsLoaded(reason)) {
    return 'ready'
  }
  for (let attempt = 1; attempt <= 2; attempt += 1) {
    await nextTick()
    if (ensureHotInitialGridRowsLoaded(reason)) {
      return `next-tick-${attempt}`
    }
  }
  return 'pending'
}

function requestHotInitialGridRowsLoaded(reason: string) {
  if (ensureHotInitialGridRowsLoaded(reason)) {
    return
  }
  void nextTick(() => {
    ensureHotInitialGridRowsLoaded(reason)
  })
}

function isSheetDocumentHidden() {
  return typeof document !== 'undefined' && document.hidden
}

function measureSheetFrameSize(): SheetFrameSize | null {
  const sheetFrame = sheetFrameRef.value
  if (!sheetFrame) {
    return null
  }
  const frameRect = sheetFrame.getBoundingClientRect()
  const width = Math.floor(sheetFrame.clientWidth || frameRect.width)
  const height = Math.floor(sheetFrame.clientHeight || frameRect.height)
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    return null
  }
  return { width, height }
}

function isSameSheetFrameSize(left: SheetFrameSize | null, right: SheetFrameSize | null) {
  return (
    !!left
    && !!right
    && Math.abs(left.width - right.width) <= SHEET_VISIBILITY_FRAME_SIZE_TOLERANCE_PX
    && Math.abs(left.height - right.height) <= SHEET_VISIBILITY_FRAME_SIZE_TOLERANCE_PX
  )
}

function clearSheetRenderEnhancementFrame() {
  if (sheetRenderEnhancementFrame == null || typeof window === 'undefined') {
    sheetRenderEnhancementFrame = null
    return
  }
  window.cancelAnimationFrame(sheetRenderEnhancementFrame)
  sheetRenderEnhancementFrame = null
}

function beginSheetCoreRenderPhase() {
  clearSheetRenderEnhancementFrame()
  clearInitialSheetActionStatusRefreshTimer()
  // Mounting once with enhanced settings is cheaper than mounting a core grid
  // and immediately forcing Handsontable through a second full updateSettings.
  sheetRenderPhase.value = 'ready'
}

function finishSheetRenderEnhancement() {
  clearSheetRenderEnhancementFrame()
  sheetRenderPhase.value = 'ready'
}

function scheduleSheetRenderEnhancement(isCurrent?: () => boolean) {
  clearSheetRenderEnhancementFrame()
  if (!sheetContentReady.value) {
    sheetRenderPhase.value = 'ready'
    return
  }
  if (typeof window === 'undefined') {
    sheetRenderPhase.value = 'ready'
    return
  }
  if (isSheetDocumentHidden()) {
    sheetRenderPhase.value = 'ready'
    return
  }

  sheetRenderEnhancementFrame = window.requestAnimationFrame(() => {
    sheetRenderEnhancementFrame = window.requestAnimationFrame(() => {
      sheetRenderEnhancementFrame = null
      void applySheetRenderEnhancement(isCurrent)
    })
  })
}

async function applySheetRenderEnhancement(isCurrent?: () => boolean) {
  if (isCurrent && !isCurrent()) {
    return
  }
  if (!sheetContentReady.value) {
    sheetRenderPhase.value = 'ready'
    return
  }

  const trace = startSheetPerfTrace('sheet.enhance', {
    detail: {
      fromPhase: sheetRenderPhase.value,
    },
  })
  sheetRenderPhase.value = 'enhancing'
  try {
    await nextTick()
    trace?.mark('vue-props-flush')
    if (isCurrent && !isCurrent()) {
      if (sheetRenderPhase.value === 'enhancing') {
        sheetRenderPhase.value = 'ready'
      }
      trace?.finish({ detail: { stale: true } })
      return
    }

    const hot = getHotInstance()
    if (hot) {
      trace?.mark('hot-ready')
      ensureHotInitialGridRowsLoaded('render-enhancement')
      void updateSheetViewportHeight('renderEnhancement')
    }
    if (isCurrent && !isCurrent()) {
      if (sheetRenderPhase.value === 'enhancing') {
        sheetRenderPhase.value = 'ready'
      }
      trace?.finish({ detail: { stale: true } })
      return
    }
    sheetRenderPhase.value = 'ready'
    trace?.finish({
      detail: {
        stale: false,
        rowCount: rows.value.length,
        columnCount: columnHeaders.value.length,
      },
    })
  } catch (error) {
    if (!isCurrent || isCurrent()) {
      sheetRenderPhase.value = 'ready'
    }
    trace?.finish({
      detail: {
        stale: !!isCurrent && !isCurrent(),
        error: error instanceof Error ? error.message : String(error),
      },
    })
    console.warn('Failed to enhance note sheet render:', error)
  }
}

type SheetContextMenuItem = {
  key?: string
}

type SheetContextMenuPlugin = {
  close?: () => void
  open?: (
    position: { left: number; top: number } | Event,
    offset?: { above?: number; below?: number; left?: number; right?: number },
  ) => void
  menu?: {
    hotMenu?: Handsontable
  }
}

type SheetCopyPastePlugin = {
  copy?: (copyMode?: 'cells-only') => void
  paste?: (pastableText?: string, pastableHtml?: string) => void
}

function warnReadOnlyAction() {
  if (shouldSuppressReadOnlyActionWarning()) {
    return
  }
  ElMessage.warning('只读权限不能执行此操作')
}

function shouldSuppressReadOnlyActionWarning() {
  return (
    suppressPersistence
    || workspaceLoading.value
    || !sheetContentReady.value
    || readOnlyActionWarningsSuppressedForRender
  )
}

function suppressReadOnlyActionWarningsForSheetRender() {
  readOnlyActionWarningsSuppressedForRender = true
  if (readOnlyActionWarningSuppressTimer != null) {
    window.clearTimeout(readOnlyActionWarningSuppressTimer)
  }
  readOnlyActionWarningSuppressTimer = window.setTimeout(() => {
    readOnlyActionWarningSuppressTimer = null
    readOnlyActionWarningsSuppressedForRender = false
  }, 800)
}

function canEditDataColumn(columnIndex: number) {
  return canEditData.value || editableDataColumnSet.value.has(columnIndex)
}

function canEditFormulaBarCell() {
  const cell = formulaBarCell.value
  if (!cell) {
    return false
  }
  return cell.dataRow >= 0 ? canEditDataColumn(cell.column) : canEditConfig.value
}

function isColumnRangeEditable(startColumn: number, endColumn: number) {
  if (canEditData.value) {
    return true
  }
  for (let columnIndex = startColumn; columnIndex <= endColumn; columnIndex += 1) {
    if (!editableDataColumnSet.value.has(columnIndex)) {
      return false
    }
  }
  return true
}

function warnReadOnlyColumnAction() {
  if (shouldSuppressReadOnlyActionWarning()) {
    return
  }
  ElMessage.warning('当前列只读，不能修改')
}

function ensureCanEditData() {
  if (canEditData.value) {
    return true
  }
  warnReadOnlyAction()
  return false
}

function ensureCanEditConfig() {
  if (canEditConfig.value) {
    return true
  }
  warnReadOnlyAction()
  return false
}

function ensureCanRunSheetActions() {
  if (canRunSheetActions.value) {
    return true
  }
  warnReadOnlyAction()
  return false
}

function getSheetCellActionAtDocumentCell(documentRow: number, columnIndex: number) {
  return getCellActionAt(documentRow, columnIndex)
}

function canOpenExcelImportDialog() {
  return props.sheetId != null && canEditData.value && canRunSheetActions.value
}

function canRunRegistrationMatchAction() {
  return props.sheetId != null && canEditData.value && canRunSheetActions.value
}

function canExportAttendanceSheet() {
  return props.sheetId != null && canEditData.value && canRunSheetActions.value
}

function canExportSheet() {
  return props.sheetId != null && canReadSheet.value
}

function canDetectClockinLinks() {
  return props.sheetId != null && canEditData.value && canRunSheetActions.value
}

function canRunAttendanceCourseUpdateData() {
  return props.sheetId != null && canEditData.value && canRunSheetActions.value && !!attendanceCourseUpdateTarget.value
}

function isAttendanceCurrentRefundColumn(columnIndex: number) {
  return normalizeCellValue(columnHeaders.value[columnIndex] ?? '').trim() === '当前应返款'
}

function getSelectedAttendanceCourseUpdateDataCell() {
  const cell = getSingleSelectedSheetCell()
  const noteRowIndex = columnNoteHeaderLevel.value
  if (
    !cell
    || noteRowIndex < 0
    || cell.documentRow !== noteRowIndex
    || !isAttendanceCurrentRefundColumn(cell.column)
  ) {
    return null
  }
  return cell
}

function canRunAttendanceCourseUpdateDataFromSelection() {
  return !!getSelectedAttendanceCourseUpdateDataCell() && canRunAttendanceCourseUpdateData()
}

function isAttendanceRefundedColumn(columnIndex: number) {
  return normalizeCellValue(columnHeaders.value[columnIndex] ?? '').trim() === '已返款'
}

function getSelectedAttendanceRefundedColumnIndex() {
  if (!getSelectionRowBounds()) {
    return null
  }

  const selection = normalizeHotSelectionRange(getHotInstance()?.getSelectedLast())
  if (!selection) {
    return null
  }
  const range = getSheetColumnRangeFromHotRange(selection[1], selection[3])
  if (!range) {
    return null
  }
  for (let columnIndex = range.start; columnIndex <= range.end; columnIndex += 1) {
    if (isAttendanceRefundedColumn(columnIndex)) {
      return columnIndex
    }
  }
  return null
}

function canCheckAttendanceRefundedAmountsFromSelection() {
  return (
    props.sheetId != null
    && canRunSheetActions.value
    && !attendanceRefundedCheckRunning.value
    && getSelectedAttendanceRefundedColumnIndex() != null
  )
}

function buildAttendanceRefundedCheckMessage(result: AttendanceSheetRefundedCheckResponse) {
  const summary = result.summary
  if (!summary.warning_count) {
    return `已核对 ${summary.checked_count}/${summary.total_count} 行，当前表格已返款与历史返款记录一致。`
  }
  const issueRows = (result.rows || []).filter((row) => row.status !== 'matched')
  const issueLines = issueRows.slice(0, 12).map((row) => {
    const label = [row.student_no, row.student_name].filter(Boolean).join(' ')
    const detail = row.status === 'mismatch'
      ? `表格 ${row.sheet_refunded_amount || 0} / 历史记录 ${row.payment_refunded_amount || 0}`
      : (row.message || row.status)
    return `${row.row_number}行 ${label}: ${detail}`
  })
  const moreText = issueRows.length > issueLines.length ? `\n还有 ${issueRows.length - issueLines.length} 条未显示。` : ''
  return [
    `已核对 ${summary.checked_count}/${summary.total_count} 行，发现 ${summary.warning_count} 条需要处理。`,
    ...issueLines,
  ].join('\n') + moreText
}

async function checkSelectedAttendanceRefundedAmounts() {
  if (props.sheetId == null || attendanceRefundedCheckRunning.value) {
    return
  }
  if (!canRunSheetActions.value) {
    warnReadOnlyAction()
    return
  }
  attendanceRefundedCheckRunning.value = true
  try {
    const { checkAttendanceSheetRefundedAmounts } = await loadAttendanceApi()
    const result = await checkAttendanceSheetRefundedAmounts(props.sheetId, {
      workbook_id: props.workbookId ?? null,
    })
    const message = buildAttendanceRefundedCheckMessage(result)
    if (result.summary.warning_count > 0) {
      await ElMessageBox.alert(message, '检查已返款', {
        confirmButtonText: '知道了',
        customClass: 'sheet-refunded-check-message',
      })
    } else {
      await ElMessageBox.alert(message, '检查已返款', {
        confirmButtonText: '知道了',
        customClass: 'sheet-refunded-check-message',
        type: 'success',
      })
    }
  } catch (error) {
    ElMessage.error(getSheetActionErrorMessage(error, '检查已返款失败'))
  } finally {
    attendanceRefundedCheckRunning.value = false
  }
}

function isSheetCellActionDisabledByPermission(actionType: SheetCellActionType) {
  if (actionType === SHEET_CELL_ACTION_EXCEL_IMPORT_RESET) {
    return !canOpenExcelImportDialog()
  }
  if (actionType === SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT) {
    return !(props.sheetId != null && canEditData.value)
  }
  if (
    actionType === SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH
    || actionType === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH
    || actionType === SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE
  ) {
    return !canRunRegistrationMatchAction()
  }
  if (actionType === SHEET_CELL_ACTION_ATTENDANCE_EXPORT) {
    return props.sheetId == null
  }
  if (actionType === SHEET_CELL_ACTION_SHEET_EXPORT) {
    return props.sheetId == null
  }
  if (actionType === SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT) {
    return !canDetectClockinLinks()
  }
  if (actionType === SHEET_CELL_ACTION_ATTENDANCE_COURSE_UPDATE_DATA) {
    return !canRunAttendanceCourseUpdateData()
  }
  return false
}

function getSheetActionErrorMessage(error: unknown, fallback: string) {
  const maybeError = error as { response?: { data?: { detail?: unknown } }, message?: string }
  const detail = maybeError?.response?.data?.detail
  return typeof detail === 'string' && detail.trim()
    ? detail
    : maybeError?.message || fallback
}

function getExcelImportErrorMessage(error: unknown) {
  return getSheetActionErrorMessage(error, '导入 Excel 失败')
}

const isAttendanceWjxDataSheet = computed(() => (
  sheetTitle.value.trim() === ATTENDANCE_WJX_DATA_TITLE
  && ATTENDANCE_WJX_SIGNAL_HEADERS.every((header) => findHeaderIndex(columnHeaders.value, header) >= 0)
))

function parsePositiveIntegerCellValue(value: unknown) {
  const text = normalizeCellValue(value).trim()
  if (!/^\d+(?:\.0+)?$/.test(text)) {
    return 0
  }
  const numeric = Number(text)
  return Number.isInteger(numeric) && numeric > 0 ? numeric : 0
}

function getSelectedAttendanceWjxAiPrecheckCell() {
  if (!isOriginalSheetViewActive.value || !isAttendanceWjxDataSheet.value) {
    return null
  }

  const cell = getSingleSelectedDataCell()
  const aiColumn = findHeaderIndex(columnHeaders.value, ATTENDANCE_WJX_AI_HEADER)
  if (!cell || aiColumn < 0 || cell.column !== aiColumn) {
    return null
  }

  const sequenceColumn = findHeaderIndex(columnHeaders.value, ATTENDANCE_WJX_SEQUENCE_HEADER)
  if (sequenceColumn < 0) {
    return null
  }
  const seq = parsePositiveIntegerCellValue(rows.value[cell.row]?.[sequenceColumn])
  return seq > 0 ? { ...cell, seq } : null
}

function canRunAttendanceWjxAiPrecheckFromSelection() {
  return !!getSelectedAttendanceWjxAiPrecheckCell()
}

async function handleRunAttendanceWjxAiPrecheckFromSelection(options: { autoRepair?: boolean } = {}) {
  const selectedCell = getSelectedAttendanceWjxAiPrecheckCell()
  if (!selectedCell) {
    ElMessage.warning('请选择一个 AI初判 单元格')
    return
  }
  if (!ensureCanRunSheetActions() || attendanceWjxAiPrecheckRunning.value) {
    return
  }

  attendanceWjxAiPrecheckRunning.value = true
  try {
    const { runAttendanceWjxDataAiPrecheck } = await loadAttendanceApi()
    commitPendingSheetGridEdit()
    await flushRemoteSave()
    const result = await runAttendanceWjxDataAiPrecheck(selectedCell.seq, {
      persist: true,
      use_codex_cli: true,
      auto_repair: !!options.autoRepair,
      repair_with_remote_browser: true,
    })
    await restoreInitialDocument({ preserveContent: true, reason: 'attendance-wjx-ai-precheck' })
    const summary = normalizeCellValue(result.precheck?.summary).trim()
    const autoRepair = result.precheck?.auto_repair as Record<string, unknown> | undefined
    const repairSummary = normalizeCellValue(autoRepair?.summary).trim()
    if (options.autoRepair && repairSummary) {
      ElMessage.success(`AI初判完成：${repairSummary}`)
    } else {
      ElMessage.success(summary ? `AI初判完成：${summary}` : 'AI初判已生成')
    }
  } catch (error) {
    console.warn('Failed to run attendance wjx AI precheck', error)
    ElMessage.error(getSheetActionErrorMessage(error, 'AI初判失败'))
  } finally {
    attendanceWjxAiPrecheckRunning.value = false
  }
}

function clearUserMatchRunPollTimer() {
  if (userMatchRunPollTimer) {
    clearTimeout(userMatchRunPollTimer)
    userMatchRunPollTimer = null
  }
}

function clearInitialSheetActionStatusRefreshTimer() {
  if (initialSheetActionStatusRefreshTimer) {
    clearTimeout(initialSheetActionStatusRefreshTimer)
    initialSheetActionStatusRefreshTimer = null
  }
}

function refreshInitialSheetActionStatuses() {
  void refreshAttendanceCourseScriptStatuses()
  if (hasRegistrationAsyncActionCells()) {
    void refreshUserMatchRunStatus(undefined, { silent: true })
  }
  if (hasClockinLinkDetectionActionCells()) {
    void refreshClockinLinkDetectionRunStatus(undefined, { silent: true })
  }
}

function scheduleInitialSheetActionStatusRefresh() {
  clearInitialSheetActionStatusRefreshTimer()
  if (props.sheetId == null) {
    return
  }
  const scheduledSheetId = props.sheetId
  const scheduledWorkbookId = props.workbookId
  const run = () => {
    initialSheetActionStatusRefreshTimer = null
    if (
      props.sheetId !== scheduledSheetId
      || props.workbookId !== scheduledWorkbookId
      || !sheetContentReady.value
    ) {
      return
    }
    refreshInitialSheetActionStatuses()
  }
  if (typeof window === 'undefined') {
    run()
    return
  }
  initialSheetActionStatusRefreshTimer = window.setTimeout(
    run,
    INITIAL_SHEET_ACTION_STATUS_REFRESH_DELAY_MS,
  )
}

function scheduleUserMatchRunPolling() {
  clearUserMatchRunPollTimer()
  const runId = userMatchRunStatus.value?.run_id
  if (!runId || !activeRegistrationActionRun.value || props.sheetId == null) {
    return
  }
  userMatchRunPollTimer = setTimeout(() => {
    void refreshUserMatchRunStatus(runId)
  }, REGISTRATION_MATCH_RUN_POLL_MS)
}

function notifyUserMatchRunTerminalStatus(run: NoteSheetRegistrationMatchRunResponse) {
  if (!run.run_id || isRegistrationMatchRunActive(run) || run.status === 'idle') {
    return
  }
  if (lastNotifiedUserMatchRunId === run.run_id && lastNotifiedUserMatchRunStatus === run.status) {
    return
  }
  lastNotifiedUserMatchRunId = run.run_id
  lastNotifiedUserMatchRunStatus = run.status
  const actionLabel = SHEET_CELL_ACTION_LABELS[run.action as SheetCellActionType] || '任务'

  if (run.status === 'completed') {
    const warningCount = Number(run.warning_count || 0)
    const hasNoEffectiveUpdate = !run.updated_count && (run.total_count > 0 || run.skipped_count > 0)
    const message = run.message || `${actionLabel}已完成`
    if (run.error_count || warningCount || hasNoEffectiveUpdate) {
      ElMessage.warning(message)
    } else {
      ElMessage.success(message)
    }
  } else if (run.status === 'failed') {
    ElMessage.error(run.error_message || run.message || `${actionLabel}失败`)
  } else if (run.status === 'cancelled') {
    ElMessage.warning(run.message || `${actionLabel}已取消`)
  }
}

function captureUserMatchContext() {
  const sheetId = props.sheetId
  const workbookId = props.workbookId
  const account = userStore.getGeneration()
  const generation = userMatchContextGeneration
  if (sheetId == null || !canRunRegistrationMatchAction()) return null
  return {
    sheetId, workbookId,
    current: () => props.sheetId === sheetId && props.workbookId === workbookId && userStore.getGeneration() === account
      && userMatchContextGeneration === generation && canRunRegistrationMatchAction(),
  }
}

async function refreshUserMatchRunStatus(runId?: string, options: { silent?: boolean } = {}) {
  const context = captureUserMatchContext()
  if (!context || userMatchStartPending.value) return null
  const { sheetId, workbookId, current } = context
  const version = ++userMatchStatusRequestVersion
  try {
    const status = runId
      ? await fetchNoteSheetRegistrationMatchRun(sheetId, runId, { workbookId })
      : await fetchNoteSheetActiveRegistrationMatchRun(
        sheetId,
        undefined,
        { workbookId },
      )

    if (!current() || version !== userMatchStatusRequestVersion) return null
    userMatchRunStatus.value = status.status === 'idle' ? null : status
    if (status.status !== 'idle') {
      userMatchUseBrowserFallback.value = status.use_browser_fallback
      applyRegistrationActionRunSheetDetail(status)
      renderCurrentHotWithReason('registration-run-poll')
    }
    if (isRegistrationMatchRunActive(status)) {
      scheduleUserMatchRunPolling()
    } else {
      clearUserMatchRunPollTimer()
      if (!options.silent) {
        notifyUserMatchRunTerminalStatus(status)
      }
    }
    return status
  } catch (error) {
    if (!current() || version !== userMatchStatusRequestVersion) return null
    clearUserMatchRunPollTimer()
    console.warn('Failed to refresh registration user match run', error)
    if (!options.silent) {
      ElMessage.error(getSheetActionErrorMessage(error, '刷新任务状态失败'))
    }
    return null
  }
}

function clearClockinLinkDetectionRunPollTimer() {
  if (clockinLinkDetectionRunPollTimer) {
    clearTimeout(clockinLinkDetectionRunPollTimer)
    clockinLinkDetectionRunPollTimer = null
  }
}

function scheduleClockinLinkDetectionRunPolling() {
  clearClockinLinkDetectionRunPollTimer()
  const runId = clockinLinkDetectionRunStatus.value?.run_id
  if (!runId || !activeClockinLinkDetectionRun.value || props.sheetId == null) {
    return
  }
  clockinLinkDetectionRunPollTimer = setTimeout(() => {
    void refreshClockinLinkDetectionRunStatus(runId)
  }, REGISTRATION_MATCH_RUN_POLL_MS)
}

function notifyClockinLinkDetectionRunTerminalStatus(run: NoteSheetClockinLinkDetectionRunResponse) {
  if (!run.run_id || isClockinLinkDetectionRunActive(run) || run.status === 'idle') {
    return
  }
  if (lastNotifiedClockinLinkDetectionRunId === run.run_id && lastNotifiedClockinLinkDetectionRunStatus === run.status) {
    return
  }
  lastNotifiedClockinLinkDetectionRunId = run.run_id
  lastNotifiedClockinLinkDetectionRunStatus = run.status
  const actionLabel = SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT]

  if (run.status === 'completed') {
    const message = run.message || `${actionLabel}完成`
    if (run.error_count || run.warning_count) {
      ElMessage.warning(message)
    } else {
      ElMessage.success(message)
    }
  } else if (run.status === 'failed') {
    ElMessage.error(run.error_message || run.message || `${actionLabel}失败`)
  } else if (run.status === 'cancelled') {
    ElMessage.warning(run.message || `${actionLabel}已取消`)
  }
}

async function refreshClockinLinkDetectionRunStatus(runId?: string, options: { silent?: boolean } = {}) {
  if (props.sheetId == null) {
    return null
  }
  try {
    const status = runId
      ? await fetchNoteSheetClockinLinkDetectionRun(props.sheetId, runId, { workbookId: props.workbookId })
      : await fetchNoteSheetActiveClockinLinkDetectionRun(props.sheetId, { workbookId: props.workbookId })

    clockinLinkDetectionRunStatus.value = status.status === 'idle' ? null : status
    if (status.status !== 'idle') {
      applyClockinLinkDetectionRunSheetDetail(status)
      renderCurrentHotWithReason('clockin-link-detection-poll')
    }
    if (isClockinLinkDetectionRunActive(status)) {
      scheduleClockinLinkDetectionRunPolling()
    } else {
      clearClockinLinkDetectionRunPollTimer()
      if (!options.silent) {
        notifyClockinLinkDetectionRunTerminalStatus(status)
      }
    }
    return status
  } catch (error) {
    clearClockinLinkDetectionRunPollTimer()
    console.warn('Failed to refresh clockin link detection run', error)
    if (!options.silent) {
      ElMessage.error(getSheetActionErrorMessage(error, '刷新打卡链接检测状态失败'))
    }
    return null
  }
}

function openExcelImportDialog(actionCell: { documentRow: number; column: number }) {
  if (!canOpenExcelImportDialog()) {
    warnReadOnlyAction()
    return
  }
  excelImportActionCell.value = actionCell
  excelImportError.value = ''
}

function closeExcelImportDialog(force = false) {
  if (excelImportRequest && !force) {
    return
  }
  excelImportRequest?.abort()
  excelImportRequest = null
  excelImportRunningMode.value = null
  excelImportActionCell.value = null
  excelImportError.value = ''
}

function clearExcelImportError() {
  excelImportError.value = ''
}

function openUserMatchDialog() {
  if (!canRunRegistrationMatchAction()) {
    warnReadOnlyAction()
    return
  }
  if (!activeUserMatchRun.value) {
    userMatchUseBrowserFallback.value = true
  }
  userMatchError.value = ''
  userMatchDialogVisible.value = true
  void refreshUserMatchRunStatus(undefined, { silent: true })
}

function closeUserMatchDialog() {
  userMatchDialogVisible.value = false
  userMatchError.value = ''
  if (!activeUserMatchRun.value) {
    userMatchUseBrowserFallback.value = true
  }
}

function resetUserMatchContext() {
  userMatchContextGeneration += 1
  clearUserMatchRunPollTimer()
  userMatchRunStatus.value = null
  userMatchStartPending.value = false
  closeUserMatchDialog()
}

async function applyExcelImport(mode: NoteSheetExcelImportMode, file: File, instruction: string) {
  const sheetId = props.sheetId
  const workbookId = props.workbookId
  const account = userStore.getGeneration()
  const actionCell = excelImportActionCell.value
  if (excelImportRequest || !actionCell || sheetId == null || !canOpenExcelImportDialog()) {
    return
  }
  const request = new AbortController()
  const isCurrent = () => excelImportRequest === request && excelImportActionCell.value === actionCell
    && props.sheetId === sheetId && props.workbookId === workbookId && userStore.getGeneration() === account
    && canOpenExcelImportDialog()

  excelImportRequest = request
  excelImportError.value = ''
  excelImportRunningMode.value = mode
  try {
    await flush()
    if (!isCurrent()) return
    if (getCellActionAt(actionCell.documentRow, actionCell.column)?.type !== SHEET_CELL_ACTION_EXCEL_IMPORT_RESET) {
      excelImportError.value = '导入入口已变化，请关闭后重新打开'
      return
    }
    const result = await importNoteSheetFromExcel(
      sheetId,
      {
        file,
        instruction,
        mode,
        actionCell,
        baseVersion: Number(sheetVersion.value || 1),
      },
      { workbookId, signal: request.signal },
    )
    if (!isCurrent()) return
    clearSaveTimer()
    clearDraftStorage()
    closeExcelImportDialog(true)
    applyRemoteSheetDetail(result.sheet)
    const extraColumnSuffix = result.extra_columns.length
      ? `，追加 ${result.extra_columns.length} 列`
      : ''
    const skippedDuplicateSuffix = result.skipped_duplicate_count
      ? `，跳过重复订单 ${result.skipped_duplicate_count} 行`
      : ''
    const warningSuffix = result.warnings.length ? `，${result.warnings[0]}` : ''
    const modeText = mode === 'append'
      ? `已添加 ${result.imported_count} 行新表数据`
      : mode === 'sync'
        ? `已按名单同步 ${result.imported_count} 名学员，移除 ${result.removed_existing_row_count} 名未列入名单人员`
        : `已清空原表数据并导入 ${result.imported_count} 行新表数据`
    ElMessage.success(`${modeText}${extraColumnSuffix}${skippedDuplicateSuffix}${warningSuffix}`)
  } catch (error) {
    if (!isCurrent()) return
    console.warn('Failed to import note sheet from Excel', error)
    if (getNoteSheetApiErrorStatus(error) === 409) {
      sheetRemoteConflictActive = true
      excelImportError.value = '工作表数据已由其他页面或系统任务更新，已保留本地状态，请刷新后合并'
    } else {
      excelImportError.value = getExcelImportErrorMessage(error)
    }
  } finally {
    if (excelImportRequest === request) {
      excelImportRequest = null
      excelImportRunningMode.value = null
    }
  }
}

async function downloadAttendanceExport() {
  if (props.sheetId == null) {
    return
  }
  if (sheetCellActionRunning.value) {
    return
  }
  if (!await ensureExportAccess(canExportAttendanceSheet())) return

  sheetCellActionRunning.value = SHEET_CELL_ACTION_ATTENDANCE_EXPORT
  try {
    commitPendingSheetGridEdit()
    await flushRemoteSave()
    const result = await exportAttendanceSheet(props.sheetId, { workbookId: props.workbookId })
    const url = window.URL.createObjectURL(result.blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = result.filename || '考勤表.xlsx'
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    window.URL.revokeObjectURL(url)
    ElMessage.success('已导出考勤表')
  } catch (error) {
    console.warn('Failed to export attendance sheet', error)
    const status = getNoteSheetApiErrorStatus(error)
    if (status === 401 || status === 403) {
      await ensureExportAccess(false, status)
      return
    }
    ElMessage.error(getSheetActionErrorMessage(error, '导出考勤表失败'))
  } finally {
    sheetCellActionRunning.value = null
  }
}

async function downloadSheetExport() {
  if (props.sheetId == null || sheetCellActionRunning.value) {
    return
  }
  if (!await ensureExportAccess(canExportSheet())) return

  sheetCellActionRunning.value = SHEET_CELL_ACTION_SHEET_EXPORT
  try {
    const result = await exportNoteSheet(props.sheetId, { workbookId: props.workbookId })
    const url = window.URL.createObjectURL(result.blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = result.filename || '表格.xlsx'
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    window.URL.revokeObjectURL(url)
    ElMessage.success('已导出表格')
  } catch (error) {
    console.warn('Failed to export note sheet', error)
    const status = getNoteSheetApiErrorStatus(error)
    if (status === 401 || status === 403) {
      await ensureExportAccess(false, status)
      return
    }
    ElMessage.error(getSheetActionErrorMessage(error, '导出表格失败'))
  } finally {
    sheetCellActionRunning.value = null
  }
}

async function startClockinLinkDetectionRun(forceRestart = false) {
  if (props.sheetId == null) {
    return
  }
  if (!canDetectClockinLinks()) {
    warnReadOnlyAction()
    return
  }
  if (activeClockinLinkDetectionRun.value && !forceRestart) {
    ElMessage.info(clockinLinkDetectionRunStatus.value?.message || '已有打卡链接检测任务正在运行')
    return
  }
  if (sheetCellActionRunning.value) {
    return
  }

  sheetCellActionRunning.value = SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT
  try {
    commitPendingSheetGridEdit()
    await flushRemoteSave()
    const status = await startNoteSheetClockinLinkDetectionRun(
      props.sheetId,
      { forceRestart },
      { workbookId: props.workbookId },
    )
    clockinLinkDetectionRunStatus.value = status
    applyClockinLinkDetectionRunSheetDetail(status)
    renderCurrentHotWithReason('clockin-link-detection-start')
    ElMessage.success(status.already_running ? '已有打卡链接检测任务正在运行' : '已在后台开始自动检测打卡链接')
    if (isClockinLinkDetectionRunActive(status)) {
      scheduleClockinLinkDetectionRunPolling()
    } else {
      notifyClockinLinkDetectionRunTerminalStatus(status)
    }
  } catch (error) {
    console.warn('Failed to start clockin link detection run', error)
    ElMessage.error(getSheetActionErrorMessage(error, '启动自动检测打卡链接失败'))
  } finally {
    sheetCellActionRunning.value = null
  }
}

async function updateAttendanceCourseData() {
  if (props.sheetId == null) {
    return
  }
  if (!canRunAttendanceCourseUpdateData()) {
    warnReadOnlyAction()
    return
  }
  if (sheetCellActionRunning.value) {
    return
  }

  const target = attendanceCourseUpdateTarget.value
  if (!target) {
    ElMessage.warning('没有识别到梵呗/念住/觉观/禅宗/修道班课程名')
    return
  }

  sheetCellActionRunning.value = SHEET_CELL_ACTION_ATTENDANCE_COURSE_UPDATE_DATA
  try {
    const { runAttendanceCourseUpdateData } = await loadAttendanceApi()
    commitPendingSheetGridEdit()
    await flushRemoteSave()
    const result = await runAttendanceCourseUpdateData({
      course_type: target.courseType,
      attendance_sheet_id: props.sheetId,
      course_name: target.courseName,
      include_frozen: false,
      workbook_id: props.workbookId,
    })
    await restoreInitialDocument({ preserveContent: true, reason: 'attendance-course-update-data' })
    ElMessage.success(result.step3.message || '考勤数据已更新')
  } catch (error) {
    console.warn('Failed to update attendance course data', error)
    ElMessage.error(getSheetActionErrorMessage(error, '更新考勤数据失败'))
  } finally {
    sheetCellActionRunning.value = null
  }
}

async function applyRegistrationMatchAction(
  type: SheetCellActionType,
  options: { useBrowserFallback?: boolean } = {},
) {
  if (
    type !== SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH
    && type !== SHEET_CELL_ACTION_REGISTRATION_USER_MATCH
    && type !== SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE
  ) {
    return
  }
  if (props.sheetId == null) {
    return
  }
  if (activeRegistrationActionRun.value) {
    ElMessage.info(userMatchRunSummary.value || '已有报名表任务正在运行')
    return
  }
  if (type === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH) {
    await startUserMatchRun(false, options.useBrowserFallback)
    return
  }
  if (!canRunRegistrationMatchAction()) {
    warnReadOnlyAction()
    return
  }
  if (sheetCellActionRunning.value) {
    return
  }

  sheetCellActionRunning.value = type
  try {
    commitPendingSheetGridEdit()
    await flushRemoteSave()
    const status = await startNoteSheetRegistrationMatchRun(
      props.sheetId,
      {
        action: type,
        useBrowserFallback: options.useBrowserFallback ?? true,
      },
      { workbookId: props.workbookId },
    )
    userMatchRunStatus.value = status
    applyRegistrationActionRunSheetDetail(status)
    renderCurrentHotWithReason('registration-action-start')
    ElMessage.success(status.already_running ? '已有报名表任务正在运行' : `已在后台开始${SHEET_CELL_ACTION_LABELS[type]}`)
    if (isRegistrationMatchRunActive(status)) {
      scheduleUserMatchRunPolling()
    } else {
      notifyUserMatchRunTerminalStatus(status)
    }
  } catch (error) {
    console.warn('Failed to run note sheet action', error)
    ElMessage.error(getSheetActionErrorMessage(error, '执行动作失败'))
  } finally {
    sheetCellActionRunning.value = null
  }
}

async function startUserMatchRun(forceRestart = false, useBrowserFallback = userMatchUseBrowserFallback.value) {
  const context = captureUserMatchContext()
  if (!context) {
    if (props.sheetId == null) return
    warnReadOnlyAction()
    return
  }
  if (userMatchStartPending.value) {
    return
  }
  if (activeRegistrationActionRun.value && !forceRestart) {
    const message = userMatchRunSummary.value || '已有报名表任务正在运行'
    if (userMatchDialogVisible.value) userMatchError.value = message
    else ElMessage.info(message)
    return
  }

  const { sheetId, workbookId, current } = context
  userMatchError.value = ''
  userMatchStatusRequestVersion += 1
  userMatchStartPending.value = true
  try {
    await flush()
    if (!current()) return
    const status = await startNoteSheetRegistrationMatchRun(
      sheetId,
      {
        action: SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
        useBrowserFallback,
        forceRestart,
      },
      { workbookId },
    )
    if (!current()) return
    userMatchRunStatus.value = status
    userMatchUseBrowserFallback.value = status.use_browser_fallback
    applyRegistrationActionRunSheetDetail(status)
    renderCurrentHotWithReason('registration-user-match-start')
    closeUserMatchDialog()
    ElMessage.success(status.already_running ? '已有用户匹配任务正在运行' : '已在后台开始用户匹配')
    if (isRegistrationMatchRunActive(status)) {
      scheduleUserMatchRunPolling()
    } else {
      notifyUserMatchRunTerminalStatus(status)
    }
  } catch (error) {
    if (!current()) return
    console.warn('Failed to start registration user match run', error)
    const message = getSheetActionErrorMessage(error, '启动用户匹配失败')
    if (userMatchDialogVisible.value) userMatchError.value = message
    else ElMessage.error(message)
    scheduleUserMatchRunPolling()
  } finally {
    if (current()) userMatchStartPending.value = false
  }
}

function runSheetCellAction(action: SheetCellAction, actionCell: { documentRow: number; column: number }) {
  if (action.type === SHEET_CELL_ACTION_EXCEL_IMPORT_RESET) {
    openExcelImportDialog(actionCell)
    return
  }
  if (action.type === SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT) {
    addRegistrationStudentRow()
    return
  }
  if (action.type === SHEET_CELL_ACTION_SHEET_EXPORT) {
    void downloadSheetExport()
    return
  }
  if (action.type === SHEET_CELL_ACTION_ATTENDANCE_EXPORT) {
    void downloadAttendanceExport()
    return
  }
  if (action.type === SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT) {
    void startClockinLinkDetectionRun()
    return
  }
  if (action.type === SHEET_CELL_ACTION_ATTENDANCE_COURSE_UPDATE_DATA) {
    void updateAttendanceCourseData()
    return
  }
  if (action.type === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH
    && (!activeRegistrationActionRun.value || activeUserMatchRun.value)) {
    openUserMatchDialog()
    return
  }
  if (isRegistrationAsyncAction(action.type) && activeRegistrationActionRun.value) {
    ElMessage.info(userMatchRunSummary.value || '已有报名表任务正在运行')
    return
  }
  void applyRegistrationMatchAction(action.type)
}

let sheetCellActionButtonTriggerGuardUntil = 0

function stopSheetCellActionButtonEvent(event: Event) {
  event.preventDefault()
  event.stopPropagation()
  event.stopImmediatePropagation()
}

function triggerSheetCellActionButtonFromEvent(
  event: Event,
  action: SheetCellAction,
  actionCell: { documentRow: number; column: number },
) {
  if (event instanceof MouseEvent && event.button !== 0) {
    return false
  }

  const now = Date.now()
  stopSheetCellActionButtonEvent(event)
  if (now < sheetCellActionButtonTriggerGuardUntil) {
    return true
  }

  sheetCellActionButtonTriggerGuardUntil = now + SHEET_CELL_ACTION_BUTTON_TRIGGER_GUARD_MS
  runSheetCellAction(action, actionCell)
  return true
}

function createEmptyRow(columnCount = columnHeaders.value.length): SheetRow {
  return Array.from({ length: columnCount }, () => '')
}

function isBlankSheetRow(row: SheetRow | undefined, columnCount = columnHeaders.value.length) {
  if (!row) {
    return true
  }
  for (let index = 0; index < columnCount; index += 1) {
    if (normalizeCellValue(row[index] ?? '').trim()) {
      return false
    }
  }
  return true
}

function isSyntheticEmptyDisplayRow(rowIndex: number) {
  return loadedDocumentDataRowCount.value === 0
    && rows.value.length === 1
    && rowIndex === 0
    && isBlankSheetRow(rows.value[0])
}

function closeColumnNotePopover() {
  columnNotePopover.value.visible = false
  columnNotePopover.value.columnIndex = null
}

function bindColumnNotePopoverPosition(anchorRect: DOMRect) {
  columnNotePopover.value.x = anchorRect.left
  columnNotePopover.value.y = anchorRect.bottom + 8
}

function openColumnNotePopover(columnIndex: number, anchorRect: DOMRect) {
  const header = columnHeaders.value[columnIndex]
  if (!header || !canReadSheet.value) {
    closeColumnNotePopover()
    return
  }

  const note = normalizeColumnNote(columnConfigs.value[header]?.note)
  if (!note) {
    closeColumnNotePopover()
    return
  }

  const shouldToggleClose = (
    columnNotePopover.value.visible
    && columnNotePopover.value.columnIndex === columnIndex
  )
  if (shouldToggleClose) {
    closeColumnNotePopover()
    return
  }

  columnNotePopover.value.visible = true
  columnNotePopover.value.columnIndex = columnIndex
  columnNotePopover.value.title = header
  columnNotePopover.value.note = note
  bindColumnNotePopoverPosition(anchorRect)
}

function closeColumnFilterPopover() {
  columnFilterOptionRequestSeq += 1
  columnFilterPopover.value.visible = false
  columnFilterPopover.value.columnIndex = null
  columnFilterPopover.value.header = ''
  columnFilterPopover.value.draftQuery = ''
  columnFilterPopover.value.draftExcludedValues = []
  columnFilterPopover.value.draftDateRange = []
  columnFilterPopover.value.draftNumberOperator = DEFAULT_COLUMN_FILTER_NUMBER_OPERATOR
  columnFilterPopover.value.draftNumberValue = ''
  columnFilterPopover.value.draftNumberValueTo = ''
  columnFilterPopover.value.globalOptions = []
  columnFilterPopover.value.globalOptionTotalRows = 0
  columnFilterPopover.value.globalOptionsLoaded = false
  columnFilterPopover.value.globalOptionsLoading = false
  columnFilterPopover.value.globalOptionsError = ''
}

function bindColumnFilterPopoverPosition(anchorRect: DOMRect) {
  columnFilterPopover.value.x = anchorRect.left
  columnFilterPopover.value.y = anchorRect.bottom + 8
}

function normalizeColumnFilterGlobalOptions(options: NoteSheetColumnOptionItem[]): ColumnFilterOptionStat[] {
  const counts = new Map<string, number>()
  options.forEach((option) => {
    const value = normalizeColumnFilterOptionValue(option.value)
    const count = Math.max(0, Number(option.count) || 0)
    counts.set(value, (counts.get(value) ?? 0) + count)
  })
  return [...counts.entries()]
    .map(([value, count]) => ({
      value,
      label: getColumnFilterOptionLabel(value),
      count,
    }))
    .sort((left, right) => (
      right.count - left.count
      || HASH_COLOR_SEED_COLLATOR.compare(left.label, right.label)
    ))
}

function getColumnFilterGlobalOptionsCacheKey(columnIndex: number) {
  if (props.sheetId == null || sheetVersion.value <= 0) {
    return ''
  }
  return [
    userStore.getGeneration(),
    props.workbookId ?? 'sheet',
    props.sheetId,
    sheetVersion.value,
    columnIndex,
  ].join(':')
}

function getCachedColumnFilterGlobalOptions(columnIndex: number) {
  const cacheKey = getColumnFilterGlobalOptionsCacheKey(columnIndex)
  if (!cacheKey) {
    return null
  }
  const entry = columnFilterGlobalOptionsCache.get(cacheKey)
  return entry?.sheetVersion === sheetVersion.value ? entry : null
}

function setCachedColumnFilterGlobalOptions(columnIndex: number, entry: ColumnFilterGlobalOptionsCacheEntry) {
  const cacheKey = getColumnFilterGlobalOptionsCacheKey(columnIndex)
  if (!cacheKey) {
    return
  }
  columnFilterGlobalOptionsCache.set(cacheKey, entry)
}

function applyColumnFilterGlobalOptionsEntry(entry: ColumnFilterGlobalOptionsCacheEntry) {
  columnFilterPopover.value.globalOptions = entry.options
  columnFilterPopover.value.globalOptionTotalRows = entry.totalRows
  columnFilterPopover.value.globalOptionsLoaded = true
  columnFilterPopover.value.globalOptionsLoading = false
  columnFilterPopover.value.globalOptionsError = ''
}

function invalidateColumnFilterGlobalOptionsCache() {
  columnFilterGlobalOptionsCache.clear()
}

function isSheetDataDirtyForColumnFilterStats() {
  return changeSerial !== savedChangeSerial || saveTimer != null || saveInFlight
}

function isSheetLocallyDirty() {
  return changeSerial !== savedChangeSerial || saveTimer != null || saveInFlight
}

function clearSheetResourceReconnectTimer() {
  if (!sheetResourceReconnectTimer) {
    return
  }
  clearTimeout(sheetResourceReconnectTimer)
  sheetResourceReconnectTimer = null
}

function closeSheetResourceSocket() {
  sheetResourceSocketCloseRequested = true
  clearSheetResourceReconnectTimer()
  if (!sheetResourceSocket) {
    return
  }
  sheetResourceSocket.onopen = null
  sheetResourceSocket.onmessage = null
  sheetResourceSocket.onerror = null
  sheetResourceSocket.onclose = null
  sheetResourceSocket.close()
  sheetResourceSocket = null
}

function scheduleSheetResourceReconnect(sheetId: number) {
  if (typeof window === 'undefined' || sheetResourceReconnectTimer || props.sheetId !== sheetId) {
    return
  }
  const delay = Math.min(30_000, 1000 * (2 ** Math.min(sheetResourceReconnectAttempt, 5)))
  sheetResourceReconnectAttempt += 1
  sheetResourceReconnectTimer = window.setTimeout(() => {
    sheetResourceReconnectTimer = null
    if (props.sheetId === sheetId) {
      connectSheetResourceSocket({ reconnect: true })
    }
  }, delay)
}

function getSheetResourceSocketUrl(sheetId: number) {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${protocol}//${window.location.host}/api/note-sheets/ws/resources/sheet/${encodeURIComponent(String(sheetId))}`
}

function connectSheetResourceSocket(options: { reconnect?: boolean } = {}) {
  closeSheetResourceSocket()
  if (typeof window === 'undefined' || props.sheetId == null) {
    return
  }
  const socketSheetId = Number(props.sheetId)
  sheetResourceSocketCloseRequested = false
  clearSheetResourceReconnectTimer()
  const socket = new WebSocket(getSheetResourceSocketUrl(socketSheetId))
  sheetResourceSocket = socket
  socket.onopen = () => {
    if (sheetResourceSocket !== socket || props.sheetId !== socketSheetId) {
      return
    }
    sheetResourceReconnectAttempt = 0
    if (!options.reconnect || saveInFlight || cellPatchInFlight || isSheetLocallyDirty()) {
      return
    }
    void restoreInitialDocument({ preserveContent: false, reason: 'resource-socket-reconnect-open' })
  }
  socket.onmessage = (event) => {
    if (sheetResourceSocket !== socket || props.sheetId !== socketSheetId) {
      return
    }
    let message: Record<string, unknown>
    try {
      message = JSON.parse(String(event.data || '{}'))
    } catch {
      return
    }
    if (message.type !== 'resource-updated' || message.resource_type !== 'sheet') {
      return
    }
    const remoteVersion = Number(message.version || 0)
    if (!Number.isFinite(remoteVersion) || remoteVersion <= Number(sheetVersion.value || 1)) {
      return
    }
    invalidateSheetDocumentCache(socketSheetId, props.workbookId ?? null)
    if (saveInFlight || cellPatchInFlight) {
      return
    }
    if (message.client_instance_id === getSaveClientInstanceId()) {
      return
    }
    if (isSheetLocallyDirty()) {
      persistDraftDocument(buildCurrentDocument())
      invalidateSheetDocumentCache(socketSheetId, props.workbookId ?? null)
      ElMessage.info('工作表数据有新版本，本次单元格编辑将在保存时自动合并')
      return
    }
    void restoreInitialDocument({ preserveContent: false, reason: 'resource-socket-message' })
  }
  socket.onerror = () => {
    socket.close()
  }
  socket.onclose = () => {
    if (sheetResourceSocket === socket) {
      sheetResourceSocket = null
    }
    if (!sheetResourceSocketCloseRequested && props.sheetId === socketSheetId) {
      scheduleSheetResourceReconnect(socketSheetId)
    }
  }
}

function waitForRemoteSaveIdle(timeoutMs = 10_000) {
  if (!saveInFlight) {
    return Promise.resolve(true)
  }

  const startedAt = Date.now()
  return new Promise<boolean>((resolve) => {
    const check = () => {
      if (!saveInFlight) {
        resolve(true)
        return
      }
      if (Date.now() - startedAt >= timeoutMs) {
        resolve(false)
        return
      }
      window.setTimeout(check, 50)
    }
    check()
  })
}

async function ensureColumnFilterStatsSourceClean() {
  if (!isSheetDataDirtyForColumnFilterStats()) {
    return true
  }
  if (!canPersistSheet.value || props.sheetId == null) {
    return false
  }

  if (saveTimer) {
    await flushRemoteSave()
  }
  if (saveInFlight) {
    await waitForRemoteSaveIdle()
  }
  if (saveTimer) {
    await flushRemoteSave()
  }
  if (saveInFlight) {
    await waitForRemoteSaveIdle()
  }
  return !isSheetDataDirtyForColumnFilterStats()
}

async function loadColumnFilterGlobalOptions(columnIndex: number, header: string) {
  const { sheetId, workbookId } = props
  if (sheetId == null || !canReadSheet.value) {
    return
  }

  const account = userStore.getGeneration()
  const requestSeq = ++columnFilterOptionRequestSeq
  const current = () => props.sheetId === sheetId && props.workbookId === workbookId
    && userStore.getGeneration() === account && canReadSheet.value && requestSeq === columnFilterOptionRequestSeq
    && columnFilterPopover.value.visible && columnFilterPopover.value.columnIndex === columnIndex
    && columnFilterPopover.value.header === header
  const cachedEntry = !isSheetDataDirtyForColumnFilterStats()
    ? getCachedColumnFilterGlobalOptions(columnIndex)
    : null
  if (cachedEntry) {
    applyColumnFilterGlobalOptionsEntry(cachedEntry)
    return
  }

  columnFilterPopover.value.globalOptions = []
  columnFilterPopover.value.globalOptionTotalRows = 0
  columnFilterPopover.value.globalOptionsLoaded = false
  columnFilterPopover.value.globalOptionsLoading = true
  columnFilterPopover.value.globalOptionsError = ''

  try {
    const sourceClean = await ensureColumnFilterStatsSourceClean()
    if (!current()) return
    if (!sourceClean) {
      throw new Error('dirty')
    }
    const freshCachedEntry = getCachedColumnFilterGlobalOptions(columnIndex)
    if (freshCachedEntry) {
      applyColumnFilterGlobalOptionsEntry(freshCachedEntry)
      return
    }

    const version = sheetVersion.value
    const result = await fetchNoteSheetColumnOptions(sheetId, { columnIndex, workbookId })
    if (!current()) return
    if (sheetVersion.value !== version) {
      columnFilterPopover.value.globalOptionsError = 'failed'
      return
    }

    const entry = {
      options: normalizeColumnFilterGlobalOptions(result.options),
      totalRows: Math.max(0, Number(result.total_rows) || 0),
      sheetVersion: version,
    }
    setCachedColumnFilterGlobalOptions(columnIndex, entry)
    applyColumnFilterGlobalOptionsEntry(entry)
  } catch {
    if (current()) columnFilterPopover.value.globalOptionsError = 'failed'
  } finally {
    if (current()) columnFilterPopover.value.globalOptionsLoading = false
  }
}

function openColumnFilterPopover(columnIndex: number, anchorRect: DOMRect) {
  const header = columnHeaders.value[columnIndex]
  if (!header || !canReadSheet.value || !isColumnFilterEnabled(columnIndex)) {
    closeColumnFilterPopover()
    return
  }

  columnFilterOptionRequestSeq += 1
  const optionMode = isColumnFilterOptionMode(columnIndex)
  const dateMode = isColumnFilterDateMode(columnIndex)
  const numberMode = isColumnFilterNumberMode(columnIndex)
  columnFilterPopover.value.visible = true
  columnFilterPopover.value.columnIndex = columnIndex
  columnFilterPopover.value.header = header
  columnFilterPopover.value.globalOptions = []
  columnFilterPopover.value.globalOptionTotalRows = 0
  columnFilterPopover.value.globalOptionsLoaded = false
  columnFilterPopover.value.globalOptionsLoading = false
  columnFilterPopover.value.globalOptionsError = ''
  const state = getColumnFilterState(header)
  columnFilterPopover.value.draftQuery = dateMode || numberMode ? '' : state.query
  columnFilterPopover.value.draftExcludedValues = optionMode
    ? [...state.excludedValues]
    : []
  columnFilterPopover.value.draftDateRange = dateMode
    ? getColumnFilterDateDraftRange(state)
    : []
  columnFilterPopover.value.draftNumberOperator = numberMode
    ? state.numberOperator
    : DEFAULT_COLUMN_FILTER_NUMBER_OPERATOR
  columnFilterPopover.value.draftNumberValue = numberMode ? state.numberValue : ''
  columnFilterPopover.value.draftNumberValueTo = numberMode ? state.numberValueTo : ''
  bindColumnFilterPopoverPosition(anchorRect)
  if (optionMode && effectivePaginationEnabled.value) {
    void loadColumnFilterGlobalOptions(columnIndex, header)
  }
}

function applyColumnFilterPopover() {
  const { header, columnIndex } = columnFilterPopover.value
  if (!header || !canReadSheet.value || columnIndex == null || columnHeaders.value[columnIndex] !== header) {
    closeColumnFilterPopover()
    return
  }

  const dateMode = columnIndex != null && isColumnFilterDateMode(columnIndex)
  const numberMode = columnIndex != null && isColumnFilterNumberMode(columnIndex)
  const query = dateMode || numberMode ? '' : normalizeColumnFilterQuery(columnFilterPopover.value.draftQuery)
  const excludedValues = columnIndex != null && isColumnFilterOptionMode(columnIndex)
    ? columnFilterPopover.value.draftExcludedValues
    : []
  const { dateStart, dateEnd } = dateMode
    ? normalizeColumnFilterDateRange(columnFilterPopover.value.draftDateRange)
    : { dateStart: '', dateEnd: '' }
  const { numberOperator, numberValue, numberValueTo } = numberMode
    ? normalizeColumnFilterNumberState({
      numberOperator: columnFilterPopover.value.draftNumberOperator,
      numberValue: columnFilterPopover.value.draftNumberValue,
      numberValueTo: columnFilterPopover.value.draftNumberValueTo,
    })
    : createEmptyColumnFilterNumberState()
  setColumnFilterState(header, {
    query,
    excludedValues,
    dateStart,
    dateEnd,
    numberOperator,
    numberValue,
    numberValueTo,
  })
  closeColumnFilterPopover()
}

function clearColumnFilterPopover() {
  const header = columnFilterPopover.value.header
  if (header && canReadSheet.value) {
    const nextFilters = { ...columnFilters.value }
    delete nextFilters[header]
    columnFilters.value = nextFilters
  }
  closeColumnFilterPopover()
}

function setColumnFilterPopoverOptionSelected(value: string, selected: boolean) {
  const normalizedValue = normalizeColumnFilterOptionValue(value)
  const excludedSet = new Set(columnFilterPopover.value.draftExcludedValues)
  if (selected) {
    excludedSet.delete(normalizedValue)
  } else {
    excludedSet.add(normalizedValue)
  }
  columnFilterPopover.value.draftExcludedValues = [...excludedSet]
}

function setColumnFilterPopoverOptionGroupSelected(group: ColumnFilterOptionGroupView, selected: boolean) {
  const excludedSet = new Set(columnFilterPopover.value.draftExcludedValues)
  group.children.forEach((option) => {
    const normalizedValue = normalizeColumnFilterOptionValue(option.value)
    if (selected) {
      excludedSet.delete(normalizedValue)
    } else {
      excludedSet.add(normalizedValue)
    }
  })
  columnFilterPopover.value.draftExcludedValues = [...excludedSet]
}

function toggleColumnFilterOptionGroup(groupKey: string) {
  const nextExpanded = new Set(expandedColumnFilterOptionGroups.value)
  if (nextExpanded.has(groupKey)) {
    nextExpanded.delete(groupKey)
  } else {
    nextExpanded.add(groupKey)
  }
  expandedColumnFilterOptionGroups.value = nextExpanded
}

function selectAllColumnFilterOptions() {
  columnFilterPopover.value.draftExcludedValues = []
}

function invertColumnFilterOptions() {
  columnFilterPopover.value.draftExcludedValues = columnFilterPopoverOptions.value
    .filter((option) => option.selected)
    .map((option) => option.value)
}

function selectColumnFilterDuplicateOptions() {
  columnFilterPopover.value.draftExcludedValues = columnFilterPopoverOptions.value
    .filter((option) => option.count <= 1)
    .map((option) => option.value)
}

function selectColumnFilterUniqueOptions() {
  columnFilterPopover.value.draftExcludedValues = columnFilterPopoverOptions.value
    .filter((option) => option.count !== 1)
    .map((option) => option.value)
}

function setColumnFilterDateShortcut(shortcut: 'today' | 'this_month' | 'this_year') {
  const now = new Date()
  let start = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  let end = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  if (shortcut === 'this_month') {
    start = new Date(now.getFullYear(), now.getMonth(), 1)
    end = new Date(now.getFullYear(), now.getMonth() + 1, 0)
  } else if (shortcut === 'this_year') {
    start = new Date(now.getFullYear(), 0, 1)
    end = new Date(now.getFullYear(), 11, 31)
  }
  columnFilterPopover.value.draftDateRange = [
    formatDateInputValue(start),
    formatDateInputValue(end),
  ]
}

function handleGlobalMouseDown(event: MouseEvent) {
  const target = event.target as Node | null
  if (target && isFormulaReferenceEditableMouseTarget(target)) {
    clearFormulaReferenceReplacementSpan()
  }

  if (sheetWorkspaceViewLinkMenu.value.visible) {
    closeSheetWorkspaceViewLinkMenu()
  }

  const targetElement = target instanceof HTMLElement
    ? target
    : target?.parentElement instanceof HTMLElement
      ? target.parentElement
      : null
  const insideRichTextInlineToolbar = !!targetElement?.closest('.sheet-rich-text-inline-toolbar, .standard-color-picker-popover')
  const insideRichTextContentEditor = !!targetElement?.closest('.sheet-rich-text-cell-editor')
  if (
    richTextContentEditor.value.visible
    && !insideRichTextContentEditor
    && !insideRichTextInlineToolbar
  ) {
    closeRichTextContentEditor({ save: true })
  }
  if (
    richTextInlineToolbar.value.visible
    && !insideRichTextInlineToolbar
    && !activeRichTextInlineToolbarColorField.value
  ) {
    hideRichTextInlineToolbar({ force: true })
  }

  if (columnFilterPopover.value.visible && !targetElement?.closest('.sheet-column-filter-popover')) closeColumnFilterPopover()
  if (columnNotePopover.value.visible && !targetElement?.closest('.sheet-column-note-popover')) closeColumnNotePopover()
}

function resetWorkspaceState() {
  finishSheetRenderEnhancement()
  loadedSheetContentIdentity = ''
  resetHotInitialGridRowsLoaded()
  resetLocalUndoHistory()
  clearEditingColumnState()
  clearFormulaBarSelection()
  clearColumnMarkerSelection()
  clearRowMarkerSelectionAnchor()
  clearSheetHeaderSelection()
  hasContextMenuFallbackSelection.value = false
  sheetContentReady.value = false
  sheetLoadErrorText.value = ''
  closeColumnNotePopover()
  columnHeaders.value = [...DEFAULT_SHEET_COLUMNS]
  headerGroups.value = []
  mergedCells.value = []
  columnConfigs.value = {}
  workbookDefinedNames.value = []
  sheetDefinedNames.value = []
  definedNameWorksheetScopes.value = []
  definedNameDraftRows.value = []
  definedNamesError.value = ''
  definedNamesDialogVisible.value = false
  sheetHeaderPrefixRows.value = []
  cellMeta.value = {}
  columnEntityIds.value = []
  headerRowEntityIds.value = []
  dataRowEntityIds.value = []
  entityCells.value = {}
  attendanceCourseScriptStatuses.value = {}
  remoteAccessCapabilities.value = null
  sheetViewSettings.value = createDefaultSheetViewSettings(getDefaultSheetHeightMode())
  columnWidths.value = DEFAULT_SHEET_COLUMNS.map((header) => getAdaptiveColumnWidth(header))
  rows.value = [createEmptyRow(DEFAULT_SHEET_COLUMNS.length)]
  loadedDocumentDataRowCount.value = 0
  sheetTitle.value = '未命名表格'
  sheetVersion.value = 0
  sheetWorkbookItems.value = []
  studentLookupGroup.value = ''
  studentLookupStudentKey.value = ''
  unfilteredTotalRowCount.value = 0
  pendingDeletedPageRowIndexes.value = []
  closeSheetSettings()
  sheetSettingsColumnFilterDraft.value = {}
  columnFilters.value = {}
  closeColumnFilterPopover()
  closeExcelImportDialog(true)
  closeRowDetailDialog()
  resetUserMatchContext()
  clearClockinLinkDetectionRunPollTimer()
  clockinLinkDetectionRunStatus.value = null
  sheetCellActionRunning.value = null
  attendanceWjxAiPrecheckRunning.value = false
  closeSheetWorkspaceViewLinkMenu()
  columnSettingsDialogVisible.value = false
  columnSettingsColumnIndex.value = null
  columnSettingsSelectionBounds.value = null
  closeCellLinkDialog()
  cellStyleDialogVisible.value = false
  cellStyleDialogCells.value = []
  cellStyleDraft.value = {
    cell_type: '',
    background_color: '',
    text_color: '',
    font_family: '',
    font_size: null,
    text_align: '',
    vertical_align: '',
  }
  cellStyleDraftTouched.value = {
    cell_type: false,
    background_color: false,
    text_color: false,
    font_family: false,
    font_size: false,
    text_align: false,
    vertical_align: false,
  }
  columnSettingsDraft.value = {
    value_type: 'text',
    text_rule: 'none',
    value_mode: 'free',
    filter_enabled: false,
    display_format: '',
    allow_empty: true,
    display_mode: DEFAULT_COLUMN_DISPLAY_MODE,
    align: DEFAULT_COLUMN_TEXT_ALIGN,
    trim_whitespace: true,
    duplicate_value_highlight: false,
    hash_color_mode: 'none',
    hash_color_tone: 'light',
    width_mode: 'adaptive',
    width_value: 120,
    font_family: 'default',
    font_size: DEFAULT_COLUMN_FONT_SIZE,
  }
}

function normalizeCellValue(value: unknown): string {
  const inlineCell = coerceInlineCellRecord(value)
  if (inlineCell) {
    for (const key of ['value', 'text', 'title', 'label', 'name']) {
      if (Object.prototype.hasOwnProperty.call(inlineCell, key)) {
        return normalizeCellValue(inlineCell[key])
      }
    }
    const link = normalizeCellLink(inlineCell.link)
    if (link) {
      return link.title || link.url
    }
    return ''
  }
  return value == null ? '' : String(value)
}

function normalizeMultiTextValue(value: unknown) {
  const raw = normalizeCellValue(value).trim()
  if (!raw || isFormulaExpression(raw)) {
    return raw
  }
  return raw
    .split(MULTI_TEXT_ITEM_SEPARATOR_RE)
    .map((item) => item.trim())
    .filter(Boolean)
    .join(', ')
}


function normalizeCssColor(value: unknown) {
  if (typeof value !== 'string') {
    return ''
  }
  return value.trim().slice(0, 64)
}

function createFallbackHeader(index: number) {
  return DEFAULT_SHEET_COLUMNS[index] ?? `${CUSTOM_COLUMN_PREFIX}${index + 1}`
}

function ensureUniqueHeaderName(value: string, used: Set<string>) {
  let candidate = value.trim()
  if (!candidate) {
    candidate = `${CUSTOM_COLUMN_PREFIX}${used.size + 1}`
  }

  if (!used.has(candidate)) {
    used.add(candidate)
    return candidate
  }

  let suffix = 2
  while (used.has(`${candidate}${suffix}`)) {
    suffix += 1
  }

  const uniqueValue = `${candidate}${suffix}`
  used.add(uniqueValue)
  return uniqueValue
}

function normalizeHeaders(source: unknown): string[] {
  if (!Array.isArray(source) || !source.length) {
    return [...DEFAULT_SHEET_COLUMNS]
  }

  const used = new Set<string>()
  return source.map((item, index) => ensureUniqueHeaderName(
    normalizeCellValue(item).trim() || createFallbackHeader(index),
    used,
  ))
}

function normalizeHeaderGroupCell(source: unknown, remainingColumnCount: number): SheetHeaderGroupCell | null {
  if (remainingColumnCount <= 0) {
    return null
  }

  if (typeof source === 'string' || typeof source === 'number') {
    return { label: normalizeCellValue(source), colspan: 1 }
  }

  if (!source || typeof source !== 'object') {
    return null
  }

  const record = source as Record<string, unknown>
  const label = normalizeCellValue(record.label)
  const rawColspan = Number(record.colspan)
  const colspan = Number.isInteger(rawColspan) && rawColspan > 0
    ? Math.min(rawColspan, remainingColumnCount)
    : 1
  const backgroundColor = normalizeCssColor(record.background_color)
  const textColor = normalizeCssColor(record.text_color)
  const cell: SheetHeaderGroupCell = { label, colspan }
  if (backgroundColor) {
    cell.background_color = backgroundColor
  }
  if (textColor) {
    cell.text_color = textColor
  }
  return cell
}

function normalizeHeaderGroups(source: unknown, columnCount: number): SheetHeaderGroupCell[][] {
  if (!Array.isArray(source) || columnCount <= 0) {
    return []
  }

  const normalizedRows: SheetHeaderGroupCell[][] = []
  for (const row of source) {
    if (!Array.isArray(row)) {
      continue
    }

    const normalizedRow: SheetHeaderGroupCell[] = []
    let remainingColumnCount = columnCount
    for (const cellSource of row) {
      const cell = normalizeHeaderGroupCell(cellSource, remainingColumnCount)
      if (!cell) {
        continue
      }
      normalizedRow.push(cell)
      remainingColumnCount -= cell.colspan ?? 1
      if (remainingColumnCount <= 0) {
        break
      }
    }

    if (remainingColumnCount > 0 && normalizedRow.length > 0) {
      normalizedRow.push({ label: '', colspan: remainingColumnCount })
    }
    if (normalizedRow.some((cell) => cell.label || cell.background_color || cell.text_color)) {
      normalizedRows.push(normalizedRow)
    }
  }

  return normalizedRows
}

function expandHeaderGroupsToSingleCellRows(groups: SheetHeaderGroupCell[][], columnCount: number) {
  return groups.map((row) => expandHeaderGroupLabels(row, columnCount).map((label) => ({ label, colspan: 1 })))
}

function getHeaderGroupMergeCells(groups: SheetHeaderGroupCell[][]) {
  const cells: SheetMergedCell[] = []
  groups.forEach((row, rowIndex) => {
    let columnIndex = 0
    row.forEach((cell) => {
      const colspan = Math.max(1, cell.colspan ?? 1)
      if (colspan > 1) {
        cells.push({
          row: rowIndex,
          col: columnIndex,
          rowspan: 1,
          colspan,
        })
      }
      columnIndex += colspan
    })
  })
  return cells
}

function createSingleCellHeaderGroupsFromGridRows(
  gridRows: SheetRow[],
  headerGroupRowCount: number,
  headers: string[],
) {
  return gridRows
    .slice(0, Math.max(0, headerGroupRowCount))
    .map((row) => normalizeRow(row, headers).map((label) => ({ label, colspan: 1 })))
}

function getNormalizedHeaderFieldLabels(gridRows: SheetRow[], headers: string[], fieldRowIndex: number) {
  const sourceRow = fieldRowIndex >= 0 ? gridRows[fieldRowIndex] : null
  const labels = normalizeRow(sourceRow ?? headers, headers)
  return labels.map((label, index) => normalizeCellValue(label || headers[index] || createFallbackHeader(index)))
}

function inferAttendanceHeaderGroupLabel(fieldLabels: string[]) {
  const labelSet = new Set(fieldLabels.map((label) => normalizeCellValue(label)).filter(Boolean))
  const hasAny = (...labels: string[]) => labels.some((label) => labelSet.has(label))
  const hasAll = (...labels: string[]) => labels.every((label) => labelSet.has(label))

  if (
    hasAll('分组', '学号')
    && hasAny('禅客', '商户订单号', '昵称', '姓名')
  ) {
    return '用户信息'
  }
  if (
    hasAll('完成视频数', '视频应返款', '打卡应返款', '总应返款')
    && hasAny('已返款', '订单金额', '当前应返款')
  ) {
    return '退款总计（每天晚上上21点更新数据）'
  }
  return ''
}

function inferBlankHeaderMergeLabel(
  gridRows: SheetRow[],
  headers: string[],
  merge: SheetMergedCell,
  fieldRowIndex: number,
) {
  const row = normalizeRow(gridRows[merge.row] ?? [], headers)
  for (let column = merge.col; column < merge.col + merge.colspan; column += 1) {
    const value = normalizeCellValue(row[column] ?? '')
    if (value) {
      return value
    }
  }

  const fieldLabels = getNormalizedHeaderFieldLabels(gridRows, headers, fieldRowIndex)
  return inferAttendanceHeaderGroupLabel(fieldLabels.slice(merge.col, merge.col + merge.colspan))
}

function repairBlankHeaderMergeAnchors(
  gridRows: SheetRow[],
  mergedCells: SheetMergedCell[],
  headers: string[],
  fieldRowIndex: number,
) {
  if (!gridRows.length || fieldRowIndex <= 0) {
    return gridRows
  }

  let changed = false
  const nextRows = gridRows.map((row) => normalizeRow(row, headers))
  mergedCells.forEach((merge) => {
    if (merge.row < 0 || merge.row >= fieldRowIndex || merge.rowspan !== 1 || merge.col < 0 || merge.col >= headers.length) {
      return
    }
    if (normalizeCellValue(nextRows[merge.row]?.[merge.col] ?? '')) {
      return
    }
    const inferredLabel = inferBlankHeaderMergeLabel(nextRows, headers, merge, fieldRowIndex)
    if (!inferredLabel) {
      return
    }
    nextRows[merge.row][merge.col] = inferredLabel
    changed = true
  })

  return changed ? nextRows : gridRows
}

function repairCoveredMergedCellValuesInGridRows(
  gridRows: SheetRow[],
  mergedCells: SheetMergedCell[],
  headers: string[],
) {
  if (!gridRows.length || !mergedCells.length || !headers.length) {
    return gridRows
  }

  let changed = false
  const nextRows = gridRows.map((row) => normalizeRow(row, headers))
  mergedCells.forEach((merge) => {
    if (
      merge.row < 0
      || merge.col < 0
      || merge.row >= nextRows.length
      || merge.col >= headers.length
      || (merge.rowspan <= 1 && merge.colspan <= 1)
    ) {
      return
    }

    const anchorValue = normalizeCellValue(nextRows[merge.row]?.[merge.col] ?? '')
    let coveredValue = ''
    for (let row = merge.row; row < merge.row + merge.rowspan && row < nextRows.length; row += 1) {
      for (let column = merge.col; column < merge.col + merge.colspan && column < headers.length; column += 1) {
        if (row === merge.row && column === merge.col) {
          continue
        }
        const value = normalizeCellValue(nextRows[row]?.[column] ?? '')
        if (value && !coveredValue) {
          coveredValue = value
        }
        if (value) {
          nextRows[row][column] = ''
          changed = true
        }
      }
    }

    if (!anchorValue && coveredValue) {
      nextRows[merge.row][merge.col] = coveredValue
      changed = true
    }
  })

  return changed ? nextRows : gridRows
}

function repairCoveredMergedCellValuesInDataRows(
  sourceRows: SheetRow[],
  mergedCells: SheetMergedCell[],
  headers: string[],
  dataStartRow: number,
) {
  if (!sourceRows.length || !mergedCells.length || !headers.length) {
    return sourceRows
  }

  const headerPlaceholders = Array.from(
    { length: Math.max(0, dataStartRow) },
    () => createEmptyRow(headers.length),
  )
  const gridRows = [
    ...headerPlaceholders,
    ...sourceRows.map((row) => normalizeRow(row, headers)),
  ]
  const repairedGridRows = repairCoveredMergedCellValuesInGridRows(gridRows, mergedCells, headers)
  if (repairedGridRows === gridRows) {
    return sourceRows
  }
  return trimTrailingBlankRows(repairedGridRows.slice(dataStartRow).map((row) => normalizeRow(row, headers)))
}

function mergeGridNoteRowIntoColumnConfigs(
  sourceConfigs: Record<string, SheetColumnConfig>,
  gridRows: SheetRow[],
  headers: string[],
  fieldRowIndex: number,
  dataStartRow: number,
  options: { overwrite?: boolean } = {},
) {
  const noteRowIndex = fieldRowIndex + 1
  if (noteRowIndex < 0 || noteRowIndex >= dataStartRow || noteRowIndex >= gridRows.length) {
    return sourceConfigs
  }

  const noteRow = normalizeRow(gridRows[noteRowIndex], headers)
  let changed = false
  const nextConfigs: Record<string, SheetColumnConfig> = { ...sourceConfigs }
  noteRow.forEach((value, columnIndex) => {
    const note = normalizeColumnNote(value)
    const header = headers[columnIndex]
    if (!note || !header) {
      return
    }

    const currentConfig = nextConfigs[header]
    const currentNote = normalizeColumnNote(currentConfig?.note)
    if ((!options.overwrite && currentNote) || currentNote === note) {
      return
    }

    nextConfigs[header] = { ...(currentConfig ?? {}), note }
    changed = true
  })

  return changed ? nextConfigs : sourceConfigs
}

function mergeRemoteStandardColumnConfigsIntoLocalDraft(
  localConfigs: Record<string, SheetColumnConfig>,
  remoteConfigs: Record<string, SheetColumnConfig>,
  headers: string[],
) {
  let changed = false
  const nextConfigs: Record<string, SheetColumnConfig> = { ...localConfigs }
  for (const header of headers) {
    if (!REGISTRATION_STANDARD_USER_ID_HEADERS.has(header)) {
      continue
    }
    const remoteConfig = remoteConfigs[header]
    if (!remoteConfig) {
      continue
    }
    const currentConfig = nextConfigs[header] ?? {}
    const nextConfig: SheetColumnConfig = { ...currentConfig }
    let headerChanged = false
    for (const key of ['header_background_color', 'header_text_color', 'font_family', 'width_mode', 'duplicate_value_highlight'] as const) {
      const value = remoteConfig[key]
      if (value === undefined || nextConfig[key] === value) {
        continue
      }
      nextConfig[key] = value as never
      headerChanged = true
    }
    if (headerChanged) {
      nextConfigs[header] = nextConfig
      changed = true
    }
  }
  return changed ? nextConfigs : localConfigs
}

function normalizeMergedCells(source: unknown, rowCount: number, columnCount: number) {
  if (!Array.isArray(source) || rowCount <= 0 || columnCount <= 0) {
    return []
  }

  const cells: SheetMergedCell[] = []
  const occupied = new Set<string>()
  for (const item of source) {
    if (!item || typeof item !== 'object') {
      continue
    }
    const record = item as Record<string, unknown>
    const row = normalizeNonNegativeInt(record.row, -1)
    const col = normalizeNonNegativeInt(record.col, -1)
    const rowspan = normalizePositivePageNumber(record.rowspan, 1)
    const colspan = normalizePositivePageNumber(record.colspan, 1)
    if (
      row < 0
      || col < 0
      || row >= rowCount
      || col >= columnCount
      || (rowspan <= 1 && colspan <= 1)
    ) {
      continue
    }

    const boundedRowspan = Math.min(rowspan, rowCount - row)
    const boundedColspan = Math.min(colspan, columnCount - col)
    let overlaps = false
    for (let rowOffset = 0; rowOffset < boundedRowspan && !overlaps; rowOffset += 1) {
      for (let columnOffset = 0; columnOffset < boundedColspan; columnOffset += 1) {
        if (occupied.has(`${row + rowOffset}:${col + columnOffset}`)) {
          overlaps = true
          break
        }
      }
    }
    if (overlaps) {
      continue
    }
    for (let rowOffset = 0; rowOffset < boundedRowspan; rowOffset += 1) {
      for (let columnOffset = 0; columnOffset < boundedColspan; columnOffset += 1) {
        occupied.add(`${row + rowOffset}:${col + columnOffset}`)
      }
    }
    cells.push({ row, col, rowspan: boundedRowspan, colspan: boundedColspan })
  }
  return cells
}

function getMergedCellsSourceRowCount(source: unknown) {
  if (!Array.isArray(source)) {
    return 0
  }
  return source.reduce((maxRow, item) => {
    if (!item || typeof item !== 'object') {
      return maxRow
    }
    const record = item as Record<string, unknown>
    const row = normalizeNonNegativeInt(record.row, -1)
    const rowspan = normalizePositivePageNumber(record.rowspan, 1)
    return row >= 0 ? Math.max(maxRow, row + rowspan) : maxRow
  }, 0)
}

function insertRowsIntoMergedCellSource(
  source: unknown,
  startRow: number,
  amount: number,
  rowCount: number,
  columnCount: number,
) {
  if (amount <= 0) {
    return normalizeMergedCells(source, rowCount, columnCount)
  }
  return normalizeMergedCells(source, rowCount, columnCount).map((cell) => {
    if (cell.row < startRow && startRow < cell.row + cell.rowspan) {
      return { ...cell, rowspan: cell.rowspan + amount }
    }
    return cell.row >= startRow ? { ...cell, row: cell.row + amount } : cell
  })
}

function shiftCellMetaRowKeys(source: unknown, rowDelta: number, columnCount: number) {
  const normalized = normalizeCellMetaMap(source, columnCount)
  if (rowDelta === 0) {
    return normalized
  }
  return shiftNormalizedCellMetaRowKeys(normalized, rowDelta)
}

function shiftNormalizedCellMetaRowKeys(source: SheetCellMetaMap, rowDelta: number) {
  const shifted: SheetCellMetaMap = {}
  for (const [key, meta] of Object.entries(source)) {
    const position = parseCellMetaKey(key)
    if (!position) {
      continue
    }
    shifted[createCellMetaKey(Math.max(0, position.row + rowDelta), position.column)] = meta
  }
  return shifted
}

function insertCellMetaRowKeys(source: unknown, startRow: number, amount: number, columnCount: number) {
  const normalized = normalizeCellMetaMap(source, columnCount)
  if (amount <= 0) {
    return normalized
  }
  return insertNormalizedCellMetaRowKeys(normalized, startRow, amount)
}

function insertNormalizedCellMetaRowKeys(source: SheetCellMetaMap, startRow: number, amount: number) {
  const shifted: SheetCellMetaMap = {}
  for (const [key, meta] of Object.entries(source)) {
    const position = parseCellMetaKey(key)
    if (!position) {
      continue
    }
    const row = position.row >= startRow ? position.row + amount : position.row
    shifted[createCellMetaKey(row, position.column)] = meta
  }
  return shifted
}

function createCellMetaKey(rowIndex: number, columnIndex: number) {
  return `${rowIndex}:${columnIndex}`
}

function parseCellMetaKey(key: string) {
  const match = key.match(/^(\d+):(\d+)$/)
  if (!match) {
    return null
  }

  return {
    row: Number(match[1]),
    column: Number(match[2]),
  }
}

function decodeInlineCellStringToken(value: string) {
  return value
    .replace(/\\'/g, "'")
    .replace(/\\"/g, '"')
    .replace(/\\\\/g, '\\')
}

function extractInlineCellStringField(source: string, field: string) {
  const pattern = new RegExp(`['"]${field}['"]\\s*:\\s*(?:'((?:\\\\'|[^'])*)'|"((?:\\\\"|[^"])*)")`)
  const match = source.match(pattern)
  if (!match) {
    return ''
  }
  return decodeInlineCellStringToken(match[1] ?? match[2] ?? '')
}

function parseInlineCellRecordString(source: string): Record<string, unknown> | null {
  const text = source.trim()
  if (!text.startsWith('{') || (!text.includes('value') && !text.includes('link'))) {
    return null
  }

  try {
    const parsed = JSON.parse(text)
    if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>
    }
  } catch {
    // Python repr strings from old saves are handled by field extraction below.
  }

  const value = extractInlineCellStringField(text, 'value')
  const url = extractInlineCellStringField(text, 'url')
  const title = extractInlineCellStringField(text, 'title')
  if (!value && !url && !title) {
    return null
  }

  const record: Record<string, unknown> = {}
  if (value) {
    record.value = value
  }
  if (url) {
    record.link = title ? { url, title } : { url }
  }
  return record
}

function coerceInlineCellRecord(source: unknown): Record<string, unknown> | null {
  if (source && typeof source === 'object' && !Array.isArray(source)) {
    return source as Record<string, unknown>
  }
  if (typeof source === 'string') {
    return parseInlineCellRecordString(source)
  }
  return null
}

function normalizeCellLink(source: unknown): SheetCellLink | null {
  const inlineRecord = coerceInlineCellRecord(source)
  if (inlineRecord && inlineRecord !== source && inlineRecord.link) {
    return normalizeCellLink(inlineRecord.link)
  }
  if (!inlineRecord) {
    return null
  }

  const record = inlineRecord
  const url = normalizeHyperlinkUrl(record.url)
  if (!url) {
    if (record.link) {
      return normalizeCellLink(record.link)
    }
    return null
  }

  const title = normalizeCellValue(record.title).trim()
  return title ? { url, title } : { url }
}

function normalizeCellActionType(value: unknown): SheetCellActionType | null {
  const normalized = normalizeCellValue(value).trim()
  return normalized in SHEET_CELL_ACTION_LABELS
    ? (normalized as SheetCellActionType)
    : null
}

function normalizeCellAction(source: unknown): SheetCellAction | null {
  if (typeof source === 'string') {
    const type = normalizeCellActionType(source)
    return type ? { type } : null
  }
  if (!source || typeof source !== 'object') {
    return null
  }

  const record = source as Record<string, unknown>
  const type = normalizeCellActionType(record.type ?? record.name)
  if (!type) {
    return null
  }

  const label = normalizeCellValue(record.label).trim()
  return label ? { type, label } : { type }
}

function normalizeCellFontFamily(value: unknown): CellFontFamily | '' {
  if (value === 'default' || value === 'monospace') {
    return value
  }
  return ''
}

function normalizeCellTextAlign(value: unknown): CellTextAlign | '' {
  if (value === 'left' || value === 'center' || value === 'right') {
    return value
  }
  return ''
}

function normalizeCellVerticalAlign(value: unknown): CellVerticalAlign | '' {
  if (value === 'top' || value === 'middle' || value === 'bottom') {
    return value
  }
  return ''
}

function normalizeCellFontSize(value: unknown): number | null {
  const numeric = Number(value)
  if (!Number.isFinite(numeric) || numeric <= 0) {
    return null
  }
  return Math.min(Math.round(numeric), MAX_COLUMN_FONT_SIZE)
}

function normalizeCellFormatType(value: unknown): CellFormatType | '' {
  if (value === 'normal' || value === 'rich_text') {
    return value
  }
  return ''
}

function normalizeStoredCellFormatType(value: unknown): StoredCellFormatType | null {
  return value === 'rich_text' ? 'rich_text' : null
}

function hasCellStyleValue(style: SheetCellStyle) {
  return Boolean(
    style.background_color
    || style.text_color
    || style.font_family
    || style.font_size
    || style.text_align
    || style.vertical_align,
  )
}

function normalizeCellStyle(source: unknown): SheetCellStyle | null {
  if (!source || typeof source !== 'object') {
    return null
  }

  const record = source as Record<string, unknown>
  const backgroundColor = normalizeCssColor(record.background_color)
  const textColor = normalizeCssColor(record.text_color)
  const fontFamily = normalizeCellFontFamily(record.font_family)
  const fontSize = normalizeCellFontSize(record.font_size)
  const textAlign = normalizeCellTextAlign(record.text_align)
  const verticalAlign = normalizeCellVerticalAlign(record.vertical_align)
  if (!backgroundColor && !textColor && !fontFamily && !fontSize && !textAlign && !verticalAlign) {
    return null
  }

  const style: SheetCellStyle = {}
  if (backgroundColor) {
    style.background_color = backgroundColor
  }
  if (textColor) {
    style.text_color = textColor
  }
  if (fontFamily) {
    style.font_family = fontFamily
  }
  if (fontSize) {
    style.font_size = fontSize
  }
  if (textAlign) {
    style.text_align = textAlign
  }
  if (verticalAlign) {
    style.vertical_align = verticalAlign
  }
  return style
}

function hasRichTextStyleValue(style: SheetRichTextStyle) {
  return Boolean(
    style.text_color
    || style.background_color
    || style.bold
    || style.italic
    || style.underline,
  )
}

function normalizeRichTextStyle(source: unknown): SheetRichTextStyle | null {
  if (!source || typeof source !== 'object') {
    return null
  }

  const record = source as Record<string, unknown>
  const textColor = normalizeCssColor(record.text_color)
  const backgroundColor = normalizeCssColor(record.background_color)
  const style: SheetRichTextStyle = {}
  if (textColor) {
    style.text_color = textColor
  }
  if (backgroundColor) {
    style.background_color = backgroundColor
  }
  if (record.bold === true) {
    style.bold = true
  }
  if (record.italic === true) {
    style.italic = true
  }
  if (record.underline === true) {
    style.underline = true
  }
  return hasRichTextStyleValue(style) ? style : null
}

function normalizeRichTextSpans(source: unknown, textLength?: number): SheetRichTextSpan[] {
  const sourceSpans = Array.isArray(source) ? source : []
  const hasLimit = Number.isFinite(textLength)
  const limit = hasLimit ? Math.max(0, Math.trunc(Number(textLength))) : 0
  const spans: SheetRichTextSpan[] = []

  sourceSpans.forEach((item) => {
    if (!item || typeof item !== 'object') {
      return
    }
    const record = item as Record<string, unknown>
    let start = Math.trunc(Number(record.start))
    let end = Math.trunc(Number(record.end))
    if (!Number.isInteger(start) || !Number.isInteger(end)) {
      return
    }
    start = Math.max(0, start)
    end = Math.max(0, end)
    if (hasLimit) {
      start = Math.min(start, limit)
      end = Math.min(end, limit)
    }
    if (end <= start) {
      return
    }
    const style = normalizeRichTextStyle(record.style)
    if (!style) {
      return
    }
    spans.push({ start, end, style })
  })

  return spans.sort((left, right) => left.start - right.start || left.end - right.end)
}

function normalizeRichText(source: unknown, textLength?: number): SheetRichText | null {
  if (!source || typeof source !== 'object') {
    return null
  }
  const spans = normalizeRichTextSpans((source as Record<string, unknown>).spans, textLength)
  return spans.length ? { spans } : null
}

function normalizeRichTextForText(source: unknown, text: string) {
  return normalizeRichText(source, text.length)
}

function normalizeCellMetaEntry(source: unknown): SheetCellMeta | null {
  const record = coerceInlineCellRecord(source)
  if (!record) {
    return null
  }

  const cellType = normalizeStoredCellFormatType(record.cell_type)
  const link = normalizeCellLink(record.link)
  const action = normalizeCellAction(record.action)
  const style = normalizeCellStyle(record.style)
  const richText = normalizeRichText(record.rich_text)
  if (!cellType && !link && !action && !style && !richText) {
    return null
  }

  const meta: SheetCellMeta = {}
  if (cellType || richText) {
    meta.cell_type = cellType ?? 'rich_text'
  }
  if (link) {
    meta.link = link
  }
  if (action) {
    meta.action = action
  }
  if (style) {
    meta.style = style
  }
  if (richText) {
    meta.rich_text = richText
  }
  return meta
}

function normalizeCellMetaMap(source: unknown, columnCount: number): SheetCellMetaMap {
  if (!source || typeof source !== 'object' || columnCount <= 0) {
    return {}
  }

  const normalized: SheetCellMetaMap = {}
  for (const [key, value] of Object.entries(source as Record<string, unknown>)) {
    const position = parseCellMetaKey(key)
    if (!position || position.column >= columnCount) {
      continue
    }

    const meta = normalizeCellMetaEntry(value)
    if (meta) {
      normalized[createCellMetaKey(position.row, position.column)] = meta
    }
  }
  return normalized
}

function stripCellLinkFromMeta(meta: SheetCellMeta | null | undefined): SheetCellMeta | null {
  if (!meta) {
    return null
  }
  const nextMeta: SheetCellMeta = { ...meta }
  delete nextMeta.link
  return Object.keys(nextMeta).length ? nextMeta : null
}

function stripCellLinksFromMetaMap(source: SheetCellMetaMap): SheetCellMetaMap {
  const nextMeta: SheetCellMetaMap = {}
  for (const [key, meta] of Object.entries(source)) {
    const stripped = stripCellLinkFromMeta(meta)
    if (stripped) {
      nextMeta[key] = stripped
    }
  }
  return nextMeta
}

function stripCellLinksFromEntityCellMap(source: SheetEntityCellMap): SheetEntityCellMap {
  const nextCells: SheetEntityCellMap = {}
  for (const [rowId, rowCells] of Object.entries(source)) {
    const nextRowCells: Record<string, SheetEntityCell> = {}
    for (const [columnId, cell] of Object.entries(rowCells)) {
      const nextCell: SheetEntityCell = { ...cell }
      delete nextCell.link
      if (Object.keys(nextCell).length) {
        nextRowCells[columnId] = nextCell
      }
    }
    if (Object.keys(nextRowCells).length) {
      nextCells[rowId] = nextRowCells
    }
  }
  return nextCells
}

let sheetEntityIdCounter = 0

function normalizeSheetEntityId(value: unknown) {
  return typeof value === 'string' ? value.trim().slice(0, 128) : ''
}

function createSheetEntityId(prefix: string) {
  sheetEntityIdCounter += 1
  return `${prefix}_${Date.now().toString(36)}_${sheetEntityIdCounter.toString(36)}`
}

function createFallbackSheetEntityId(prefix: string, index: number, seed = '') {
  const normalizedSeed = normalizeCellValue(seed).trim()
  const hash = stableHash32(`${prefix}:${index}:${normalizedSeed}`).toString(36)
  return `${prefix}_${index + 1}_${hash}`
}

function ensureUniqueSheetEntityId(candidate: string, used: Set<string>, prefix: string) {
  const base = candidate || createSheetEntityId(prefix)
  if (!used.has(base)) {
    used.add(base)
    return base
  }

  let suffix = 2
  while (used.has(`${base}_${suffix}`)) {
    suffix += 1
  }
  const uniqueId = `${base}_${suffix}`
  used.add(uniqueId)
  return uniqueId
}

function normalizeSheetEntityRowKind(value: unknown): SheetEntityRowKind | null {
  return value === 'header_group' || value === 'field' || value === 'field_note' || value === 'data'
    ? value
    : null
}

function getSheetEntityRowKind(rowIndex: number, fieldRowIndex: number, dataStartRow: number): SheetEntityRowKind {
  if (rowIndex >= dataStartRow) {
    return 'data'
  }
  if (rowIndex === fieldRowIndex) {
    return 'field'
  }
  if (rowIndex > fieldRowIndex) {
    return 'field_note'
  }
  return 'header_group'
}

function normalizeEntityCellEntry(source: unknown): SheetEntityCell | null {
  if (!source || typeof source !== 'object') {
    return null
  }

  const record = source as Record<string, unknown>
  const value = normalizeCellValue(record.value)
  const meta = normalizeCellMetaEntry(record)
  const cell: SheetEntityCell = { ...(meta ?? {}) }
  if (isFormulaExpression(value)) {
    delete cell.cell_type
    delete cell.rich_text
  }
  if (value) {
    cell.value = value
  }
  return Object.keys(cell).length ? cell : null
}

function normalizeEntityCellMap(source: unknown): SheetEntityCellMap {
  if (!source || typeof source !== 'object') {
    return {}
  }

  const normalized: SheetEntityCellMap = {}
  for (const [rawRowId, rawCells] of Object.entries(source as Record<string, unknown>)) {
    const rowId = normalizeSheetEntityId(rawRowId)
    if (!rowId || !rawCells || typeof rawCells !== 'object') {
      continue
    }

    const rowCells: Record<string, SheetEntityCell> = {}
    for (const [rawColumnId, rawCell] of Object.entries(rawCells as Record<string, unknown>)) {
      const columnId = normalizeSheetEntityId(rawColumnId)
      if (!columnId) {
        continue
      }
      const cell = normalizeEntityCellEntry(rawCell)
      if (cell) {
        rowCells[columnId] = cell
      }
    }
    if (Object.keys(rowCells).length) {
      normalized[rowId] = rowCells
    }
  }
  return normalized
}

function getEntityCellMeta(cell: SheetEntityCell | null | undefined): SheetCellMeta | null {
  return normalizeCellMetaEntry(cell ?? null)
}

function mergeCellMetaEntries(
  baseMeta: SheetCellMeta | null | undefined,
  overlayMeta: SheetCellMeta | null | undefined,
): SheetCellMeta | null {
  if (!baseMeta && !overlayMeta) {
    return null
  }
  return normalizeCellMetaEntry({
    ...(baseMeta ?? {}),
    ...(overlayMeta ?? {}),
  })
}

function reconcileHeaderEntityCellMeta(
  normalizedMeta: SheetCellMeta | null | undefined,
  existingMeta: SheetCellMeta | null | undefined,
) {
  const mergedMeta = mergeCellMetaEntries(normalizedMeta, existingMeta)
  if (!mergedMeta) {
    return null
  }
  const nextMeta: SheetCellMeta = { ...mergedMeta }
  if (normalizedMeta?.action) {
    nextMeta.action = normalizedMeta.action
  } else {
    delete nextMeta.action
  }
  return normalizeCellMetaEntry(nextMeta)
}

function replaceEntityCellMeta(entry: SheetEntityCell, meta: SheetCellMeta | null): SheetEntityCell {
  const nextEntry = { ...entry }
  delete nextEntry.link
  delete nextEntry.action
  delete nextEntry.style
  delete nextEntry.cell_type
  delete nextEntry.rich_text
  if (meta?.cell_type) {
    nextEntry.cell_type = meta.cell_type
  }
  if (meta?.link) {
    nextEntry.link = meta.link
  }
  if (meta?.action) {
    nextEntry.action = meta.action
  }
  if (meta?.style) {
    nextEntry.style = meta.style
  }
  if (meta?.rich_text) {
    nextEntry.rich_text = meta.rich_text
  }
  return nextEntry
}

function normalizeEntityColumns(source: unknown, headers: string[]): SheetEntityColumn[] {
  const sourceColumns = Array.isArray(source) ? source : []
  const used = new Set<string>()
  return headers.map((header, index) => {
    const record = sourceColumns[index] && typeof sourceColumns[index] === 'object'
      ? sourceColumns[index] as Record<string, unknown>
      : null
    const sourceId = normalizeSheetEntityId(record?.id)
    const fallbackId = createFallbackSheetEntityId('col', index, header)
    return {
      id: ensureUniqueSheetEntityId(sourceId || fallbackId, used, 'col'),
      header,
    }
  })
}

function normalizeEntityRows(
  source: unknown,
  dataStartRow: number,
  fieldRowIndex: number,
  dataRowCount: number,
): SheetEntityRow[] {
  const sourceRows = Array.isArray(source) ? source : []
  const used = new Set<string>()
  const rowCount = Math.max(0, dataStartRow) + Math.max(0, dataRowCount)
  return Array.from({ length: rowCount }, (_, index) => {
    const record = sourceRows[index] && typeof sourceRows[index] === 'object'
      ? sourceRows[index] as Record<string, unknown>
      : null
    const kind = getSheetEntityRowKind(index, fieldRowIndex, dataStartRow)
    const sourceId = normalizeSheetEntityId(record?.id)
    const fallbackId = createFallbackSheetEntityId(kind === 'data' ? 'row' : kind, index)
    const row: SheetEntityRow = {
      id: ensureUniqueSheetEntityId(sourceId || fallbackId, used, kind === 'data' ? 'row' : kind),
      kind: normalizeSheetEntityRowKind(record?.kind) ?? kind,
    }
    if (record?.hidden === true) {
      row.hidden = true
    }
    return row
  })
}

function extractEntityCellForSave(value: unknown, meta: SheetCellMeta | null | undefined): SheetEntityCell | null {
  const normalizedValue = normalizeCellValue(value)
  const normalizedMeta = normalizeCellMetaEntry(meta ?? null)
  const cell: SheetEntityCell = { ...(normalizedMeta ?? {}) }
  if (isFormulaExpression(normalizedValue)) {
    delete cell.cell_type
    delete cell.rich_text
  } else if (cell.rich_text) {
    const normalizedRichText = normalizeRichTextForText(cell.rich_text, normalizedValue)
    if (normalizedRichText) {
      cell.rich_text = normalizedRichText
    } else {
      delete cell.rich_text
    }
  }
  if (normalizedValue) {
    cell.value = normalizedValue
  }
  return Object.keys(cell).length ? cell : null
}

function normalizeLegacySheetCellActionType(value: unknown): SheetCellActionType | null {
  const compactValue = normalizeLegacySheetCellActionLabel(normalizeCellValue(value))
  return LEGACY_SHEET_CELL_ACTION_LABEL_TYPES.get(compactValue) ?? null
}

function addLegacySheetCellActions(
  sourceMeta: SheetCellMetaMap,
  normalizedGridRows: SheetRow[],
  columnCount: number,
) {
  if (columnCount <= 0) {
    return sourceMeta
  }

  const pendingActions: Array<{ key: string, actionType: SheetCellActionType }> = []
  normalizedGridRows.forEach((row, rowIndex) => {
    row.forEach((value, columnIndex) => {
      const actionType = normalizeLegacySheetCellActionType(value)
      if (!actionType) {
        return
      }
      const key = createCellMetaKey(rowIndex, columnIndex)
      const currentMeta = sourceMeta[key]
      if (currentMeta?.action?.type === actionType) {
        return
      }
      if (currentMeta?.action?.type === SHEET_CELL_ACTION_SHEET_EXPORT) {
        return
      }
      pendingActions.push({ key, actionType })
    })
  })
  if (!pendingActions.length) {
    return sourceMeta
  }

  const nextMeta: SheetCellMetaMap = { ...sourceMeta }
  pendingActions.forEach(({ key, actionType }) => {
    nextMeta[key] = {
      ...(nextMeta[key] ?? {}),
      action: {
        type: actionType,
        label: SHEET_CELL_ACTION_LABELS[actionType],
      },
    }
  })
  return normalizeCellMetaMap(nextMeta, columnCount)
}

function pruneInvalidRegistrationHeaderActions(
  sourceMeta: SheetCellMetaMap,
  normalizedGridRows: SheetRow[],
  headers: string[],
  dataStartRow: number,
) {
  if (dataStartRow <= 0 || !Object.keys(sourceMeta).length) {
    return sourceMeta
  }

  let changed = false
  const nextMeta: SheetCellMetaMap = { ...sourceMeta }
  for (const [key, meta] of Object.entries(sourceMeta)) {
    const position = parseCellMetaKey(key)
    const action = meta?.action
    if (!position || !action || position.row >= dataStartRow) {
      continue
    }
    if (
      action.type !== SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT
      && action.type !== SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH
      && action.type !== SHEET_CELL_ACTION_REGISTRATION_USER_MATCH
      && action.type !== SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE
    ) {
      continue
    }
    if (
      isSheetCellActionAllowedInRows(
        action,
        position.row,
        position.column,
        headers,
        normalizedGridRows,
        dataStartRow,
      )
    ) {
      continue
    }

    const nextEntry = { ...meta }
    delete nextEntry.action
    if (Object.keys(nextEntry).length) {
      nextMeta[key] = nextEntry
    } else {
      delete nextMeta[key]
    }
    changed = true
  }

  return changed ? normalizeCellMetaMap(nextMeta, headers.length) : sourceMeta
}

function finalizeNormalizedSheetCellMeta(
  sourceMeta: SheetCellMetaMap,
  normalizedGridRows: SheetRow[],
  headers: string[],
  dataStartRow: number,
  normalizeTrace?: SheetPerfTrace | null,
) {
  const cellMetaWithLegacyActions = addLegacySheetCellActions(
    sourceMeta,
    normalizedGridRows,
    headers.length,
  )
  normalizeTrace?.mark('cell-meta-legacy-actions')
  const cellMetaWithPrunedRegistrationActions = pruneInvalidRegistrationHeaderActions(
    cellMetaWithLegacyActions,
    normalizedGridRows,
    headers,
    dataStartRow,
  )
  normalizeTrace?.mark('cell-meta-registration-pruned-actions')
  const cellMetaWithRegistrationAddAction = addDefaultRegistrationAddStudentAction(
    cellMetaWithPrunedRegistrationActions,
    normalizedGridRows,
    headers,
    dataStartRow,
  )
  normalizeTrace?.mark('cell-meta-registration-add-action')
  const cellMetaWithRegistrationUserMatchAction = addDefaultRegistrationUserMatchAction(
    cellMetaWithRegistrationAddAction,
    normalizedGridRows,
    headers,
    dataStartRow,
  )
  normalizeTrace?.mark('cell-meta-registration-user-match-action')
  const normalizedCellMeta = addDefaultRegistrationCompositeUpdateAction(
    cellMetaWithRegistrationUserMatchAction,
    normalizedGridRows,
    headers,
    dataStartRow,
  )
  normalizeTrace?.mark('cell-meta-registration-composite-action')
  return normalizedCellMeta
}

function cellMetaHasActionType(meta: SheetCellMeta | null | undefined, actionType: SheetCellActionType) {
  return meta?.action?.type === actionType
}

function hasNormalizedHeader(headers: string[], target: string) {
  return headers.some((header) => normalizeCellValue(header).trim() === target)
}

function getNormalizedHeaderValue(headers: string[], columnIndex: number) {
  return normalizeCellValue(headers[columnIndex] ?? '').trim()
}

function getHeaderGridCellTextFromRows(gridRows: SheetRow[], documentRow: number, columnIndex: number) {
  if (documentRow < 0 || documentRow >= gridRows.length) {
    return ''
  }
  return normalizeCellValue(gridRows[documentRow]?.[columnIndex] ?? '').trim()
}

function isActionCellTextCompatibleInRows(
  action: SheetCellAction,
  documentRow: number,
  columnIndex: number,
  gridRows: SheetRow[],
) {
  const text = getHeaderGridCellTextFromRows(gridRows, documentRow, columnIndex)
  return !text || normalizeLegacySheetCellActionType(text) === action.type
}

function canRestoreDefaultSheetCellActionInRows(
  targetActionType: SheetCellActionType,
  currentMeta: SheetCellMeta | null | undefined,
  documentRow: number,
  columnIndex: number,
  gridRows: SheetRow[],
) {
  if (currentMeta?.action?.type && currentMeta.action.type !== targetActionType) {
    return false
  }
  const cellText = getHeaderGridCellTextFromRows(gridRows, documentRow, columnIndex)
  return !cellText || normalizeLegacySheetCellActionType(cellText) === targetActionType
}

function resolveRegistrationOrderMatchHostHeader(headers: string[]) {
  if (hasNormalizedHeader(headers, '微信支付订单号')) {
    return '微信支付订单号'
  }
  return hasNormalizedHeader(headers, '错误手机号') ? '错误手机号' : ''
}

function isRegistrationActionHostColumnInHeaders(actionType: SheetCellActionType, columnIndex: number, headers: string[]) {
  const header = getNormalizedHeaderValue(headers, columnIndex)
  if (actionType === SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT) {
    return header === STUDENT_LOOKUP_SUBMITTED_AT_HEADER
  }
  if (actionType === SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH) {
    return header === resolveRegistrationOrderMatchHostHeader(headers)
  }
  if (actionType === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH) {
    return header === '用户ID'
  }
  if (actionType === SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE) {
    return header === '匹配得分'
  }
  return true
}

function isSheetCellActionAllowedInRows(
  action: SheetCellAction,
  documentRow: number,
  columnIndex: number,
  headers: string[],
  gridRows: SheetRow[],
  headerRowCount: number,
) {
  if (documentRow < 0 || columnIndex < 0) {
    return false
  }
  if (
    action.type === SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT
    || action.type === SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH
    || action.type === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH
    || action.type === SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE
  ) {
    return (
      documentRow < headerRowCount
      && isRegistrationActionHostColumnInHeaders(action.type, columnIndex, headers)
      && isActionCellTextCompatibleInRows(action, documentRow, columnIndex, gridRows)
    )
  }
  return true
}

function isSheetCellActionAllowedAt(action: SheetCellAction, documentRow: number, columnIndex: number) {
  return isSheetCellActionAllowedInRows(
    action,
    documentRow,
    columnIndex,
    columnHeaders.value,
    sheetGridRows.value,
    sheetHeaderRowCount.value,
  )
}

function addDefaultRegistrationAddStudentAction(
  sourceMeta: SheetCellMetaMap,
  normalizedGridRows: SheetRow[],
  headers: string[],
  dataStartRow: number,
) {
  const submittedAtColumn = headers.findIndex((header) => normalizeCellValue(header).trim() === STUDENT_LOOKUP_SUBMITTED_AT_HEADER)
  if (
    submittedAtColumn < 0
    || !headers.some((header) => normalizeCellValue(header).trim() === '姓名')
  ) {
    return sourceMeta
  }

  const prefixRowCount = Math.min(Math.max(dataStartRow, 0), normalizedGridRows.length)
  const nextMeta: SheetCellMetaMap = { ...sourceMeta }
  for (let rowIndex = 0; rowIndex < prefixRowCount; rowIndex += 1) {
    const row = normalizedGridRows[rowIndex]
    const hasExcelImportAction = row.some((value, columnIndex) => {
      const key = createCellMetaKey(rowIndex, columnIndex)
      return (
        cellMetaHasActionType(nextMeta[key], SHEET_CELL_ACTION_EXCEL_IMPORT_RESET)
        || normalizeLegacySheetCellActionType(value) === SHEET_CELL_ACTION_EXCEL_IMPORT_RESET
      )
    })
    if (!hasExcelImportAction) {
      continue
    }

    const key = createCellMetaKey(rowIndex, submittedAtColumn)
    const currentMeta = nextMeta[key]
    if (!canRestoreDefaultSheetCellActionInRows(
      SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT,
      currentMeta,
      rowIndex,
      submittedAtColumn,
      normalizedGridRows,
    )) {
      return sourceMeta
    }
    if (currentMeta?.action?.type === SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT) {
      return sourceMeta
    }
    nextMeta[key] = {
      ...(currentMeta ?? {}),
      action: {
        type: SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT,
        label: SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT],
      },
    }
    return normalizeCellMetaMap(nextMeta, headers.length)
  }

  return sourceMeta
}

function addDefaultRegistrationCompositeUpdateAction(
  sourceMeta: SheetCellMetaMap,
  normalizedGridRows: SheetRow[],
  headers: string[],
  dataStartRow: number,
) {
  const scoreColumn = headers.findIndex((header) => normalizeCellValue(header).trim() === '匹配得分')
  if (
    scoreColumn < 0
    || !headers.some((header) => normalizeCellValue(header).trim() === '用户ID')
    || !headers.some((header) => normalizeCellValue(header).trim() === '微信支付订单号')
  ) {
    return sourceMeta
  }

  const prefixRowCount = Math.min(Math.max(dataStartRow, 0), normalizedGridRows.length)
  const nextMeta: SheetCellMetaMap = { ...sourceMeta }
  for (let rowIndex = 0; rowIndex < prefixRowCount; rowIndex += 1) {
    const row = normalizedGridRows[rowIndex]
    const hasRegistrationAction = row.some((value, columnIndex) => {
      const key = createCellMetaKey(rowIndex, columnIndex)
      const actionType = nextMeta[key]?.action?.type || normalizeLegacySheetCellActionType(value)
      return (
        actionType === SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH
        || actionType === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH
        || actionType === SHEET_CELL_ACTION_EXCEL_IMPORT_RESET
      )
    })
    if (!hasRegistrationAction) {
      continue
    }

    const key = createCellMetaKey(rowIndex, scoreColumn)
    const currentMeta = nextMeta[key]
    if (!canRestoreDefaultSheetCellActionInRows(
      SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE,
      currentMeta,
      rowIndex,
      scoreColumn,
      normalizedGridRows,
    )) {
      return sourceMeta
    }
    if (currentMeta?.action?.type === SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE) {
      return sourceMeta
    }
    nextMeta[key] = {
      ...(currentMeta ?? {}),
      action: {
        type: SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE,
        label: SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE],
      },
    }
    return normalizeCellMetaMap(nextMeta, headers.length)
  }

  return sourceMeta
}

function addDefaultRegistrationUserMatchAction(
  sourceMeta: SheetCellMetaMap,
  normalizedGridRows: SheetRow[],
  headers: string[],
  dataStartRow: number,
) {
  const userIdColumn = headers.findIndex((header) => normalizeCellValue(header).trim() === '用户ID')
  if (userIdColumn < 0 || !headers.some((header) => normalizeCellValue(header).trim() === '姓名')) {
    return sourceMeta
  }

  const prefixRowCount = Math.min(Math.max(dataStartRow, 0), normalizedGridRows.length)
  const nextMeta: SheetCellMetaMap = { ...sourceMeta }
  for (let rowIndex = 0; rowIndex < prefixRowCount; rowIndex += 1) {
    const row = normalizedGridRows[rowIndex]
    const hasRegistrationAction = row.some((value, columnIndex) => {
      const key = createCellMetaKey(rowIndex, columnIndex)
      const actionType = nextMeta[key]?.action?.type || normalizeLegacySheetCellActionType(value)
      return (
        actionType === SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH
        || actionType === SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE
        || actionType === SHEET_CELL_ACTION_EXCEL_IMPORT_RESET
      )
    })
    if (!hasRegistrationAction) {
      continue
    }

    const key = createCellMetaKey(rowIndex, userIdColumn)
    const currentMeta = nextMeta[key]
    if (!canRestoreDefaultSheetCellActionInRows(
      SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
      currentMeta,
      rowIndex,
      userIdColumn,
      normalizedGridRows,
    )) {
      return sourceMeta
    }
    if (currentMeta?.action?.type === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH) {
      return sourceMeta
    }
    nextMeta[key] = {
      ...(currentMeta ?? {}),
      action: {
        type: SHEET_CELL_ACTION_REGISTRATION_USER_MATCH,
        label: SHEET_CELL_ACTION_LABELS[SHEET_CELL_ACTION_REGISTRATION_USER_MATCH],
      },
    }
    return normalizeCellMetaMap(nextMeta, headers.length)
  }

  return sourceMeta
}

function splitColumnNoteLeadingLink(source: unknown) {
  const note = normalizeColumnNote(source)
  const match = note.match(/^链接[:：]\s*(https?:\/\/[^\s]+)\s*(?:\r?\n)?/i)
  if (!match) {
    return { note, link: null as SheetCellLink | null }
  }

  return {
    note: note.slice(match[0].length).trim(),
    link: normalizeCellLink({ url: match[1] }),
  }
}

function getColumnHeaderStyle(config: SheetColumnConfig | undefined): SheetHeaderCellStyle | null {
  if (!config?.header_background_color && !config?.header_text_color) {
    return null
  }
  return {
    background_color: config.header_background_color,
    text_color: config.header_text_color,
  }
}

function expandHeaderGroupStyles(row: SheetHeaderGroupCell[], columnCount: number): (SheetHeaderCellStyle | null)[] {
  const styles: (SheetHeaderCellStyle | null)[] = []
  for (const cell of row) {
    const colspan = Math.max(1, cell.colspan ?? 1)
    const style = cell.background_color || cell.text_color
      ? { background_color: cell.background_color, text_color: cell.text_color }
      : null
    for (let index = 0; index < colspan && styles.length < columnCount; index += 1) {
      styles.push(style)
    }
  }
  while (styles.length < columnCount) {
    styles.push(null)
  }
  return styles
}

function getTopHeaderThemeCells(groups: SheetHeaderGroupCell[][], headers: string[]): SheetHeaderThemeCell[] {
  const fallbackThemeCells = () => {
    const tokens = resolveStableVisualTokens(headers.map((header) => header.trim() || '列'))
    return headers.map((header, index) => ({
      seed: header.trim() || '列',
      hue: tokens[index]?.hue ?? null,
    }))
  }

  const topRow = groups[0]
  if (!topRow?.length) {
    return fallbackThemeCells()
  }

  const entries: Array<{ seed: string; colspan: number }> = []
  let columnIndex = 0
  for (const cell of topRow) {
    const colspan = Math.max(1, cell.colspan ?? 1)
    const seed = cell.label.trim() || headers[columnIndex]?.trim() || '列'
    entries.push({ seed, colspan })
    columnIndex += colspan
  }

  while (columnIndex < headers.length) {
    const seed = headers[columnIndex]?.trim() || '列'
    entries.push({ seed, colspan: 1 })
    columnIndex += 1
  }

  const tokens = resolveStableVisualTokens(entries.map((entry) => entry.seed), {
    minAdjacentHueDistance: HEADER_THEME_MIN_ADJACENT_HUE_DISTANCE,
    minHueDistance: HEADER_THEME_MIN_USED_HUE_DISTANCE,
  })
  const themeCells: SheetHeaderThemeCell[] = []
  entries.forEach((entry, index) => {
    const hue = tokens[index]?.hue ?? null
    for (let offset = 0; offset < entry.colspan && themeCells.length < headers.length; offset += 1) {
      themeCells.push({ seed: entry.seed, hue })
    }
  })

  return themeCells.length ? themeCells : fallbackThemeCells()
}

function getAutoHeaderStyle(themeCell: SheetHeaderThemeCell, level: number, depth: number): SheetHeaderCellStyle | null {
  const normalizedSeed = themeCell.seed.trim()
  if (!normalizedSeed || themeCell.hue == null) {
    return null
  }

  const hue = themeCell.hue
  const denominator = Math.max(depth - 1, 1)
  const lightness = Math.min(96, Math.round(84 + (level / denominator) * 10))
  const saturation = Math.max(44, 62 - level * 4)
  return {
    background_color: `hsl(${hue} ${saturation}% ${lightness}%)`,
    text_color: '#111827',
  }
}

function resolveHeaderStyleRow(
  explicitStyles: (SheetHeaderCellStyle | null)[],
  themeCells: SheetHeaderThemeCell[],
  level: number,
  depth: number,
  useAutoTheme: boolean,
) {
  return themeCells.map((themeCell, index) => {
    const explicitStyle = explicitStyles[index]
    if (!useAutoTheme) {
      return explicitStyle
    }

    const autoStyle = getAutoHeaderStyle(themeCell, level, depth)
    if (!autoStyle) {
      return explicitStyle
    }
    if (!explicitStyle) {
      return autoStyle
    }
    return {
      background_color: explicitStyle.background_color || autoStyle.background_color,
      text_color: explicitStyle.text_color || autoStyle.text_color,
    }
  })
}

function getLightHeaderBackgroundColor(value: unknown) {
  const color = normalizeCssColor(value)
  return color ? `color-mix(in srgb, ${color} 38%, white)` : ''
}

function getNearestGroupHeaderStyle(
  groupStyleRows: (SheetHeaderCellStyle | null)[][],
  column: number,
) {
  for (let rowIndex = groupStyleRows.length - 1; rowIndex >= 0; rowIndex -= 1) {
    const style = groupStyleRows[rowIndex]?.[column]
    if (style?.background_color || style?.text_color) {
      return style
    }
  }
  return null
}

function resolveFieldHeaderStyleRow(
  fieldStyles: (SheetHeaderCellStyle | null)[],
  groupStyleRows: (SheetHeaderCellStyle | null)[][],
) {
  if (!groupStyleRows.length) {
    return fieldStyles
  }
  return fieldStyles.map((fieldStyle, column) => {
    const groupStyle = getNearestGroupHeaderStyle(groupStyleRows, column)
    const backgroundColor = getLightHeaderBackgroundColor(groupStyle?.background_color)
    if (!backgroundColor) {
      return fieldStyle
    }
    return {
      background_color: backgroundColor,
      text_color: fieldStyle?.text_color || groupStyle?.text_color,
    }
  })
}

function getNearestGridGroupHeaderStyle(column: number) {
  for (let row = columnHeaderLevel.value - 1; row >= 0; row -= 1) {
    const documentRow = getDocumentGridRowIndex(row)
    const merge = findStoredMergedCellAtDocumentCell(documentRow, column)
    const anchorDocumentRow = merge?.row ?? documentRow
    const anchorColumn = merge?.col ?? column
    const cellStyle = getCellStyleAt(anchorDocumentRow, anchorColumn)
    if (cellStyle?.background_color || cellStyle?.text_color) {
      return {
        background_color: cellStyle.background_color,
        text_color: cellStyle.text_color,
      }
    }
    const computedStyle = nestedHeaderStyleRows.value[row]?.[column]
    if (computedStyle?.background_color || computedStyle?.text_color) {
      return computedStyle
    }
  }
  return null
}

function findStoredMergedCellAtDocumentCell(documentRow: number, columnIndex: number) {
  return normalizeMergedCells(
    mergedCells.value,
    Math.max(sheetHeaderRowCount.value + totalRowCount.value, sheetGridRows.value.length),
    columnHeaders.value.length,
  ).find((cell) => (
    documentRow >= cell.row
    && documentRow < cell.row + cell.rowspan
    && columnIndex >= cell.col
    && columnIndex < cell.col + cell.colspan
  )) ?? null
}

function resolveGridFieldHeaderStyle(column: number, fieldStyle: SheetHeaderCellStyle | null) {
  const groupStyle = getNearestGridGroupHeaderStyle(column)
  const backgroundColor = getLightHeaderBackgroundColor(groupStyle?.background_color)
  if (!backgroundColor) {
    return fieldStyle
  }
  return {
    background_color: backgroundColor,
    text_color: fieldStyle?.text_color || groupStyle?.text_color,
  }
}

function normalizeColumnDisplayMode(value: unknown): ColumnDisplayMode {
  return value === 'wrap' ? 'wrap' : DEFAULT_COLUMN_DISPLAY_MODE
}

function normalizeColumnTextAlign(value: unknown): ColumnTextAlign {
  if (value === 'left' || value === 'center' || value === 'right') {
    return value
  }
  return DEFAULT_COLUMN_TEXT_ALIGN
}

function normalizeColumnValueType(value: unknown): ColumnValueType {
  if (value === 'multi_text' || value === 'number' || value === 'percent' || value === 'date') {
    return value
  }
  return 'text'
}

function normalizeColumnBaseType(value: unknown): ColumnBaseType {
  if (value === 'number' || value === 'time') {
    return value
  }
  return 'text'
}

function normalizeColumnTextRule(value: unknown, valueType: ColumnValueType = 'text'): ColumnTextRule {
  if (valueType !== 'text') {
    return 'none'
  }
  if (value === 'phone' || value === 'id_card') {
    return value
  }
  return 'none'
}

function normalizeColumnTextRuleFromRecord(record: Record<string, unknown>, valueType: ColumnValueType) {
  if (record.value_type === 'phone') {
    return normalizeColumnTextRule('phone', valueType)
  }
  return normalizeColumnTextRule(record.text_rule, valueType)
}

function normalizeColumnValueMode(value: unknown): ColumnValueMode {
  if (value === 'fixed_options' || value === 'fixed') {
    return 'fixed_options'
  }
  return 'free'
}

function getColumnBaseType(config: Pick<ColumnSettingsDraft, 'value_type'>): ColumnBaseType {
  const valueType = normalizeColumnValueType(config.value_type)
  if (valueType === 'number' || valueType === 'percent') {
    return 'number'
  }
  if (valueType === 'date') {
    return 'time'
  }
  return 'text'
}

function getColumnSubType(config: Pick<ColumnSettingsDraft, 'value_type' | 'text_rule'>): ColumnSubType {
  const valueType = normalizeColumnValueType(config.value_type)
  const textRule = normalizeColumnTextRule(config.text_rule, valueType)
  if (valueType === 'multi_text') {
    return 'multi_text'
  }
  if (valueType === 'number') {
    return 'number'
  }
  if (valueType === 'percent') {
    return 'percent'
  }
  if (valueType === 'date') {
    return 'date'
  }
  if (textRule === 'phone') {
    return 'phone'
  }
  if (textRule === 'id_card') {
    return 'id_card'
  }
  return 'plain_text'
}

function getColumnSubTypeBaseType(value: ColumnSubType): ColumnBaseType {
  if (value === 'number' || value === 'percent') {
    return 'number'
  }
  if (value === 'date') {
    return 'time'
  }
  return 'text'
}

function normalizeColumnSubType(value: unknown, baseType: ColumnBaseType): ColumnSubType {
  const options = COLUMN_SUB_TYPE_OPTIONS[baseType]
  return options.some((option) => option.value === value)
    ? value as ColumnSubType
    : options[0].value
}

function getDefaultColumnSubType(baseType: ColumnBaseType): ColumnSubType {
  return COLUMN_SUB_TYPE_OPTIONS[baseType][0].value
}

function normalizeColumnDisplayFormat(value: unknown, valueType: ColumnValueType) {
  const raw = normalizeCellValue(value).trim()
  if (valueType === 'date') {
    return raw || DEFAULT_DATE_DISPLAY_FORMAT
  }
  if (valueType === 'number') {
    return raw
  }
  if (valueType === 'percent') {
    return raw || DEFAULT_PERCENT_DISPLAY_FORMAT
  }
  return ''
}

function isDefaultColumnDisplayFormat(valueType: ColumnValueType, displayFormat: string) {
  if (valueType === 'date') {
    return normalizeColumnDisplayFormat(displayFormat, valueType) === DEFAULT_DATE_DISPLAY_FORMAT
  }
  if (valueType === 'percent') {
    return normalizeColumnDisplayFormat(displayFormat, valueType) === DEFAULT_PERCENT_DISPLAY_FORMAT
  }
  return normalizeColumnDisplayFormat(displayFormat, valueType) === ''
}

function normalizeColumnHashColorMode(value: unknown): ColumnHashColorMode {
  if (value === 'text' || value === 'background') {
    return value
  }
  return 'none'
}

function normalizeColumnHashColorTone(value: unknown): ColumnHashColorTone {
  return value === 'dark' ? 'dark' : 'light'
}

function normalizeColumnWidthMode(value: unknown): ColumnWidthMode {
  return value === 'fixed' ? 'fixed' : 'adaptive'
}

function normalizeColumnFontFamily(value: unknown): ColumnFontFamily {
  return value === 'monospace' ? 'monospace' : 'default'
}

function normalizeColumnFontSize(value: unknown) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric) || numeric <= 0) {
    return DEFAULT_COLUMN_FONT_SIZE
  }
  return Math.min(Math.round(numeric), MAX_COLUMN_FONT_SIZE)
}

function normalizeColumnNote(value: unknown) {
  return normalizeCellValue(value).trim()
}

function normalizeHyperlinkUrl(value: unknown) {
  const raw = normalizeCellValue(value).trim()
  if (!raw) {
    return ''
  }

  const compact = raw.slice(0, 2048)
  const lower = compact.toLowerCase()
  if (
    lower.startsWith('javascript:')
    || lower.startsWith('data:')
    || lower.startsWith('vbscript:')
  ) {
    return ''
  }

  if (
    /^[a-z][a-z\d+.-]*:/i.test(compact)
    || compact.startsWith('/')
    || compact.startsWith('#')
  ) {
    return compact
  }

  if (/^[^\s]+\.[^\s]+/.test(compact)) {
    return `https://${compact}`
  }

  return compact
}

function isColumnHiddenConfigValue(value: unknown) {
  return value === true
}

function createDefaultSheetViewSettings(heightMode: SheetHeightMode = DEFAULT_SHEET_HEIGHT_MODE): Required<SheetViewSettings> {
  return {
    show_row_numbers: true,
    row_marker_numbering: 'global',
    row_marker_origin: 'sheet',
    show_column_markers: true,
    column_marker_style: 'letters',
    column_note_display: 'none',
    height_mode: heightMode,
    mobile_default_view: 'sheet',
    frozen_row_count: 0,
    frozen_column_count: 0,
    pagination: {
      enabled: false,
      page_size: DEFAULT_PAGE_SIZE,
    },
  }
}

function normalizeColumnMarkerStyle(value: unknown): ColumnMarkerStyle {
  return value === 'numbers' ? 'numbers' : 'letters'
}

function normalizeRowMarkerNumbering(value: unknown): RowMarkerNumbering {
  return value === 'page' ? 'page' : 'global'
}

function normalizeRowMarkerOrigin(value: unknown): RowMarkerOrigin {
  if (value === 'sheet' || value === 'sheet_zero') {
    return value
  }
  return 'data'
}

function normalizeColumnNoteDisplayMode(
  value: unknown,
  fallback: ColumnNoteDisplayMode = 'none',
): ColumnNoteDisplayMode {
  if (value === 'none' || value === 'hover' || value === 'row') {
    return value
  }
  return fallback
}

function normalizeSheetHeightMode(value: unknown, fallback: SheetHeightMode = DEFAULT_SHEET_HEIGHT_MODE): SheetHeightMode {
  if (value === 'fill' || value === 'content') {
    return value
  }
  return fallback
}

function normalizeSheetMobileDefaultView(value: unknown): SheetMobileDefaultView {
  return value === 'lookup' ? 'lookup' : 'sheet'
}

function getDefaultSheetHeightMode() {
  return normalizeSheetHeightMode(props.defaultHeightMode)
}

function normalizeFormulaReferenceOrigin(value: unknown): FormulaReferenceOrigin {
  if (value === 'sheet' || value === 'sheet_v2') {
    return value
  }
  return 'data'
}

function normalizeSheetPageSize(value: unknown) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) {
    return DEFAULT_PAGE_SIZE
  }
  return Math.min(Math.max(Math.round(numeric), 1), 1000)
}

function normalizeFrozenColumnCount(value: unknown, columnCount = Number.MAX_SAFE_INTEGER) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) {
    return 0
  }
  const maxColumnCount = Number.isFinite(columnCount)
    ? Math.max(0, Math.floor(columnCount))
    : Number.MAX_SAFE_INTEGER
  return Math.min(Math.max(Math.floor(numeric), 0), maxColumnCount)
}

function normalizeFrozenRowCount(value: unknown, rowCount = Number.MAX_SAFE_INTEGER) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) {
    return 0
  }
  const maxRowCount = Number.isFinite(rowCount)
    ? Math.max(0, Math.floor(rowCount))
    : Number.MAX_SAFE_INTEGER
  return Math.min(Math.max(Math.floor(numeric), 0), maxRowCount)
}

function normalizeSheetViewSettings(
  source: unknown,
  columnCount = Number.MAX_SAFE_INTEGER,
  defaultHeightMode: SheetHeightMode = DEFAULT_SHEET_HEIGHT_MODE,
  defaultColumnNoteDisplay: ColumnNoteDisplayMode = 'none',
): Required<SheetViewSettings> {
  const defaults = createDefaultSheetViewSettings(defaultHeightMode)
  defaults.column_note_display = defaultColumnNoteDisplay
  if (!source || typeof source !== 'object') {
    return defaults
  }

  const record = source as Record<string, unknown>
  return {
    show_row_numbers: record.show_row_numbers !== false,
    row_marker_numbering: normalizeRowMarkerNumbering(record.row_marker_numbering),
    row_marker_origin: normalizeRowMarkerOrigin(record.row_marker_origin),
    show_column_markers: record.show_column_markers !== false,
    column_marker_style: normalizeColumnMarkerStyle(record.column_marker_style),
    column_note_display: normalizeColumnNoteDisplayMode(record.column_note_display, defaults.column_note_display),
    height_mode: normalizeSheetHeightMode(record.height_mode, defaultHeightMode),
    mobile_default_view: normalizeSheetMobileDefaultView(record.mobile_default_view),
    frozen_row_count: normalizeFrozenRowCount(record.frozen_row_count),
    frozen_column_count: normalizeFrozenColumnCount(record.frozen_column_count, columnCount),
    pagination: (() => {
      const pagination = record.pagination
      if (!pagination || typeof pagination !== 'object') {
        return { ...defaults.pagination }
      }
      const paginationRecord = pagination as Record<string, unknown>
      return {
        enabled: paginationRecord.enabled === true,
        page_size: normalizeSheetPageSize(paginationRecord.page_size),
      }
    })(),
  }
}

function normalizeDefinedNameFormula(value: unknown) {
  const text = normalizeCellValue(value).trim()
  if (!text) {
    return ''
  }
  return normalizeFormulaInputExpression(text.startsWith('=') ? text : `=${text}`)
}

function normalizeDefinedNameItems(
  source: unknown,
  scope?: NoteSheetDefinedNameItem['scope'],
): NoteSheetDefinedNameItem[] {
  if (!Array.isArray(source)) {
    return []
  }
  const result: NoteSheetDefinedNameItem[] = []
  const seen = new Set<string>()
  source.forEach((item) => {
    if (!item || typeof item !== 'object') {
      return
    }
    const record = item as Record<string, unknown>
    const name = normalizeCellValue(record.name).trim()
    if (!name || !isDefinedNameValid(name)) {
      return
    }
    const key = name.toLowerCase()
    if (seen.has(key)) {
      return
    }
    seen.add(key)
    result.push({
      name,
      formula: normalizeDefinedNameFormula(record.formula),
      comment: normalizeCellValue(record.comment).trim(),
      scope: scope ?? (record.scope === 'workbook' || record.scope === 'worksheet' ? record.scope : undefined),
    })
  })
  return result
}

function serializeDefinedNameItems(source: NoteSheetDefinedNameItem[]) {
  return normalizeDefinedNameItems(source).map((item) => ({
    name: item.name,
    formula: item.formula,
    comment: item.comment ?? '',
  }))
}

function areDefinedNameItemsEqual(left: NoteSheetDefinedNameItem[], right: NoteSheetDefinedNameItem[]) {
  const normalizedLeft = normalizeDefinedNameItems(left)
  const normalizedRight = normalizeDefinedNameItems(right)
  if (normalizedLeft.length !== normalizedRight.length) {
    return false
  }
  return normalizedLeft.every((item, index) => {
    const other = normalizedRight[index]
    return !!other
      && item.name === other.name
      && item.formula === other.formula
      && (item.comment ?? '') === (other.comment ?? '')
      && item.scope === other.scope
  })
}

function areDefinedNameWorksheetScopesEqual(
  left: NoteSheetDefinedNameWorksheetScope[],
  right: NoteSheetDefinedNameWorksheetScope[],
) {
  if (left.length !== right.length) {
    return false
  }
  return left.every((item, index) => {
    const other = right[index]
    return !!other
      && item.sheet_id === other.sheet_id
      && item.sheet_title === other.sheet_title
      && item.sheet_version === other.sheet_version
      && areDefinedNameItemsEqual(item.names, other.names)
  })
}

function normalizeDefinedNameWorksheetScopes(source: unknown): NoteSheetDefinedNameWorksheetScope[] {
  if (!Array.isArray(source)) {
    return []
  }
  const result: NoteSheetDefinedNameWorksheetScope[] = []
  const seen = new Set<number>()
  source.forEach((item) => {
    if (!item || typeof item !== 'object') {
      return
    }
    const record = item as Record<string, unknown>
    const sheetId = Number(record.sheet_id)
    if (!Number.isInteger(sheetId) || sheetId <= 0 || seen.has(sheetId)) {
      return
    }
    seen.add(sheetId)
    const sheetVersion = Number(record.sheet_version)
    result.push({
      sheet_id: sheetId,
      sheet_title: normalizeCellValue(record.sheet_title).trim() || `工作表${sheetId}`,
      sheet_version: Number.isFinite(sheetVersion) ? sheetVersion : null,
      names: normalizeDefinedNameItems(record.names, 'worksheet'),
    })
  })
  return result
}

const definedNameScopeOptions = computed(() => [
  ...(props.workbookId != null
    ? [{ value: 'workbook' as DefinedNameScopeKey, label: '工作簿（全部工作表）' }]
    : []),
  ...definedNameDraftWorksheetScopes.value.map((item) => ({
    value: getDefinedNameWorksheetScopeKey(item.sheet_id),
    label: item.sheet_title || `工作表${item.sheet_id}`,
  })),
])

function getCurrentDefinedNameWorksheetScopeKey(): DefinedNameScopeKey {
  const currentSheetId = Number(props.sheetId)
  if (Number.isInteger(currentSheetId) && currentSheetId > 0) {
    const currentScope = definedNameWorksheetScopes.value.find((item) => item.sheet_id === currentSheetId)
    if (currentScope) {
      return getDefinedNameWorksheetScopeKey(currentSheetId)
    }
  }
  const firstScope = definedNameWorksheetScopes.value[0]
  if (firstScope) {
    return getDefinedNameWorksheetScopeKey(firstScope.sheet_id)
  }
  return props.workbookId != null ? 'workbook' : getDefinedNameWorksheetScopeKey(currentSheetId)
}

function serializeDefinedNameWorksheetScopes(
  worksheetNamesBySheetId: Map<number, NoteSheetDefinedNameItem[]>,
  savedPage?: { id: number; before: number; after: number },
): NoteSheetDefinedNameWorksheetScope[] {
  return definedNameDraftWorksheetScopes.value.flatMap(scope => {
    const names = worksheetNamesBySheetId.get(scope.sheet_id) ?? []
    if (areDefinedNameItemsEqual(scope.names, names)) return []
    return [{
      ...scope,
      sheet_version: savedPage?.id === scope.sheet_id && savedPage.before === scope.sheet_version
        ? savedPage.after : scope.sheet_version,
      names: serializeDefinedNameItems(names),
    }]
  })
}

function syncDefinedNamesFromResponse(response: NoteSheetDefinedNamesResponse) {
  const nextWorkbookDefinedNames = normalizeDefinedNameItems(response.workbook, 'workbook')
  const responseWorksheets = normalizeDefinedNameWorksheetScopes(response.worksheets)
  const fallbackWorksheetNames = normalizeDefinedNameItems(response.worksheet, 'worksheet')
  const currentSheetId = Number(props.sheetId)
  let nextWorksheetScopes: NoteSheetDefinedNameWorksheetScope[] = []
  if (responseWorksheets.length) {
    nextWorksheetScopes = responseWorksheets
  } else if (Number.isInteger(currentSheetId) && currentSheetId > 0) {
    nextWorksheetScopes = [{
      sheet_id: currentSheetId,
      sheet_title: sheetTitle.value || `工作表${currentSheetId}`,
      sheet_version: Number.isFinite(response.sheet_version) ? Number(response.sheet_version) : null,
      names: fallbackWorksheetNames,
    }]
  }

  const activeWorksheet = nextWorksheetScopes.find((item) => item.sheet_id === currentSheetId)
  const nextSheetDefinedNames = activeWorksheet
    ? normalizeDefinedNameItems(activeWorksheet.names, 'worksheet')
    : fallbackWorksheetNames
  const formulaContextChanged = !areDefinedNameItemsEqual(workbookDefinedNames.value, nextWorkbookDefinedNames)
    || !areDefinedNameItemsEqual(sheetDefinedNames.value, nextSheetDefinedNames)

  if (!areDefinedNameItemsEqual(workbookDefinedNames.value, nextWorkbookDefinedNames)) {
    workbookDefinedNames.value = nextWorkbookDefinedNames
  }
  if (!areDefinedNameWorksheetScopesEqual(definedNameWorksheetScopes.value, nextWorksheetScopes)) {
    definedNameWorksheetScopes.value = nextWorksheetScopes
  }
  if (!areDefinedNameItemsEqual(sheetDefinedNames.value, nextSheetDefinedNames)) {
    sheetDefinedNames.value = nextSheetDefinedNames
  }
  const activeSheetVersion = activeWorksheet?.sheet_version ?? response.sheet_version
  if (Number.isFinite(activeSheetVersion)) {
    sheetVersion.value = Number(activeSheetVersion)
  }
  return formulaContextChanged
}

function normalizeColumnConfigs(source: unknown, headers: string[]): Record<string, SheetColumnConfig> {
  if (!source || typeof source !== 'object') {
    return {}
  }

  const record = source as Record<string, unknown>
  const normalized: Record<string, SheetColumnConfig> = {}

  for (const header of headers) {
    const config = record[header]
    if (!config || typeof config !== 'object') {
      continue
    }

    const configRecord = config as Record<string, unknown>
    const valueType = normalizeColumnValueType(configRecord.value_type)
    const textRule = normalizeColumnTextRuleFromRecord(configRecord, valueType)
    const valueMode = normalizeColumnValueMode(configRecord.value_mode)
    const filterEnabled = configRecord.filter_enabled === true
    const displayFormat = normalizeColumnDisplayFormat(configRecord.display_format, valueType)
    const allowEmpty = configRecord.allow_empty !== false
    const displayMode = normalizeColumnDisplayMode(configRecord.display_mode)
    const align = normalizeColumnTextAlign(configRecord.align)
    const trimWhitespace = configRecord.trim_whitespace !== false
    const duplicateValueHighlight = configRecord.duplicate_value_highlight === true
    const hashColorMode = normalizeColumnHashColorMode(configRecord.hash_color_mode)
    const hashColorTone = normalizeColumnHashColorTone(configRecord.hash_color_tone)
    const widthMode = normalizeColumnWidthMode(configRecord.width_mode)
    const fontFamily = normalizeColumnFontFamily(configRecord.font_family)
    const fontSize = normalizeColumnFontSize(configRecord.font_size)
    const hidden = isColumnHiddenConfigValue(configRecord.hidden)
    const restoreIndex = normalizeNonNegativeInt(configRecord.restore_index, -1)
    const headerBackgroundColor = normalizeCssColor(configRecord.header_background_color)
    const headerTextColor = normalizeCssColor(configRecord.header_text_color)
    const noteWithLink = splitColumnNoteLeadingLink(configRecord.note)
    const note = noteWithLink.note
    const headerLink = normalizeCellLink(configRecord.header_link) ?? noteWithLink.link

    if (
      valueType !== 'text'
      || textRule !== 'none'
      || valueMode !== 'free'
      || filterEnabled
      || !isDefaultColumnDisplayFormat(valueType, displayFormat)
      || allowEmpty === false
      || displayMode !== DEFAULT_COLUMN_DISPLAY_MODE
      || align !== DEFAULT_COLUMN_TEXT_ALIGN
      || trimWhitespace === false
      || duplicateValueHighlight
      || hashColorMode !== 'none'
      || widthMode !== 'adaptive'
      || fontFamily !== 'default'
      || fontSize !== DEFAULT_COLUMN_FONT_SIZE
      || hidden
      || restoreIndex >= 0
      || headerBackgroundColor
      || headerTextColor
      || note
      || headerLink
    ) {
      normalized[header] = {}
      if (valueType !== 'text') {
        normalized[header].value_type = valueType
      }
      if (valueType === 'text' && textRule !== 'none') {
        normalized[header].text_rule = textRule
      }
      if (valueMode !== 'free') {
        normalized[header].value_mode = valueMode
      }
      if (filterEnabled) {
        normalized[header].filter_enabled = true
      }
      if (!isDefaultColumnDisplayFormat(valueType, displayFormat)) {
        normalized[header].display_format = displayFormat
      }
      if (!allowEmpty) {
        normalized[header].allow_empty = false
      }
      if (displayMode !== DEFAULT_COLUMN_DISPLAY_MODE) {
        normalized[header].display_mode = displayMode
      }
      if (align !== DEFAULT_COLUMN_TEXT_ALIGN) {
        normalized[header].align = align
      }
      if (!trimWhitespace) {
        normalized[header].trim_whitespace = false
      }
      if (duplicateValueHighlight) {
        normalized[header].duplicate_value_highlight = true
      }
      if (hashColorMode !== 'none') {
        normalized[header].hash_color_mode = hashColorMode
        if (hashColorTone !== 'light') {
          normalized[header].hash_color_tone = hashColorTone
        }
      }
      if (widthMode !== 'adaptive') {
        normalized[header].width_mode = widthMode
      }
      if (fontFamily !== 'default') {
        normalized[header].font_family = fontFamily
      }
      if (fontSize !== DEFAULT_COLUMN_FONT_SIZE) {
        normalized[header].font_size = fontSize
      }
      if (hidden) {
        normalized[header].hidden = true
      }
      if (restoreIndex >= 0) {
        normalized[header].restore_index = restoreIndex
      }
      if (headerBackgroundColor) {
        normalized[header].header_background_color = headerBackgroundColor
      }
      if (headerTextColor) {
        normalized[header].header_text_color = headerTextColor
      }
      if (note) {
        normalized[header].note = note
      }
      if (headerLink) {
        normalized[header].header_link = headerLink
      }
    }
  }

  return normalized
}

function normalizeColumnConfig(source: unknown): ColumnSettingsDraft {
  if (!source || typeof source !== 'object') {
    return createDefaultColumnSettingsDraft()
  }

  const record = source as Record<string, unknown>
  const valueType = normalizeColumnValueType(record.value_type)
  const textRule = normalizeColumnTextRuleFromRecord(record, valueType)
  const hashColorMode = normalizeColumnHashColorMode(record.hash_color_mode)
  return {
    value_type: valueType,
    text_rule: textRule,
    value_mode: normalizeColumnValueMode(record.value_mode),
    filter_enabled: record.filter_enabled === true,
    display_format: normalizeColumnDisplayFormat(record.display_format, valueType),
    allow_empty: record.allow_empty !== false,
    display_mode: normalizeColumnDisplayMode(record.display_mode),
    align: normalizeColumnTextAlign(record.align),
    trim_whitespace: record.trim_whitespace !== false,
    duplicate_value_highlight: record.duplicate_value_highlight === true,
    hash_color_mode: hashColorMode,
    hash_color_tone: hashColorMode === 'none' ? 'light' : normalizeColumnHashColorTone(record.hash_color_tone),
    width_mode: normalizeColumnWidthMode(record.width_mode),
    width_value: 120,
    font_family: normalizeColumnFontFamily(record.font_family),
    font_size: normalizeColumnFontSize(record.font_size),
  }
}

function createDefaultColumnSettingsDraft(): ColumnSettingsDraft {
  return {
    value_type: 'text',
    text_rule: 'none',
    value_mode: 'free',
    filter_enabled: false,
    display_format: '',
    allow_empty: true,
    display_mode: DEFAULT_COLUMN_DISPLAY_MODE,
    align: DEFAULT_COLUMN_TEXT_ALIGN,
    trim_whitespace: true,
    duplicate_value_highlight: false,
    hash_color_mode: 'none',
    hash_color_tone: 'light',
    width_mode: 'adaptive',
    width_value: 120,
    font_family: 'default',
    font_size: DEFAULT_COLUMN_FONT_SIZE,
  }
}

function createColumnSettingsTouchedState(touched = false): ColumnSettingsTouchedState {
  return Object.fromEntries(
    COLUMN_SETTINGS_KEYS.map((key) => [key, touched]),
  ) as ColumnSettingsTouchedState
}

function createColumnSettingsMixedState(): ColumnSettingsMixedState {
  return Object.fromEntries(
    COLUMN_SETTINGS_KEYS.map((key) => [key, false]),
  ) as ColumnSettingsMixedState
}

function getVisibleColumnCount() {
  return columnHeaders.value.length - hiddenColumnIndexes.value.length
}

function shouldShowHideColumnAction() {
  const bounds = getSelectionColumnBounds()
  if (!shouldShowColumnActions() || !bounds || !isSelectedByColumnHeader() || isSelectedByCorner()) {
    return false
  }
  const selectedCount = bounds.end - bounds.start + 1
  return getVisibleColumnCount() - selectedCount >= 1
}

function getHiddenColumnIndexesToShowFromSelection() {
  const bounds = getSelectionColumnBounds()
  const columnCount = columnHeaders.value.length
  if (!hasColumnHeaderSelection() || !bounds || columnCount <= 0) {
    return []
  }

  const start = Math.max(0, Math.min(bounds.start, columnCount - 1))
  const end = Math.max(start, Math.min(bounds.end, columnCount - 1))
  const isColumnHidden = (index: number) => {
    const header = columnHeaders.value[index]
    return !!header && columnConfigs.value[header]?.hidden === true
  }

  const indexes = new Set<number>()
  for (let index = start; index <= end; index += 1) {
    if (isColumnHidden(index)) {
      indexes.add(index)
    }
  }

  const visibleIndexes = columnHeaders.value
    .map((header, index) => (columnConfigs.value[header]?.hidden === true ? -1 : index))
    .filter((index) => index >= 0)
  const firstVisibleIndex = visibleIndexes[0]
  const lastVisibleIndex = visibleIndexes[visibleIndexes.length - 1]

  if (firstVisibleIndex != null && start <= firstVisibleIndex && firstVisibleIndex <= end) {
    for (let index = 0; index < firstVisibleIndex; index += 1) {
      if (isColumnHidden(index)) {
        indexes.add(index)
      }
    }
  }

  if (lastVisibleIndex != null && start <= lastVisibleIndex && lastVisibleIndex <= end) {
    for (let index = lastVisibleIndex + 1; index < columnCount; index += 1) {
      if (isColumnHidden(index)) {
        indexes.add(index)
      }
    }
  }

  return [...indexes].sort((left, right) => left - right)
}

function shouldShowShowColumnAction() {
  return getHiddenColumnIndexesToShowFromSelection().length > 0
}

function getDuplicateHighlightColorSeed(value: string) {
  return value.trim()
}

function getDuplicateHighlightBaseColor(seed: string) {
  const normalizedSeed = getDuplicateHighlightColorSeed(seed)
  if (!normalizedSeed) {
    return null
  }

  const colorIndex = stableHash32(normalizedSeed) % DUPLICATE_HIGHLIGHT_PALETTE.length
  return DUPLICATE_HIGHLIGHT_PALETTE[colorIndex] ?? DUPLICATE_HIGHLIGHT_PALETTE[0]
}

function parseHexColorToRgb(color: string): { r: number; g: number; b: number } | null {
  const match = color.trim().match(/^#?([0-9a-fA-F]{6})$/)
  if (!match) {
    return null
  }
  const value = match[1]
  return {
    r: Number.parseInt(value.slice(0, 2), 16),
    g: Number.parseInt(value.slice(2, 4), 16),
    b: Number.parseInt(value.slice(4, 6), 16),
  }
}

function rgbChannelToHex(value: number) {
  return Math.max(0, Math.min(255, Math.round(value))).toString(16).padStart(2, '0').toUpperCase()
}

function mixDuplicateHighlightColors(sourceColors: string[]) {
  const fillColor = parseHexColorToRgb('#FFFFFF')
  if (!fillColor) {
    return null
  }

  const entries = sourceColors
    .map((color) => parseHexColorToRgb(color))
    .filter((color): color is { r: number; g: number; b: number } => !!color)
  if (!entries.length) {
    return null
  }

  const sourceWeight = 100
  const fillWeight = entries.length * sourceWeight + 220
  const totalWeight = entries.length * sourceWeight + fillWeight
  const mixed = entries.reduce(
    (acc, color) => ({
      r: acc.r + color.r * sourceWeight,
      g: acc.g + color.g * sourceWeight,
      b: acc.b + color.b * sourceWeight,
    }),
    {
      r: fillColor.r * fillWeight,
      g: fillColor.g * fillWeight,
      b: fillColor.b * fillWeight,
    },
  )
  return `#${rgbChannelToHex(mixed.r / totalWeight)}${rgbChannelToHex(mixed.g / totalWeight)}${rgbChannelToHex(mixed.b / totalWeight)}`
}

function mixCellAccentStyle(sourceColors: string[]) {
  const normalizedSourceColors = sourceColors.filter(Boolean)
  if (!normalizedSourceColors.length) {
    return null
  }

  const cacheKey = normalizedSourceColors.join('|')
  const cached = duplicateHighlightStyleCache.get(cacheKey)
  if (cached) {
    return cached
  }

  const backgroundColor = mixDuplicateHighlightColors(normalizedSourceColors)
  if (!backgroundColor) {
    return null
  }

  const style = {
    backgroundColor,
  }
  duplicateHighlightStyleCache.set(cacheKey, style)
  return style
}

function normalizeRow(row: unknown, headers: string[]): SheetRow {
  if (Array.isArray(row)) {
    const normalized = row.slice(0, headers.length).map(normalizeCellValue)
    while (normalized.length < headers.length) {
      normalized.push('')
    }
    return normalized
  }

  if (row && typeof row === 'object') {
    const source = row as Record<string, unknown>
    return headers.map((header) => normalizeCellValue(source[header]))
  }

  return createEmptyRow(headers.length)
}

function getInlineCellMeta(source: unknown): SheetCellMeta | null {
  return normalizeCellMetaEntry(source)
}

function mergeInlineCellMetaIntoCellMeta(
  sourceMeta: SheetCellMetaMap,
  sourceRows: unknown[],
  dataStartRow: number,
  headers: string[],
  options: { normalizeResult?: boolean } = {},
) {
  const nextMeta: SheetCellMetaMap = { ...sourceMeta }
  sourceRows.forEach((row, rowIndex) => {
    if (!Array.isArray(row)) {
      return
    }
    row.slice(0, headers.length).forEach((cell, columnIndex) => {
      const inlineMeta = getInlineCellMeta(cell)
      if (!inlineMeta) {
        return
      }
      const key = createCellMetaKey(dataStartRow + rowIndex, columnIndex)
      nextMeta[key] = normalizeCellMetaEntry({ ...(nextMeta[key] ?? {}), ...inlineMeta }) ?? inlineMeta
    })
  })
  return options.normalizeResult === false ? nextMeta : normalizeCellMetaMap(nextMeta, headers.length)
}

function mergeSourceDocumentInlineLinksIntoCellMeta(
  sourceMeta: SheetCellMetaMap,
  source: unknown,
  dataStartRow: number,
  headers: string[],
) {
  if (!source || typeof source !== 'object') {
    return sourceMeta
  }

  const record = source as Record<string, unknown>
  let nextMeta = normalizeCellMetaMap(sourceMeta, headers.length)
  if (record.cell_meta && typeof record.cell_meta === 'object' && !Array.isArray(record.cell_meta)) {
    const rawMeta = normalizeCellMetaMap(record.cell_meta, headers.length)
    nextMeta = normalizeCellMetaMap({ ...nextMeta, ...rawMeta }, headers.length)
  }
  if (Array.isArray(record.rows)) {
    nextMeta = mergeInlineCellMetaIntoCellMeta(nextMeta, record.rows, dataStartRow, headers)
  }
  if (Array.isArray(record.grid_rows)) {
    const sourceDataStartRow = normalizeNonNegativeInt(record.data_start_row, dataStartRow)
    nextMeta = mergeInlineCellMetaIntoCellMeta(
      nextMeta,
      record.grid_rows.slice(0, sourceDataStartRow),
      0,
      headers,
    )
    nextMeta = mergeInlineCellMetaIntoCellMeta(
      nextMeta,
      record.grid_rows.slice(sourceDataStartRow),
      dataStartRow,
      headers,
    )
  }
  return normalizeCellMetaMap(nextMeta, headers.length)
}

function isMeaningfulRow(row: SheetRow): boolean {
  return row.some((cell) => cell.trim() !== '')
}

function trimTrailingBlankRows(sourceRows: SheetRow[]): SheetRow[] {
  let end = sourceRows.length
  while (end > 0 && !isMeaningfulRow(sourceRows[end - 1] ?? [])) {
    end -= 1
  }
  return sourceRows.slice(0, end)
}

function createDefaultDocument(defaultHeightMode: SheetHeightMode = getDefaultSheetHeightMode()): SheetDocument {
  const gridRows = [[...DEFAULT_SHEET_COLUMNS]]
  return {
    schema_version: 1,
    columns: [...DEFAULT_SHEET_COLUMNS],
    rows: [],
    grid_rows: gridRows,
    data_start_row: 1,
    field_row_index: 0,
    merged_cells: [],
    formula_reference_origin: 'sheet_v2',
    header_groups: [],
    cell_meta: {},
    column_configs: {},
    column_widths: DEFAULT_SHEET_COLUMNS.map((header) => getAdaptiveColumnWidth(header)),
    view_settings: createDefaultSheetViewSettings(defaultHeightMode),
    defined_names: [],
  }
}

function normalizeRowsFormulaReferencesForOrigin(
  sourceRows: SheetRow[],
  origin: FormulaReferenceOrigin,
  headerRowCount: number,
) {
  if (headerRowCount <= 0) {
    return sourceRows
  }
  if (origin === 'data') {
    return remapRowsFormulaReferencesByRowDelta(sourceRows, headerRowCount)
  }
  // The old "sheet" marker was produced by a short-lived migration that over-shifted A1 row refs.
  if (origin === 'sheet') {
    return remapRowsFormulaReferencesByRowDelta(sourceRows, -headerRowCount)
  }
  return sourceRows
}

function normalizeSheetDocument(
  source: unknown,
  formulaOptions: FormulaDisplayBuildOptions = {},
  defaultHeightMode: SheetHeightMode = DEFAULT_SHEET_HEIGHT_MODE,
): SheetDocument {
  if (!source || typeof source !== 'object') {
    return createDefaultDocument(defaultHeightMode)
  }

  const record = source as Record<string, unknown>
  const normalizeTraceDetail = {
    sourceRows: Array.isArray(record.rows) ? record.rows.length : 0,
    sourceGridRows: Array.isArray(record.grid_rows) ? record.grid_rows.length : 0,
    sourceColumns: Array.isArray(record.columns) ? record.columns.length : 0,
    sourceMergedCells: Array.isArray(record.merged_cells) ? record.merged_cells.length : 0,
    sourceCellMeta: record.cell_meta && typeof record.cell_meta === 'object' && !Array.isArray(record.cell_meta)
      ? Object.keys(record.cell_meta).length
      : 0,
  }
  const normalizeTrace = startSheetPerfTrace('sheet.normalizeDocument', {
    detail: normalizeTraceDetail,
  })
  const headers = normalizeHeaders(record.columns)
  const sourceRows = Array.isArray(record.rows) ? record.rows : []
  const sourceUnifiedGridRows = Array.isArray(record.grid_rows) ? record.grid_rows : []
  const sourceWidths = Array.isArray(record.column_widths) ? record.column_widths : []
  let normalizedColumnConfigs = normalizeColumnConfigs(record.column_configs, headers)
  const sourceHeaderGroups = normalizeHeaderGroups(record.header_groups, headers.length)
  const hasConfigColumnNotes = headers.some((header) => getDocumentColumnNote(header, normalizedColumnConfigs) !== '')
  const hasUnifiedGridRows = Array.isArray(record.grid_rows)
  normalizeTrace?.mark('headers-config')
  const unifiedSourceGridRows = hasUnifiedGridRows
    ? sourceUnifiedGridRows.map((row) => normalizeRow(row, headers))
    : []
  const inferredFieldRowIndex = normalizeNonNegativeInt(record.field_row_index, sourceHeaderGroups.length)
  const inferredDataStartRow = normalizeNonNegativeInt(record.data_start_row, sourceHeaderGroups.length + 1)
  const sourceHasMaterializedColumnNoteRow = (
    hasUnifiedGridRows
    && inferredDataStartRow > inferredFieldRowIndex + 1
    && unifiedSourceGridRows.length > inferredFieldRowIndex + 1
  )
  const fallbackColumnNoteDisplay = sourceHasMaterializedColumnNoteRow
    ? 'row'
    : hasConfigColumnNotes
      ? 'hover'
      : 'none'
  let normalizedSettings = normalizeSheetViewSettings(
    record.view_settings,
    headers.length,
    defaultHeightMode,
    fallbackColumnNoteDisplay,
  )
  if (
    normalizedSettings.column_note_display === 'hover'
    && !sourceHasMaterializedColumnNoteRow
    && !hasConfigColumnNotes
  ) {
    normalizedSettings = { ...normalizedSettings, column_note_display: 'none' }
  }
  normalizeTrace?.mark('grid-settings')
  const formulaHeaderRows = getFormulaHeaderRowsForDocument(
    headers,
    sourceHeaderGroups,
    normalizedColumnConfigs,
    normalizedSettings,
  )
  let dataStartRow = normalizeNonNegativeInt(record.data_start_row, formulaHeaderRows.length)
  const fieldRowIndex = normalizeNonNegativeInt(record.field_row_index, Math.max(0, formulaHeaderRows.length - 1))
  let sourceGridRows = hasUnifiedGridRows
    ? unifiedSourceGridRows
    : [
      ...formulaHeaderRows.map((row) => normalizeRow(row, headers)),
      ...sourceRows.map((row) => normalizeRow(row, headers)),
    ]
  const columnNoteRowIndex = fieldRowIndex + 1
  const shouldInsertMissingColumnNoteRow = (
    hasUnifiedGridRows
    && normalizedSettings.column_note_display !== 'none'
    && !sourceHasMaterializedColumnNoteRow
    && dataStartRow <= columnNoteRowIndex
  )
  const previousDataStartRow = dataStartRow
  if (shouldInsertMissingColumnNoteRow) {
    const nextGridRows = sourceGridRows.map((row) => normalizeRow(row, headers))
    while (nextGridRows.length < columnNoteRowIndex) {
      nextGridRows.push(createEmptyRow(headers.length))
    }
    nextGridRows.splice(
      columnNoteRowIndex,
      0,
      headers.map((header) => getDocumentColumnNote(header, normalizedColumnConfigs)),
    )
    sourceGridRows = nextGridRows
    dataStartRow += 1
  }
  const sourceFormulaOrigin = normalizeFormulaReferenceOrigin(record.formula_reference_origin)
  const sourceNormalizedRows = trimTrailingBlankRows(
    (hasUnifiedGridRows ? sourceGridRows.slice(dataStartRow) : sourceRows.map((row) => normalizeRow(row, headers))),
  )
  let normalizedRows = normalizeRowsFormulaReferencesForOrigin(
    sourceNormalizedRows,
    sourceFormulaOrigin,
    dataStartRow,
  )
  if (shouldInsertMissingColumnNoteRow && sourceFormulaOrigin === 'sheet_v2') {
    normalizedRows = remapRowsFormulaReferencesForHeaderRowCountChange(
      normalizedRows,
      previousDataStartRow,
      dataStartRow,
    )
  }
  normalizeTrace?.mark('source-rows')
  const initialNormalizedGridRows = [
    ...sourceGridRows.slice(0, dataStartRow).map((row) => normalizeRow(row, headers)),
    ...normalizedRows,
  ]
  const sourceMergedCells = [
    ...(!hasUnifiedGridRows ? getHeaderGroupMergeCells(sourceHeaderGroups) : []),
    ...(Array.isArray(record.merged_cells) ? record.merged_cells : []),
  ]
  const migratedMergedCells = shouldInsertMissingColumnNoteRow
    ? insertRowsIntoMergedCellSource(
      sourceMergedCells,
      columnNoteRowIndex,
      1,
      Math.max(initialNormalizedGridRows.length, getMergedCellsSourceRowCount(sourceMergedCells) + 1),
      headers.length,
    )
    : sourceMergedCells
  const normalizedMergedCells = normalizeMergedCells(
    migratedMergedCells,
    Math.max(initialNormalizedGridRows.length, getMergedCellsSourceRowCount(migratedMergedCells)),
    headers.length,
  )
  let normalizedGridRows = repairBlankHeaderMergeAnchors(
    initialNormalizedGridRows,
    normalizedMergedCells,
    headers,
    fieldRowIndex,
  )
  normalizedGridRows = repairCoveredMergedCellValuesInGridRows(
    normalizedGridRows,
    normalizedMergedCells,
    headers,
  )
  normalizeTrace?.mark('merge-grid')
  normalizedColumnConfigs = mergeGridNoteRowIntoColumnConfigs(
    normalizedColumnConfigs,
    normalizedGridRows,
    headers,
    fieldRowIndex,
    dataStartRow,
    { overwrite: true },
  )
  normalizedRows = trimTrailingBlankRows(
    normalizedGridRows.slice(dataStartRow).map((row) => normalizeRow(row, headers)),
  )
  const normalizedHeaderGroups = hasUnifiedGridRows
    ? createSingleCellHeaderGroupsFromGridRows(normalizedGridRows, fieldRowIndex, headers)
    : expandHeaderGroupsToSingleCellRows(sourceHeaderGroups, headers.length)
  const sourceCellMeta = hasUnifiedGridRows
    ? (
        shouldInsertMissingColumnNoteRow
          ? insertCellMetaRowKeys(record.cell_meta, columnNoteRowIndex, 1, headers.length)
          : normalizeCellMetaMap(record.cell_meta, headers.length)
      )
    : shiftCellMetaRowKeys(record.cell_meta, dataStartRow, headers.length)
  normalizeTrace?.mark('cell-meta-source')
  const sourceCellMetaWithStoredLinks = sourceCellMeta
  const sourceCellMetaWithInlineHeaderLinks = hasUnifiedGridRows
    ? mergeInlineCellMetaIntoCellMeta(
      sourceCellMetaWithStoredLinks,
      sourceUnifiedGridRows.slice(0, previousDataStartRow),
      0,
      headers,
      { normalizeResult: false },
    )
    : sourceCellMetaWithStoredLinks
  normalizeTrace?.mark('cell-meta-inline-header-links')
  const sourceCellMetaWithInlineRowLinks = mergeInlineCellMetaIntoCellMeta(
    sourceCellMetaWithInlineHeaderLinks,
    sourceRows,
    dataStartRow,
    headers,
    { normalizeResult: false },
  )
  normalizeTrace?.mark('cell-meta-inline-row-links')
  const sourceCellMetaWithInlineGridLinks = hasUnifiedGridRows
    ? mergeInlineCellMetaIntoCellMeta(
      sourceCellMetaWithInlineRowLinks,
      sourceUnifiedGridRows.slice(previousDataStartRow),
      dataStartRow,
      headers,
      { normalizeResult: false },
    )
    : sourceCellMetaWithInlineRowLinks
  const sourceCellMetaWithInlineLinks = normalizeCellMetaMap(sourceCellMetaWithInlineGridLinks, headers.length)
  normalizeTrace?.mark('cell-meta-inline-grid-links')
  const normalizedCellMeta = finalizeNormalizedSheetCellMeta(
    sourceCellMetaWithInlineLinks,
    normalizedGridRows,
    headers,
    dataStartRow,
    normalizeTrace,
  )
  normalizeTrace?.mark('cell-meta')
  const normalizedEntityColumns = normalizeEntityColumns(record.entity_columns, headers)
  const normalizedEntityRows = normalizeEntityRows(
    record.entity_rows,
    dataStartRow,
    fieldRowIndex,
    Math.max(
      normalizedRows.length,
      Array.isArray(record.entity_rows) ? Math.max(0, record.entity_rows.length - dataStartRow) : 0,
    ),
  )
  const normalizedEntityCells = stripCellLinksFromEntityCellMap(normalizeEntityCellMap(record.entity_cells))
  normalizeTrace?.mark('entities')
  const normalizedFormulaHeaderRows = normalizedGridRows
    .slice(0, dataStartRow)
    .map((row) => normalizeRow(row, headers))
  const formulaDisplayForWidths = formulaEngineClass.value
    ? buildFormulaDisplayStateForRows(
        headers,
        normalizedRows,
        normalizedColumnConfigs,
        {
          ...formulaOptions,
          headerRows: normalizedFormulaHeaderRows,
          headerRowCount: dataStartRow,
          perfSource: formulaOptions.perfSource ?? 'normalizeDocument',
        },
      )
    : createEmptyFormulaDisplayState(dataStartRow)
  normalizeTrace?.mark('formula-display')
  const normalizedWidths = headers.map((_, index) => {
    const width = Number(sourceWidths[index])
    if (Number.isFinite(width) && width > 0) {
      return normalizeColumnWidthValue(width)
    }
    return getAutoColumnWidth(index, headers, normalizedRows, normalizedColumnConfigs, formulaDisplayForWidths)
  })
  normalizeTrace?.mark('formula-widths')
  const normalizedDocument: SheetDocument = {
    schema_version: 1,
    columns: headers,
    rows: normalizedRows,
    grid_rows: normalizedGridRows,
    data_start_row: dataStartRow,
    field_row_index: fieldRowIndex,
    merged_cells: normalizedMergedCells,
    formula_reference_origin: 'sheet_v2',
    header_groups: normalizedHeaderGroups,
    cell_meta: normalizedCellMeta,
    entity_columns: normalizedEntityColumns,
    entity_rows: normalizedEntityRows,
    entity_cells: normalizedEntityCells,
    column_configs: normalizedColumnConfigs,
    column_widths: normalizedWidths,
    view_settings: normalizedSettings,
    defined_names: normalizeDefinedNameItems(record.defined_names, 'worksheet'),
  }
  normalizeTrace?.finish({
    detail: {
      ...normalizeTraceDetail,
      rows: normalizedRows.length,
      gridRows: normalizedGridRows.length,
      columns: headers.length,
      mergedCells: normalizedMergedCells.length,
      cellMeta: Object.keys(normalizedCellMeta).length,
      entityRows: normalizedEntityRows.length,
      entityColumns: normalizedEntityColumns.length,
    },
  })
  normalizedDocumentFormulaDisplayCache.set(normalizedDocument, formulaDisplayForWidths)
  normalizedDocumentCellMetaCache.set(normalizedDocument, normalizedCellMeta)
  return normalizedDocument
}

function mergeRemoteHeaderPrefixIntoLocalDraft(localDocument: SheetDocument, remoteDocument: SheetDocument): SheetDocument {
  const headers = normalizeHeaders(remoteDocument.columns)
  const localHeaders = normalizeHeaders(localDocument.columns)
  if (
    headers.length !== localHeaders.length
    || headers.some((header, index) => header !== localHeaders[index])
  ) {
    return localDocument
  }

  const dataStartRow = normalizeNonNegativeInt(remoteDocument.data_start_row, 0)
  if (dataStartRow <= 0 || !Array.isArray(remoteDocument.grid_rows)) {
    return localDocument
  }

  const remoteFieldRowIndex = normalizeNonNegativeInt(remoteDocument.field_row_index, Math.max(0, dataStartRow - 1))
  const localDataStartRow = normalizeNonNegativeInt(localDocument.data_start_row, dataStartRow)
  const localFieldRowIndex = normalizeNonNegativeInt(localDocument.field_row_index, Math.max(0, localDataStartRow - 1))
  const remoteHeaderGroups = normalizeHeaderGroups(remoteDocument.header_groups, headers.length)
  const localHeaderGroups = normalizeHeaderGroups(localDocument.header_groups, headers.length)
  const remoteMergedCells = normalizeMergedCells(remoteDocument.merged_cells, remoteDocument.grid_rows.length, headers.length)
  const localMergedCells = normalizeMergedCells(localDocument.merged_cells, Math.max(localDocument.grid_rows?.length ?? 0, dataStartRow), headers.length)
  let changed = (
    localDataStartRow !== dataStartRow
    || localFieldRowIndex !== remoteFieldRowIndex
    || JSON.stringify(localHeaderGroups) !== JSON.stringify(remoteHeaderGroups)
    || JSON.stringify(localMergedCells) !== JSON.stringify(remoteMergedCells)
  )
  const nextDocument: SheetDocument = {
    ...localDocument,
    data_start_row: dataStartRow,
    field_row_index: remoteFieldRowIndex,
    header_groups: remoteHeaderGroups,
    merged_cells: remoteMergedCells,
  }
  if (localDataStartRow !== dataStartRow) {
    const prefixDelta = dataStartRow - localDataStartRow
    if (prefixDelta > 0) {
      nextDocument.rows = localDocument.rows.slice(prefixDelta)
    }
  }

  const remoteSettings = normalizeSheetViewSettings(remoteDocument.view_settings, headers.length)
  const localSettings = normalizeSheetViewSettings(localDocument.view_settings, headers.length)
  if (remoteSettings.column_note_display === 'row' && localSettings.column_note_display !== 'row') {
    nextDocument.view_settings = {
      ...(localDocument.view_settings ?? {}),
      column_note_display: 'row',
    }
    changed = true
  }

  const localGridRows = Array.isArray(localDocument.grid_rows)
    ? localDocument.grid_rows.map((row) => normalizeRow(row, headers))
    : []
  const remoteGridRows = remoteDocument.grid_rows.map((row) => normalizeRow(row, headers))
  const remotePrefixRows = remoteGridRows
    .slice(0, dataStartRow)
    .map((row) => normalizeRow(row, headers))
  while (remotePrefixRows.length < dataStartRow) {
    remotePrefixRows.push(createEmptyRow(headers.length))
  }
  const localPrefixRows = localGridRows
    .slice(0, dataStartRow)
    .map((row) => normalizeRow(row, headers))
  const prefixChanged = (
    localPrefixRows.length !== remotePrefixRows.length
    || remotePrefixRows.some((row, rowIndex) => row.some((value, columnIndex) => (
      normalizeCellValue(value) !== normalizeCellValue(localPrefixRows[rowIndex]?.[columnIndex] ?? '')
    )))
  )
  if (prefixChanged) {
    changed = true
  }

  nextDocument.grid_rows = [
    ...remotePrefixRows,
    ...nextDocument.rows.map((row) => normalizeRow(row, headers)),
  ]

  const normalizedLocalConfigs = normalizeColumnConfigs(localDocument.column_configs, headers)
  const normalizedRemoteConfigs = normalizeColumnConfigs(remoteDocument.column_configs, headers)
  const mergedStandardConfigs = mergeRemoteStandardColumnConfigsIntoLocalDraft(
    normalizedLocalConfigs,
    normalizedRemoteConfigs,
    headers,
  )
  const mergedConfigs = mergeGridNoteRowIntoColumnConfigs(
    mergedStandardConfigs,
    remoteGridRows,
    headers,
    normalizeNonNegativeInt(remoteDocument.field_row_index, Math.max(0, dataStartRow - 1)),
    dataStartRow,
    { overwrite: true },
  )
  const configsChanged = mergedConfigs !== normalizedLocalConfigs
  if (configsChanged) {
    nextDocument.column_configs = mergedConfigs
  }

  return changed || configsChanged ? nextDocument : localDocument
}

function isRemoteHeaderPrefixCompatibleWithLocalDraft(localDocument: SheetDocument, remoteDocument: SheetDocument) {
  const headers = normalizeHeaders(remoteDocument.columns)
  const localHeaders = normalizeHeaders(localDocument.columns)
  if (
    headers.length !== localHeaders.length
    || headers.some((header, index) => header !== localHeaders[index])
  ) {
    return false
  }

  const dataStartRow = normalizeNonNegativeInt(remoteDocument.data_start_row, 0)
  if (dataStartRow <= 0 || !Array.isArray(remoteDocument.grid_rows)) {
    return true
  }

  const localGridRows = Array.isArray(localDocument.grid_rows)
    ? localDocument.grid_rows.map((row) => normalizeRow(row, headers))
    : []
  const remoteGridRows = remoteDocument.grid_rows.map((row) => normalizeRow(row, headers))
  for (let rowIndex = 0; rowIndex < dataStartRow && rowIndex < remoteGridRows.length; rowIndex += 1) {
    for (let columnIndex = 0; columnIndex < headers.length; columnIndex += 1) {
      const remoteValue = normalizeCellValue(remoteGridRows[rowIndex]?.[columnIndex] ?? '')
      if (!remoteValue) {
        continue
      }
      const localValue = normalizeCellValue(localGridRows[rowIndex]?.[columnIndex] ?? '')
      if (localValue !== remoteValue) {
        return false
      }
    }
  }
  return true
}

function getDocumentStoredCell(document: SheetDocument, dataRowIndex: number, columnIndex: number): unknown {
  const row = Array.isArray(document.rows) ? document.rows[dataRowIndex] : null
  if (Array.isArray(row) && columnIndex < row.length) {
    return row[columnIndex]
  }

  const dataStartRow = normalizeNonNegativeInt(document.data_start_row, 0)
  const gridRow = Array.isArray(document.grid_rows) ? document.grid_rows[dataStartRow + dataRowIndex] : null
  if (Array.isArray(gridRow) && columnIndex < gridRow.length) {
    return gridRow[columnIndex]
  }
  return ''
}

function getDocumentStoredCellLink(document: SheetDocument, dataRowIndex: number, columnIndex: number) {
  const inlineLink = normalizeCellLink(getDocumentStoredCell(document, dataRowIndex, columnIndex))
  if (inlineLink) {
    return inlineLink
  }

  const headers = normalizeHeaders(document.columns)
  if (columnIndex < 0 || columnIndex >= headers.length) {
    return null
  }

  const dataStartRow = normalizeNonNegativeInt(document.data_start_row, 0)
  const documentRow = dataStartRow + dataRowIndex
  const cellMeta = normalizeCellMetaEntry((document.cell_meta ?? {})[createCellMetaKey(documentRow, columnIndex)])
  if (cellMeta?.link) {
    return cellMeta.link
  }

  const entityRows = normalizeEntityRows(
    document.entity_rows,
    dataStartRow,
    normalizeNonNegativeInt(document.field_row_index, Math.max(0, dataStartRow - 1)),
    Math.max(0, document.rows.length),
  )
  const entityColumns = normalizeEntityColumns(document.entity_columns, headers)
  const rowId = entityRows[documentRow]?.id
  const columnId = entityColumns[columnIndex]?.id
  if (!rowId || !columnId) {
    return null
  }

  return getEntityCellMeta(normalizeEntityCellMap(document.entity_cells)[rowId]?.[columnId])?.link ?? null
}

function isDraftPreservingRemoteCellLinks(localDocument: SheetDocument, remoteDocument: SheetDocument) {
  const headers = normalizeHeaders(remoteDocument.columns)
  const localHeaders = normalizeHeaders(localDocument.columns)
  if (
    headers.length !== localHeaders.length
    || headers.some((header, index) => header !== localHeaders[index])
  ) {
    return true
  }

  const rowCount = Math.min(localDocument.rows.length, remoteDocument.rows.length)
  for (let rowIndex = 0; rowIndex < rowCount; rowIndex += 1) {
    for (let columnIndex = 0; columnIndex < headers.length; columnIndex += 1) {
      const remoteCell = getDocumentStoredCell(remoteDocument, rowIndex, columnIndex)
      const remoteLink = getDocumentStoredCellLink(remoteDocument, rowIndex, columnIndex)
      if (!remoteLink) {
        continue
      }

      const localCell = getDocumentStoredCell(localDocument, rowIndex, columnIndex)
      if (normalizeCellValue(localCell) !== normalizeCellValue(remoteCell)) {
        continue
      }
      if (!getDocumentStoredCellLink(localDocument, rowIndex, columnIndex)) {
        return false
      }
    }
  }
  return true
}

function buildCurrentDocument(): SheetDocument {
  const headers = normalizeHeaders(columnHeaders.value)
  const normalizedRows = trimTrailingBlankRows(rows.value.map((row) => normalizeRow(row, headers)))
  const entitySnapshot = buildCurrentEntitySnapshot(headers, normalizedRows)
  const normalizedGridRows = sheetGridRows.value.map((row) => normalizeRow(row, headers))
  return {
    schema_version: 1,
    columns: headers,
    column_ids: [...columnEntityIds.value],
    rows: entitySnapshot.rows,
    row_ids: [...dataRowEntityIds.value],
    grid_rows: buildGridRowsWithInlineLinks(
      normalizedGridRows,
      entitySnapshot.entity_rows,
      entitySnapshot.entity_columns,
      entitySnapshot.entity_cells,
    ),
    data_start_row: sheetHeaderRowCount.value,
    field_row_index: columnHeaderLevel.value,
    merged_cells: normalizeMergedCells(mergedCells.value, sheetHeaderRowCount.value + totalRowCount.value, headers.length),
    formula_reference_origin: 'sheet_v2',
    header_groups: normalizeHeaderGroups(headerGroups.value, headers.length),
    cell_meta: stripCellLinksFromMetaMap(entitySnapshot.cell_meta),
    entity_columns: entitySnapshot.entity_columns,
    entity_rows: entitySnapshot.entity_rows,
    entity_cells: stripCellLinksFromEntityCellMap(entitySnapshot.entity_cells),
    column_configs: normalizeColumnConfigs(columnConfigs.value, headers),
    column_widths: headers.map((_, index) => columnWidths.value[index] ?? getAutoColumnWidth(
      index,
      headers,
      normalizedRows,
      normalizeColumnConfigs(columnConfigs.value, headers),
    )),
    view_settings: normalizeSheetViewSettings(sheetViewSettings.value, headers.length),
    defined_names: serializeDefinedNameItems(sheetDefinedNames.value),
  }
}

function getEntitySourceDataRowIndex(sourceRowCount: number, dataStartRow: number, loadedRowCount: number, localDataIndex: number) {
  const sequentialIndex = dataStartRow + localDataIndex
  if (sourceRowCount <= dataStartRow + loadedRowCount) {
    return sequentialIndex
  }

  const documentDataIndex = getDocumentRowIndex(localDataIndex)
  const documentIndex = dataStartRow + documentDataIndex
  return documentIndex >= dataStartRow && documentIndex < sourceRowCount ? documentIndex : sequentialIndex
}

function initializeSheetEntitiesFromDocument(
  document: SheetDocument,
  headers: string[],
  dataStartRow: number,
  fieldRowIndex: number,
  normalizedRows: SheetRow[],
  normalizedCellMeta: SheetCellMetaMap,
) {
  const entityColumns = normalizeEntityColumns(document.entity_columns, headers)
  const sourceColumnIds = Array.isArray(document.column_ids) ? document.column_ids : []
  columnEntityIds.value = entityColumns.map((column, index) => (
    normalizeSheetEntityId(sourceColumnIds[index]) || column.id
  ))

  const sourceEntityRows = normalizeEntityRows(
    document.entity_rows,
    dataStartRow,
    fieldRowIndex,
    Math.max(
      normalizedRows.length,
      Array.isArray(document.entity_rows) ? Math.max(0, document.entity_rows.length - dataStartRow) : 0,
    ),
  )
  const headerRows = sourceEntityRows.slice(0, dataStartRow)
  const fallbackHeaderRows = normalizeEntityRows([], dataStartRow, fieldRowIndex, 0)
  headerRowEntityIds.value = Array.from({ length: dataStartRow }, (_, index) => (
    headerRows[index]?.id ?? fallbackHeaderRows[index]?.id ?? createSheetEntityId('header')
  ))
  const sourceRowIds = Array.isArray(document.row_ids) ? document.row_ids : []
  const rowIdsArePaged = sourceRowIds.length === normalizedRows.length
  dataRowEntityIds.value = normalizedRows.map((row, localIndex) => {
    const sourceIndex = getEntitySourceDataRowIndex(sourceEntityRows.length, dataStartRow, normalizedRows.length, localIndex)
    const sourceRowIdIndex = rowIdsArePaged ? localIndex : getDocumentRowIndex(localIndex)
    return normalizeSheetEntityId(sourceRowIds[sourceRowIdIndex])
      || sourceEntityRows[sourceIndex]?.id
      || createFallbackSheetEntityId('row', getDocumentRowIndex(localIndex), row.join('\u001f'))
  })

  const normalizedEntityCells = normalizeEntityCellMap(document.entity_cells)
  const sourceGridRows = Array.isArray(document.grid_rows)
    ? document.grid_rows.map((row) => normalizeRow(row, headers))
    : [
      ...sheetGridRows.value.slice(0, dataStartRow).map((row) => normalizeRow(row, headers)),
      ...normalizedRows,
    ]
  const nextCells: SheetEntityCellMap = {}
  const writeCell = (
    targetRowId: string,
    sourceRowId: string,
    documentRow: number,
    row: SheetRow,
  ) => {
    if (!targetRowId) {
      return
    }
    const rowCells: Record<string, SheetEntityCell> = {}
    entityColumns.forEach((column, columnIndex) => {
      const existingCell = normalizedEntityCells[sourceRowId]?.[column.id]
        ?? normalizedEntityCells[targetRowId]?.[column.id]
        ?? null
      const existingMeta = getEntityCellMeta(existingCell)
      const legacyMeta = normalizedCellMeta[createCellMetaKey(documentRow, columnIndex)] ?? null
      const effectiveMeta = documentRow < dataStartRow
        ? reconcileHeaderEntityCellMeta(legacyMeta, existingMeta)
        : mergeCellMetaEntries(legacyMeta, existingMeta)
      const cell = extractEntityCellForSave(row[columnIndex] ?? '', effectiveMeta)
      if (cell) {
        rowCells[column.id] = cell
      }
    })
    if (Object.keys(rowCells).length) {
      nextCells[targetRowId] = rowCells
    }
  }

  headerRowEntityIds.value.forEach((rowId, rowIndex) => {
    const sourceRowId = sourceEntityRows[rowIndex]?.id ?? rowId
    writeCell(rowId, sourceRowId, rowIndex, normalizeRow(sourceGridRows[rowIndex], headers))
  })
  normalizedRows.forEach((row, localIndex) => {
    const sourceIndex = getEntitySourceDataRowIndex(sourceEntityRows.length, dataStartRow, normalizedRows.length, localIndex)
    const sourceRowId = sourceEntityRows[sourceIndex]?.id ?? dataRowEntityIds.value[localIndex]
    writeCell(
      dataRowEntityIds.value[localIndex],
      sourceRowId,
      dataStartRow + getDocumentRowIndex(localIndex),
      normalizeRow(row, headers),
    )
  })
  entityCells.value = nextCells
}

function isFormulaExpression(value: unknown) {
  return typeof value === 'string' && value.startsWith('=')
}

function getFormulaStringEndQuote(startQuote: string) {
  if (startQuote === '“') {
    return '”'
  }
  if (startQuote === '‘') {
    return '’'
  }
  return startQuote
}

function isFormulaStringQuote(char: string) {
  return char === '"' || char === '\'' || char === '“' || char === '”' || char === '‘' || char === '’'
}

function findNextNonWhitespaceIndex(value: string, startIndex: number) {
  for (let index = startIndex; index < value.length; index += 1) {
    if (!/\s/.test(value[index])) {
      return index
    }
  }
  return -1
}

function normalizeFormulaStringContentForDoubleQuote(content: string) {
  return content.replace(/"/g, '""')
}

function normalizeFormulaStringContentForSingleQuote(content: string) {
  return content.replace(/'/g, "''")
}

function readNormalizedFormulaStringToken(value: string, startIndex: number) {
  const startQuote = value[startIndex]
  const endQuote = getFormulaStringEndQuote(startQuote)
  let content = ''

  for (let index = startIndex + 1; index < value.length; index += 1) {
    const char = value[index]
    if (char === endQuote) {
      if ((startQuote === '"' || startQuote === '\'') && value[index + 1] === endQuote) {
        content += endQuote
        index += 1
        continue
      }

      const nextNonWhitespaceIndex = findNextNonWhitespaceIndex(value, index + 1)
      if (nextNonWhitespaceIndex >= 0 && value[nextNonWhitespaceIndex] === '!') {
        return {
          endIndex: index,
          value: `'${normalizeFormulaStringContentForSingleQuote(content)}'`,
        }
      }

      return {
        endIndex: index,
        value: `"${normalizeFormulaStringContentForDoubleQuote(content)}"`,
      }
    }

    content += char
  }

  return {
    endIndex: value.length - 1,
    value: value.slice(startIndex),
  }
}

function readFormulaFunctionAlias(value: string, startIndex: number) {
  const aliases = [
    { source: '日期解析', target: 'DATE_PARSE' },
    { source: 'DATEDIF', target: 'DATEDIF_COMPAT' },
    { source: 'TEXTJOIN', target: 'TEXTJOIN_COMPAT' },
  ]
  for (const alias of aliases) {
    if (value.slice(startIndex, startIndex + alias.source.length).toUpperCase() !== alias.source) {
      continue
    }
    const nextIndex = findNextNonWhitespaceIndex(value, startIndex + alias.source.length)
    if (nextIndex >= 0 && (value[nextIndex] === '(' || value[nextIndex] === '（')) {
      return {
        endIndex: startIndex + alias.source.length - 1,
        value: alias.target,
      }
    }
  }
  return null
}

function isFormulaIdentifierChar(char: string | undefined) {
  return !!char && /[\p{L}\p{N}_.]/u.test(char)
}

function readFormulaBooleanLiteral(value: string, startIndex: number) {
  for (const source of ['TRUE', 'FALSE']) {
    if (value.slice(startIndex, startIndex + source.length).toUpperCase() !== source) {
      continue
    }
    if (isFormulaIdentifierChar(value[startIndex - 1]) || isFormulaIdentifierChar(value[startIndex + source.length])) {
      continue
    }

    const nextIndex = findNextNonWhitespaceIndex(value, startIndex + source.length)
    if (nextIndex >= 0 && (value[nextIndex] === '(' || value[nextIndex] === '（')) {
      continue
    }

    return {
      endIndex: startIndex + source.length - 1,
      value: `${source}()`,
    }
  }
  return null
}

function normalizeFormulaInputExpression(value: string) {
  if (!isFormulaExpression(value)) {
    return value
  }

  let normalized = ''
  for (let index = 0; index < value.length; index += 1) {
    const char = value[index]
    if (isFormulaStringQuote(char)) {
      const token = readNormalizedFormulaStringToken(value, index)
      normalized += token.value
      index = token.endIndex
      continue
    }

    const functionAlias = readFormulaFunctionAlias(value, index)
    if (functionAlias) {
      normalized += functionAlias.value
      index = functionAlias.endIndex
      continue
    }

    const booleanLiteral = readFormulaBooleanLiteral(value, index)
    if (booleanLiteral) {
      normalized += booleanLiteral.value
      index = booleanLiteral.endIndex
      continue
    }

    if (char === '，') {
      normalized += ','
      continue
    }
    if (char === '（') {
      normalized += '('
      continue
    }
    if (char === '）') {
      normalized += ')'
      continue
    }
    normalized += char
  }
  return normalized
}

function normalizeFormulaExpressionForEngine(value: string) {
  return normalizeFormulaInputExpression(value)
}

function getCurrentFormulaDisplayRowOffset() {
  return effectivePaginationEnabled.value ? pageRowOffset.value : 0
}

function normalizeFormulaExpressionForPagedEngine(
  value: string,
  rowOffset: number,
  dataRowCount: number,
  headerRowCount: number,
) {
  const normalizedFormula = normalizeFormulaExpressionForEngine(value)
  if (rowOffset <= 0) {
    return normalizedFormula
  }

  return remapFormulaCellReferences(normalizedFormula, (sourceRowIndex) => {
    if (sourceRowIndex < headerRowCount) {
      return sourceRowIndex
    }
    const localDataRowIndex = sourceRowIndex - headerRowCount - rowOffset
    return localDataRowIndex >= 0 && localDataRowIndex < dataRowCount
      ? headerRowCount + localDataRowIndex
      : null
  })
}

function normalizeFormulaEngineCellValue(cellValue: string): FormulaEngineCellValue {
  if (isFormulaExpression(cellValue)) {
    return cellValue
  }
  return cellValue === '' ? null : cellValue
}

function isFormulaErrorValue(value: unknown): value is { value: string } {
  return (
    !!value
    && typeof value === 'object'
    && typeof (value as { value?: unknown }).value === 'string'
    && (value as { value: string }).value.startsWith('#')
  )
}

function createFormulaCellModel(
  formula: string,
  calculatedValue: unknown,
  config: SheetColumnConfig | ColumnSettingsDraft | undefined,
): FormulaCellModel {
  // Excel separates Formula, Value/Value2, and Text. JavaScript has no VBA
  // Date/Currency coercion layer, so Value and Value2 are equivalent for now.
  return {
    formula,
    value: calculatedValue,
    value2: calculatedValue,
    text: formatCellDisplayValueCached(calculatedValue, config),
  }
}

function getDisplayFormatCacheKey(config: SheetColumnConfig | ColumnSettingsDraft | undefined) {
  return [
    config?.value_type ?? 'text',
    config?.display_format ?? '',
  ].join(':')
}

function formatCellDisplayValueCached(
  value: unknown,
  config: SheetColumnConfig | ColumnSettingsDraft | undefined,
) {
  const normalizedValue = normalizeCellValue(value)
  const cacheKey = `${getDisplayFormatCacheKey(config)}:${normalizedValue}`
  const cached = cellDisplayTextCache.get(cacheKey)
  if (cached != null) {
    return cached
  }

  const formattedValue = formatCellDisplayValue(normalizedValue, config)
  if (cellDisplayTextCache.size > 5000) {
    cellDisplayTextCache.clear()
  }
  cellDisplayTextCache.set(cacheKey, formattedValue)
  return formattedValue
}

function normalizeRegexFlags(value: unknown) {
  const rawFlags = normalizeCellValue(value).trim()
  const allowedFlags = new Set(['d', 'g', 'i', 'm', 's', 'u', 'v', 'y'])
  let flags = ''
  for (const flag of rawFlags) {
    if (!allowedFlags.has(flag) || flags.includes(flag)) {
      continue
    }
    flags += flag
  }
  return flags
}

function buildGlobalRegexFlags(value: unknown) {
  const flags = normalizeRegexFlags(value)
  return flags.includes('g') ? flags : `${flags}g`
}

function normalizePythonRegexReplacement(value: unknown) {
  return normalizeCellValue(value)
    .replace(/\\g<(\d+)>/g, '$$$1')
    .replace(/\\([1-9]\d*)/g, '$$$1')
}

function replaceRegexWithCount(text: string, regex: RegExp, replacement: string, count: number) {
  if (count <= 0) {
    return text.replace(regex, replacement)
  }

  let replacedCount = 0
  return text.replace(regex, (...args: unknown[]) => {
    if (replacedCount >= count) {
      return normalizeCellValue(args[0])
    }
    replacedCount += 1
    return replacement.replace(/\$(\d+)/g, (_match, groupIndex: string) => (
      normalizeCellValue(args[Number(groupIndex)] ?? '')
    ))
  })
}

type FormulaDateParts = {
  year: number
  month: number
  day: number
  hour?: number
  minute?: number
  second?: number
  timePrecision?: 'minute' | 'second'
}

function normalizeDateParsePattern(value: unknown) {
  const pattern = normalizeCellValue(value).trim().toLowerCase().replace(/[^ymd]/g, '')
  return pattern || 'yyyymmdd'
}

function normalizeTwoDigitYear(value: number) {
  return value >= 70 ? 1900 + value : 2000 + value
}

function isValidDateParts(parts: FormulaDateParts) {
  if (
    !Number.isInteger(parts.year)
    || !Number.isInteger(parts.month)
    || !Number.isInteger(parts.day)
    || parts.year < 1
    || parts.month < 1
    || parts.month > 12
    || parts.day < 1
    || parts.day > 31
  ) {
    return false
  }
  const date = new Date(Date.UTC(parts.year, parts.month - 1, parts.day))
  return (
    date.getUTCFullYear() === parts.year
    && date.getUTCMonth() === parts.month - 1
    && date.getUTCDate() === parts.day
  )
}

function hasFormulaTimeParts(parts: FormulaDateParts) {
  return Number.isInteger(parts.hour) && Number.isInteger(parts.minute)
}

function isValidFormulaTimeParts(parts: FormulaDateParts) {
  if (!hasFormulaTimeParts(parts)) {
    return true
  }
  const hour = parts.hour ?? 0
  const minute = parts.minute ?? 0
  const second = parts.second ?? 0
  return (
    hour >= 0
    && hour <= 23
    && minute >= 0
    && minute <= 59
    && Number.isInteger(second)
    && second >= 0
    && second <= 59
  )
}

function parseOptionalFormulaTimeParts(hourValue: string | undefined, minuteValue: string | undefined, secondValue: string | undefined) {
  if (hourValue == null) {
    return {}
  }

  const hour = Number(hourValue)
  const minute = minuteValue == null ? 0 : Number(minuteValue)
  const second = secondValue == null ? 0 : Number(secondValue)
  const parts: Partial<FormulaDateParts> = {
    hour,
    minute,
    second,
    timePrecision: secondValue == null ? 'minute' : 'second',
  }
  return isValidFormulaTimeParts(parts as FormulaDateParts) ? parts : null
}

function formulaDatePartsToSerial(parts: FormulaDateParts) {
  const dateSerial = Math.floor(Date.UTC(parts.year, parts.month - 1, parts.day) / MS_PER_DAY) + EXCEL_DATE_UNIX_EPOCH_SERIAL
  if (!hasFormulaTimeParts(parts)) {
    return dateSerial
  }

  const seconds = (parts.hour ?? 0) * 60 * 60 + (parts.minute ?? 0) * 60 + (parts.second ?? 0)
  return dateSerial + seconds / (24 * 60 * 60)
}

function formulaDateSerialToParts(value: number): FormulaDateParts | null {
  if (!Number.isFinite(value)) {
    return null
  }

  const date = new Date(Math.round((value - EXCEL_DATE_UNIX_EPOCH_SERIAL) * MS_PER_DAY))
  const parts = {
    year: date.getUTCFullYear(),
    month: date.getUTCMonth() + 1,
    day: date.getUTCDate(),
    hour: date.getUTCHours(),
    minute: date.getUTCMinutes(),
    second: date.getUTCSeconds(),
  }
  if (!parts.hour && !parts.minute && !parts.second) {
    delete (parts as Partial<FormulaDateParts>).hour
    delete (parts as Partial<FormulaDateParts>).minute
    delete (parts as Partial<FormulaDateParts>).second
  } else {
    ;(parts as FormulaDateParts).timePrecision = 'second'
  }
  return isValidDateParts(parts) && isValidFormulaTimeParts(parts) ? parts : null
}

function formulaDatePartsToUtcDate(parts: FormulaDateParts) {
  return new Date(Date.UTC(parts.year, parts.month - 1, parts.day))
}

function formulaDateSerialToUtcDate(value: number) {
  const parts = formulaDateSerialToParts(Math.floor(value))
  return parts ? formulaDatePartsToUtcDate(parts) : null
}

function formulaUtcDateToSerial(value: Date) {
  return Math.floor(value.getTime() / MS_PER_DAY) + EXCEL_DATE_UNIX_EPOCH_SERIAL
}

function parseSeparatedFormulaDate(value: unknown) {
  const text = normalizeCellValue(value).trim()
  const match = text.match(/^(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?$/)
  if (!match) {
    return null
  }
  const parts = {
    year: Number(match[1]),
    month: Number(match[2]),
    day: Number(match[3]),
  }
  return isValidDateParts(parts) ? parts : null
}

function parseCompactFormulaDate(value: unknown, patternValue: unknown) {
  const text = normalizeCellValue(value)
  const pattern = normalizeDateParsePattern(patternValue)
  let parts: FormulaDateParts | null = null

  if (pattern === 'yyyymmdd' || pattern === 'yymmdd') {
    const eightDigitMatch = text.match(/\d{8}/)
    if (eightDigitMatch) {
      const digits = eightDigitMatch[0]
      parts = {
        year: Number(digits.slice(0, 4)),
        month: Number(digits.slice(4, 6)),
        day: Number(digits.slice(6, 8)),
      }
    } else {
      const sixDigitMatch = text.match(/\d{6}/)
      if (sixDigitMatch) {
        const digits = sixDigitMatch[0]
        parts = {
          year: normalizeTwoDigitYear(Number(digits.slice(0, 2))),
          month: Number(digits.slice(2, 4)),
          day: Number(digits.slice(4, 6)),
        }
      }
    }
  }

  if (!parts || !isValidDateParts(parts)) {
    return null
  }
  return parts
}

function normalizeFormulaDateSerial(value: unknown) {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return Math.floor(value)
  }

  const text = normalizeCellValue(value).trim()
  if (!text) {
    return null
  }
  const numericValue = Number(text)
  if (Number.isFinite(numericValue)) {
    return Math.floor(numericValue)
  }

  const parts = parseSeparatedFormulaDate(text)
    ?? parseCompactFormulaDate(text, 'yyyymmdd')
  return parts ? formulaDatePartsToSerial(parts) : null
}

function getFormulaFullYearsBetween(start: Date, end: Date) {
  let years = end.getUTCFullYear() - start.getUTCFullYear()
  const endMonth = end.getUTCMonth()
  const startMonth = start.getUTCMonth()
  if (endMonth < startMonth || (endMonth === startMonth && end.getUTCDate() < start.getUTCDate())) {
    years -= 1
  }
  return years
}

function getFormulaFullMonthsBetween(start: Date, end: Date) {
  let months = (end.getUTCFullYear() - start.getUTCFullYear()) * 12 + end.getUTCMonth() - start.getUTCMonth()
  if (end.getUTCDate() < start.getUTCDate()) {
    months -= 1
  }
  return months
}

function daysInFormulaUtcMonth(year: number, monthIndex: number) {
  return new Date(Date.UTC(year, monthIndex + 1, 0)).getUTCDate()
}

function calculateFormulaDateDif(startSerial: number, endSerial: number, unitValue: unknown) {
  const unit = normalizeCellValue(unitValue).trim().toUpperCase()
  const start = formulaDateSerialToUtcDate(startSerial)
  const end = formulaDateSerialToUtcDate(endSerial)
  if (!start || !end || endSerial < startSerial) {
    return null
  }

  const days = Math.floor(endSerial) - Math.floor(startSerial)
  if (unit === 'D') {
    return days
  }
  if (unit === 'Y') {
    return getFormulaFullYearsBetween(start, end)
  }
  if (unit === 'M') {
    return getFormulaFullMonthsBetween(start, end)
  }
  if (unit === 'YM') {
    return ((getFormulaFullMonthsBetween(start, end) % 12) + 12) % 12
  }
  if (unit === 'MD') {
    if (end.getUTCDate() >= start.getUTCDate()) {
      return end.getUTCDate() - start.getUTCDate()
    }
    const previousEndMonthDayCount = daysInFormulaUtcMonth(end.getUTCFullYear(), end.getUTCMonth() - 1)
    return previousEndMonthDayCount - start.getUTCDate() + end.getUTCDate()
  }
  if (unit === 'YD') {
    const adjustedStart = new Date(Date.UTC(end.getUTCFullYear(), start.getUTCMonth(), start.getUTCDate()))
    if (adjustedStart > end) {
      adjustedStart.setUTCFullYear(adjustedStart.getUTCFullYear() - 1)
    }
    return Math.floor((end.getTime() - adjustedStart.getTime()) / MS_PER_DAY)
  }

  return null
}

function padDatePart(value: number) {
  return String(value).padStart(2, '0')
}

function formatFormulaTime(parts: FormulaDateParts) {
  if (!hasFormulaTimeParts(parts)) {
    return ''
  }
  const hour = padDatePart(parts.hour ?? 0)
  const minute = padDatePart(parts.minute ?? 0)
  const second = padDatePart(parts.second ?? 0)
  return parts.timePrecision === 'minute' && second === '00'
    ? `${hour}:${minute}`
    : `${hour}:${minute}:${second}`
}

function isMinuteFormatToken(format: string, index: number, tokenLength: number) {
  return format[index - 1] === ':' || format[index + tokenLength] === ':'
}

function readFormulaDateFormatToken(format: string, index: number, parts: FormulaDateParts) {
  const rest = format.slice(index).toLowerCase()
  if (rest.startsWith('yyyy')) {
    return { length: 4, value: String(parts.year), isTime: false }
  }
  if (rest.startsWith('yy')) {
    return { length: 2, value: padDatePart(parts.year % 100), isTime: false }
  }
  if (rest.startsWith('hh')) {
    return { length: 2, value: padDatePart(parts.hour ?? 0), isTime: true }
  }
  if (rest.startsWith('h')) {
    return { length: 1, value: String(parts.hour ?? 0), isTime: true }
  }
  if (rest.startsWith('ss')) {
    return { length: 2, value: padDatePart(parts.second ?? 0), isTime: true }
  }
  if (rest.startsWith('s')) {
    return { length: 1, value: String(parts.second ?? 0), isTime: true }
  }
  if (rest.startsWith('mm')) {
    const isTime = isMinuteFormatToken(format, index, 2)
    return {
      length: 2,
      value: padDatePart(isTime ? (parts.minute ?? 0) : parts.month),
      isTime,
    }
  }
  if (rest.startsWith('m')) {
    const isTime = isMinuteFormatToken(format, index, 1)
    return {
      length: 1,
      value: String(isTime ? (parts.minute ?? 0) : parts.month),
      isTime,
    }
  }
  if (rest.startsWith('dd')) {
    return { length: 2, value: padDatePart(parts.day), isTime: false }
  }
  if (rest.startsWith('d')) {
    return { length: 1, value: String(parts.day), isTime: false }
  }
  return null
}

function formatFormulaDate(parts: FormulaDateParts, formatValue: unknown, options: { appendSourceTime?: boolean } = {}) {
  const format = normalizeCellValue(formatValue).trim() || DEFAULT_DATE_DISPLAY_FORMAT
  let result = ''
  let hasTimeToken = false

  for (let index = 0; index < format.length;) {
    const token = readFormulaDateFormatToken(format, index, parts)
    if (token) {
      result += token.value
      hasTimeToken ||= token.isTime
      index += token.length
    } else {
      result += format[index]
      index += 1
    }
  }

  const sourceTime = formatFormulaTime(parts)
  return options.appendSourceTime && sourceTime && !hasTimeToken
    ? `${result} ${sourceTime}`
    : result
}

function splitDisplayFormatArguments(value: string) {
  const args: string[] = []
  let current = ''
  let depth = 0
  let quoteEnd = ''
  let quoteStart = ''

  for (let index = 0; index < value.length; index += 1) {
    const char = value[index]
    if (quoteEnd) {
      current += char
      if (char === quoteEnd) {
        if ((quoteStart === '"' || quoteStart === '\'') && value[index + 1] === quoteEnd) {
          current += value[index + 1]
          index += 1
          continue
        }
        quoteEnd = ''
        quoteStart = ''
      }
      continue
    }

    if (isFormulaStringQuote(char)) {
      quoteStart = char
      quoteEnd = getFormulaStringEndQuote(char)
      current += char
      continue
    }

    if (char === '(' || char === '（') {
      depth += 1
      current += char
      continue
    }
    if (char === ')' || char === '）') {
      depth = Math.max(0, depth - 1)
      current += char
      continue
    }
    if ((char === ',' || char === '，') && depth === 0) {
      args.push(current.trim())
      current = ''
      continue
    }
    current += char
  }

  args.push(current.trim())
  return args
}

function readDisplayFormatCaseArguments(value: string) {
  const trimmed = value.trim()
  const match = trimmed.match(/^case\s*\(/i)
  if (!match) {
    return null
  }

  const openIndex = match[0].lastIndexOf('(')
  let depth = 0
  let quoteEnd = ''
  let quoteStart = ''
  for (let index = openIndex; index < trimmed.length; index += 1) {
    const char = trimmed[index]
    if (quoteEnd) {
      if (char === quoteEnd) {
        if ((quoteStart === '"' || quoteStart === '\'') && trimmed[index + 1] === quoteEnd) {
          index += 1
          continue
        }
        quoteEnd = ''
        quoteStart = ''
      }
      continue
    }
    if (isFormulaStringQuote(char)) {
      quoteStart = char
      quoteEnd = getFormulaStringEndQuote(char)
      continue
    }
    if (char === '(' || char === '（') {
      depth += 1
      continue
    }
    if (char === ')' || char === '）') {
      depth -= 1
      if (depth === 0) {
        return trimmed.slice(index + 1).trim()
          ? null
          : splitDisplayFormatArguments(trimmed.slice(openIndex + 1, index))
      }
    }
  }
  return null
}

function unquoteDisplayFormatArgument(value: string) {
  const trimmed = value.trim()
  if (trimmed.length < 2) {
    return trimmed
  }

  const start = trimmed[0]
  const end = trimmed[trimmed.length - 1]
  if ((start === '"' && end === '"') || (start === '\'' && end === '\'')) {
    return trimmed.slice(1, -1).replace(new RegExp(`${start}${start}`, 'g'), start)
  }
  if ((start === '“' && end === '”') || (start === '‘' && end === '’')) {
    return trimmed.slice(1, -1)
  }
  return trimmed
}

function getNumericDisplayFormatValue(value: unknown) {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value
  }
  const text = normalizeCellValue(value).trim()
  return /^[-+]?(?:\d+(?:\.\d+)?|\.\d+)$/.test(text) ? Number(text) : null
}

function evaluateDisplayFormatCaseCondition(
  condition: string,
  value: unknown,
  context: { valueType: ColumnValueType; dateParts: FormulaDateParts | null },
) {
  const normalized = condition.trim().toLowerCase().replace(/\s+/g, '')
  if (!normalized) {
    return false
  }

  if (normalized === 'is_current_year') {
    return !!context.dateParts && context.dateParts.year === new Date().getFullYear()
  }

  const comparisonMatch = normalized.match(/^(>=|<=|==|=|>|<|!=|<>)([-+]?(?:\d+(?:\.\d+)?|\.\d+))$/)
  if (comparisonMatch) {
    const numericValue = getNumericDisplayFormatValue(value)
    if (numericValue == null) {
      return false
    }
    const target = Number(comparisonMatch[2])
    switch (comparisonMatch[1]) {
      case '>':
        return numericValue > target
      case '<':
        return numericValue < target
      case '>=':
        return numericValue >= target
      case '<=':
        return numericValue <= target
      case '!=':
      case '<>':
        return numericValue !== target
      default:
        return numericValue === target
    }
  }

  return false
}

function resolveDisplayFormatPattern(
  displayFormat: string,
  value: unknown,
  context: { valueType: ColumnValueType; dateParts: FormulaDateParts | null },
) {
  const normalizedFormat = normalizeCellValue(displayFormat).trim()
  const caseArgs = readDisplayFormatCaseArguments(normalizedFormat)
  if (!caseArgs || caseArgs.length < 3) {
    return normalizedFormat
  }

  const hasDefault = caseArgs.length % 2 === 1
  const conditionArgCount = hasDefault ? caseArgs.length - 1 : caseArgs.length
  for (let index = 0; index + 1 < conditionArgCount; index += 2) {
    if (evaluateDisplayFormatCaseCondition(caseArgs[index], value, context)) {
      return unquoteDisplayFormatArgument(caseArgs[index + 1])
    }
  }

  return hasDefault ? unquoteDisplayFormatArgument(caseArgs[caseArgs.length - 1]) : ''
}

function parseDateDisplayValue(value: unknown): FormulaDateParts | null {
  if (typeof value === 'number') {
    return formulaDateSerialToParts(value)
  }

  const text = normalizeCellValue(value).trim()
  if (!text) {
    return null
  }

  if (/^-?\d+(?:\.\d+)?$/.test(text)) {
    const serialParts = formulaDateSerialToParts(Number(text))
    if (serialParts) {
      return serialParts
    }
  }

  const separatedMatch = text.match(/^(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?(?:[ T]+(\d{1,2})(?::(\d{1,2})(?::(\d{1,2}))?)?)?$/)
  if (separatedMatch) {
    const timeParts = parseOptionalFormulaTimeParts(separatedMatch[4], separatedMatch[5], separatedMatch[6])
    if (!timeParts) {
      return null
    }
    const parts = {
      year: Number(separatedMatch[1]),
      month: Number(separatedMatch[2]),
      day: Number(separatedMatch[3]),
      ...timeParts,
    }
    return isValidDateParts(parts) && isValidFormulaTimeParts(parts) ? parts : null
  }

  const compactMatch = text.match(/^(\d{4})(\d{2})(\d{2})(?:(\d{2})(\d{2})(\d{2})?)?$/)
  if (compactMatch) {
    const timeParts = parseOptionalFormulaTimeParts(compactMatch[4], compactMatch[5], compactMatch[6])
    if (!timeParts) {
      return null
    }
    const parts = {
      year: Number(compactMatch[1]),
      month: Number(compactMatch[2]),
      day: Number(compactMatch[3]),
      ...timeParts,
    }
    return isValidDateParts(parts) && isValidFormulaTimeParts(parts) ? parts : null
  }

  return null
}

function formatBasicDisplayValue(value: unknown) {
  if (value == null) {
    return ''
  }
  if (isFormulaErrorValue(value)) {
    return value.value
  }
  if (typeof value === 'number') {
    return Number.isFinite(value) ? String(value) : '#NUM!'
  }
  if (typeof value === 'boolean') {
    return value ? 'TRUE' : 'FALSE'
  }
  return normalizeCellValue(value)
}

function parsePercentDisplayNumber(value: unknown) {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : null
  }
  if (isFormulaErrorValue(value)) {
    return null
  }

  const text = normalizeCellValue(value).trim()
  if (!text) {
    return null
  }

  const percentMatch = text.match(/^([-+]?(?:\d+(?:\.\d+)?|\.\d+))%$/)
  if (percentMatch) {
    return Number(percentMatch[1]) / 100
  }

  if (/^[-+]?(?:\d+(?:\.\d+)?|\.\d+)$/.test(text)) {
    return Number(text)
  }
  return null
}

function getPercentDisplayDecimalPlaces(displayFormat: string) {
  const normalized = normalizeCellValue(displayFormat).trim() || DEFAULT_PERCENT_DISPLAY_FORMAT
  const match = normalized.match(/\.(0+)%$/)
  return match ? match[1].length : 0
}

function formatPercentDisplayValue(value: unknown, displayFormat: string) {
  if (value == null || normalizeCellValue(value).trim() === '') {
    return ''
  }
  if (isFormulaErrorValue(value)) {
    return value.value
  }

  const numberValue = parsePercentDisplayNumber(value)
  if (numberValue == null) {
    return formatBasicDisplayValue(value)
  }

  const decimalPlaces = getPercentDisplayDecimalPlaces(displayFormat)
  const percentValue = numberValue * 100
  const rounded = Math.abs(percentValue) < 0.5 / (10 ** decimalPlaces)
    ? 0
    : percentValue
  return `${rounded.toFixed(decimalPlaces)}%`
}

function formatDateEditText(value: unknown) {
  const parts = parseDateDisplayValue(value)
  return parts
    ? formatFormulaDate(parts, hasFormulaTimeParts(parts)
      ? (parts.timePrecision === 'minute' ? 'yyyy/mm/dd hh:mm' : 'yyyy/mm/dd hh:mm:ss')
      : 'yyyy/mm/dd')
    : normalizeCellValue(value)
}

function normalizeDateInputValue(value: string) {
  const parts = parseDateDisplayValue(value)
  return parts ? String(formulaDatePartsToSerial(parts)) : value
}

function normalizePercentInputValue(value: string) {
  const numberValue = parsePercentDisplayNumber(value)
  return numberValue == null ? value : String(numberValue)
}

function formatCellDisplayValue(value: unknown, config: SheetColumnConfig | ColumnSettingsDraft | undefined) {
  const columnConfig = normalizeColumnConfig(config)
  if (columnConfig.value_type === 'date') {
    if (value == null || normalizeCellValue(value).trim() === '') {
      return ''
    }
    if (isFormulaErrorValue(value)) {
      return value.value
    }

    const parts = parseDateDisplayValue(value)
    if (parts) {
      const displayPattern = resolveDisplayFormatPattern(columnConfig.display_format, value, {
        valueType: columnConfig.value_type,
        dateParts: parts,
      })
      return formatFormulaDate(parts, displayPattern, { appendSourceTime: true })
    }
  }
  if (columnConfig.value_type === 'percent') {
    return formatPercentDisplayValue(value, columnConfig.display_format)
  }

  return formatBasicDisplayValue(value)
}

function registerSheetFormulaPlugins(module: unknown) {
  if (sheetFormulaPluginRegistered || !module || typeof module !== 'object') {
    return
  }

  const formulaModule = module as Record<string, unknown>
  const HyperFormula = formulaModule.HyperFormula as FormulaEngineClass | undefined
  const hasRegisteredSheetFormulas = (
    !!HyperFormula?.getFunctionPlugin?.('RE_SUB')
    && !!HyperFormula.getFunctionPlugin?.('DATE_PARSE')
    && !!HyperFormula.getFunctionPlugin?.('DATEDIF_COMPAT')
    && !!HyperFormula.getFunctionPlugin?.('TEXTJOIN_COMPAT')
  )
  if (!HyperFormula?.registerFunctionPlugin || hasRegisteredSheetFormulas) {
    sheetFormulaPluginRegistered = true
    return
  }

  const FunctionPlugin = formulaModule.FunctionPlugin as new (...args: unknown[]) => {
    runFunction: (
      args: unknown[],
      state: unknown,
      metadata: unknown,
      implementation: (...args: unknown[]) => unknown,
    ) => unknown
    metadata: (name: string) => unknown
  }
  const FunctionArgumentType = formulaModule.FunctionArgumentType as Record<string, unknown> | undefined
  const CellError = formulaModule.CellError as (new (type: unknown, message?: string) => unknown) | undefined
  const ErrorType = formulaModule.ErrorType as Record<string, unknown> | undefined
  if (
    !FunctionPlugin
    || !FunctionArgumentType?.STRING
    || !FunctionArgumentType?.NUMBER
    || !FunctionArgumentType?.ANY
    || !CellError
    || !ErrorType?.VALUE
  ) {
    return
  }

  class SheetFormulaPlugin extends FunctionPlugin {
    static implementedFunctions = {
      RE_SUB: {
        method: 'reSub',
        parameters: [
          { argumentType: FunctionArgumentType.STRING },
          { argumentType: FunctionArgumentType.STRING },
          { argumentType: FunctionArgumentType.STRING },
          { argumentType: FunctionArgumentType.NUMBER, defaultValue: 0 },
          { argumentType: FunctionArgumentType.STRING, defaultValue: '' },
        ],
      },
      DATE_PARSE: {
        method: 'dateParse',
        parameters: [
          { argumentType: FunctionArgumentType.STRING },
          { argumentType: FunctionArgumentType.STRING, defaultValue: 'yyyymmdd' },
          { argumentType: FunctionArgumentType.STRING, defaultValue: '' },
        ],
      },
      DATEDIF_COMPAT: {
        method: 'dateDifCompat',
        parameters: [
          { argumentType: FunctionArgumentType.ANY },
          { argumentType: FunctionArgumentType.ANY },
          { argumentType: FunctionArgumentType.STRING },
        ],
      },
      TEXTJOIN_COMPAT: {
        method: 'textJoinCompat',
        parameters: [
          { argumentType: FunctionArgumentType.STRING },
          { argumentType: FunctionArgumentType.ANY },
          { argumentType: FunctionArgumentType.ANY },
        ],
        repeatLastArgs: 1,
        expandRanges: true,
      },
    }

    reSub(ast: { args: unknown[] }, state: unknown) {
      return this.runFunction(
        ast.args,
        state,
        this.metadata('RE_SUB'),
        (pattern: string, replacement: string, text: string, count = 0, flags = '') => {
          try {
            const regex = new RegExp(pattern, buildGlobalRegexFlags(flags))
            return replaceRegexWithCount(
              text,
              regex,
              normalizePythonRegexReplacement(replacement),
              Math.max(0, Math.floor(Number(count) || 0)),
            )
          } catch (error) {
            return new CellError(ErrorType.VALUE, error instanceof Error ? error.message : 'Invalid regular expression')
          }
        },
      )
    }

    dateParse(ast: { args: unknown[] }, state: unknown) {
      return this.runFunction(
        ast.args,
        state,
        this.metadata('DATE_PARSE'),
        (text: string, pattern = 'yyyymmdd') => {
          const parts = parseCompactFormulaDate(text, pattern)
          if (!parts) {
            return new CellError(ErrorType.VALUE, 'Invalid date text')
          }
          return formulaDatePartsToSerial(parts)
        },
      )
    }

    dateDifCompat(ast: { args: unknown[] }, state: unknown) {
      return this.runFunction(
        ast.args,
        state,
        this.metadata('DATEDIF_COMPAT'),
        (startValue: unknown, endValue: unknown, unit: string) => {
          const startSerial = normalizeFormulaDateSerial(startValue)
          const endSerial = normalizeFormulaDateSerial(endValue)
          if (startSerial == null || endSerial == null) {
            return new CellError(ErrorType.VALUE, 'Invalid date value')
          }

          const result = calculateFormulaDateDif(startSerial, endSerial, unit)
          return result == null
            ? new CellError(ErrorType.VALUE, 'Invalid DATEDIF arguments')
            : result
        },
      )
    }

    textJoinCompat(ast: { args: unknown[] }, state: unknown) {
      return this.runFunction(
        ast.args,
        state,
        this.metadata('TEXTJOIN_COMPAT'),
        (delimiter: string, ignoreEmptyValue: unknown, ...items: unknown[]) => {
          const ignoreEmpty = Boolean(ignoreEmptyValue)
          const values = items
            .flat(Number.POSITIVE_INFINITY)
            .map((item) => normalizeCellValue(item))
            .filter((item) => !ignoreEmpty || item !== '')
          return values.join(delimiter)
        },
      )
    }
  }

  HyperFormula.registerFunctionPlugin(SheetFormulaPlugin, {
    enGB: {
      RE_SUB: 'RE_SUB',
      DATE_PARSE: 'DATE_PARSE',
      DATEDIF_COMPAT: 'DATEDIF_COMPAT',
      TEXTJOIN_COMPAT: 'TEXTJOIN_COMPAT',
    },
  })
  sheetFormulaPluginRegistered = true
}

function loadFormulaEngineClass() {
  if (formulaEngineClass.value) {
    return Promise.resolve(formulaEngineClass.value)
  }

  if (!formulaEngineImportPromise) {
    formulaEngineImportPromise = import('hyperformula')
      .then((module) => {
        registerSheetFormulaPlugins(module)
        formulaEngineClass.value = module.HyperFormula as FormulaEngineClass
        return formulaEngineClass.value
      })
      .catch((error) => {
        formulaEngineImportPromise = null
        console.warn('Failed to load sheet formula engine', error)
        return null
      })
  }

  return formulaEngineImportPromise
}

async function ensureFormulaEngineLoaded() {
  if (formulaEngineClass.value) {
    return formulaEngineClass.value
  }

  const FormulaEngine = await loadFormulaEngineClass()
  if (!FormulaEngine) {
    return null
  }
  const formulaDisplayChanged = refreshFormulaDisplayState()
  if (formulaDisplayChanged) {
    renderCurrentHotWithReason('formula-engine-loaded')
  }
  refreshAdaptiveFormulaColumnWidths()
  return FormulaEngine
}

async function waitForInitialFormulaEnginePreload(
  promise: Promise<FormulaEngineClass | null>,
  budgetMs = FORMULA_ENGINE_INITIAL_PRELOAD_BUDGET_MS,
) {
  if (formulaEngineClass.value) {
    return 'ready'
  }
  let timer: ReturnType<typeof setTimeout> | null = null
  const timeoutPromise = new Promise<'timeout'>((resolve) => {
    timer = setTimeout(() => resolve('timeout'), budgetMs)
  })
  const result = await Promise.race([
    promise.then((FormulaEngine) => (FormulaEngine ? 'ready' : 'unavailable')),
    timeoutPromise,
  ])
  if (timer != null) {
    clearTimeout(timer)
  }
  return result
}

function createEmptyFormulaDisplayState(dataStartRow = 0): FormulaDisplayState {
  return {
    cells: [],
    errorKeys: new Set(),
    dataStartRow,
  }
}

function hasFormulaDisplayCells(displayState: FormulaDisplayState | null | undefined) {
  return !!displayState?.cells.some((row) => row.some(Boolean))
}

function rowsHaveFormulaExpressions(sourceRows: SheetRow[]) {
  return sourceRows.some((row) => row.some(isFormulaExpression))
}

function shouldReuseCachedFormulaDisplayState(
  cachedState: FormulaDisplayState | null | undefined,
  headers: string[],
  sourceRows: SheetRow[],
) {
  if (!cachedState) {
    return false
  }
  if (!formulaEngineClass.value || hasFormulaDisplayCells(cachedState)) {
    return true
  }
  const formulaHeaderRows = getCurrentFormulaHeaderRows(headers)
    .map((row) => normalizeRow(row, headers))
  return !rowsHaveFormulaExpressions(formulaHeaderRows) && !rowsHaveFormulaExpressions(sourceRows)
}

function getFormulaDisplayStateCacheValue(signature: string) {
  const cachedState = formulaDisplayStateSignatureCache.get(signature)
  if (!cachedState) {
    return null
  }
  formulaDisplayStateSignatureCache.delete(signature)
  formulaDisplayStateSignatureCache.set(signature, cachedState)
  return cachedState
}

function setFormulaDisplayStateCacheValue(signature: string, state: FormulaDisplayState) {
  formulaDisplayStateSignatureCache.set(signature, state)
  while (formulaDisplayStateSignatureCache.size > FORMULA_DISPLAY_STATE_CACHE_LIMIT) {
    const firstKey = formulaDisplayStateSignatureCache.keys().next().value
    if (firstKey == null) {
      break
    }
    formulaDisplayStateSignatureCache.delete(firstKey)
  }
}

function buildFormulaColumnConfigSignature(
  headers: string[],
  sourceConfigs: Record<string, SheetColumnConfig>,
  formulaCells: Array<{ column: number }>,
) {
  const formulaColumns = Array.from(new Set(formulaCells.map((cell) => cell.column)))
    .sort((left, right) => left - right)
  return formulaColumns.map((column) => {
    const header = headers[column] ?? ''
    return [header, sourceConfigs[header] ?? null]
  })
}

function buildFormulaDisplayStateCacheSignature(
  headers: string[],
  normalizedRows: SheetRow[],
  sourceConfigs: Record<string, SheetColumnConfig>,
  formulaCells: Array<{ row: number; column: number }>,
  rowOffset: number,
  headerRowCount: number,
  namedExpressionContext: SheetFormulaNamedExpressionContext,
) {
  return JSON.stringify({
    headers,
    rows: normalizedRows,
    formulaColumns: buildFormulaColumnConfigSignature(headers, sourceConfigs, formulaCells),
    rowOffset,
    headerRowCount,
    namedExpressions: namedExpressionContext.namedExpressions,
    aliases: namedExpressionContext.aliases,
  })
}

function buildFormulaDisplayStateForRows(
  headers: string[],
  sourceRows: SheetRow[],
  sourceConfigs: Record<string, SheetColumnConfig> = columnConfigs.value,
  options: FormulaDisplayBuildOptions = {},
): FormulaDisplayState {
  const trace = startSheetPerfTrace('sheet.formulaDisplayBuild', {
    detail: {
      source: options.perfSource ?? 'unknown',
      rows: sourceRows.length,
      columns: headers.length,
    },
  })
  let traceFinished = false
  const finishTrace = (exit: string, detail: Record<string, unknown> = {}) => {
    if (traceFinished) {
      return
    }
    traceFinished = true
    trace?.finish({
      detail: {
        source: options.perfSource ?? 'unknown',
        exit,
        rows: sourceRows.length,
        columns: headers.length,
        ...detail,
      },
    })
  }
  const normalizedDataRows = sourceRows.map((row) => normalizeRow(row, headers))
  const normalizedHeaderRows = (options.headerRows ?? getCurrentFormulaHeaderRows(headers))
    .map((row) => normalizeRow(row, headers))
  const headerRowCount = normalizeNonNegativeInt(options.headerRowCount, normalizedHeaderRows.length)
  const normalizedRows = [
    ...normalizedHeaderRows.slice(0, headerRowCount),
    ...normalizedDataRows,
  ]
  trace?.mark('normalize-rows')
  const rowOffset = normalizeNonNegativeInt(options.rowOffset, getCurrentFormulaDisplayRowOffset())
  const formulaCells: Array<{ row: number; column: number }> = []

  normalizedRows.forEach((row, rowIndex) => {
    row.forEach((cellValue, columnIndex) => {
      if (isFormulaExpression(cellValue)) {
        formulaCells.push({ row: rowIndex, column: columnIndex })
      }
    })
  })
  trace?.mark('scan-formulas')

  if (!formulaCells.length) {
    finishTrace('no-formulas', {
      formulaCells: 0,
      normalizedRows: normalizedRows.length,
      headerRowCount,
    })
    return {
      cells: [],
      errorKeys: new Set(),
      dataStartRow: headerRowCount,
    }
  }

  const FormulaEngine = formulaEngineClass.value
  if (!FormulaEngine) {
    void ensureFormulaEngineLoaded()
    finishTrace('engine-not-ready', {
      formulaCells: formulaCells.length,
      normalizedRows: normalizedRows.length,
      headerRowCount,
    })
    return {
      cells: [],
      errorKeys: new Set(),
      dataStartRow: headerRowCount,
    }
  }

  const namedExpressionContext = buildFormulaNamedExpressionContext()
  trace?.mark('named-expressions')
  const cacheSignature = buildFormulaDisplayStateCacheSignature(
    headers,
    normalizedRows,
    sourceConfigs,
    formulaCells,
    rowOffset,
    headerRowCount,
    namedExpressionContext,
  )
  const cachedFormulaDisplayState = getFormulaDisplayStateCacheValue(cacheSignature)
  trace?.mark(cachedFormulaDisplayState ? 'cache-hit' : 'cache-miss')
  if (cachedFormulaDisplayState) {
    finishTrace('cache-hit', {
      formulaCells: formulaCells.length,
      normalizedRows: normalizedRows.length,
      headerRowCount,
      cacheSize: formulaDisplayStateSignatureCache.size,
    })
    return cachedFormulaDisplayState
  }
  const engineColumnCount = getFormulaEngineColumnCount(
    normalizedRows,
    formulaCells,
    headers.length,
    namedExpressionContext.namedExpressions,
  )
  trace?.mark('engine-column-count')
  const engineRows = normalizedRows.map((row) => row.slice(0, engineColumnCount).map((cellValue) => {
    if (!isFormulaExpression(cellValue)) {
      return normalizeFormulaEngineCellValue(cellValue)
    }
    return replaceFormulaDefinedNameAliases(
      normalizeFormulaExpressionForPagedEngine(cellValue, rowOffset, normalizedDataRows.length, headerRowCount),
      namedExpressionContext.aliases,
    )
  }))
  trace?.mark('engine-rows')
  const cells = normalizedRows.map((row) => row.map(() => null as FormulaCellModel | null))
  const errorKeys = new Set<string>()
  trace?.mark('cells-skeleton')
  let engine: FormulaEngineInstance | null = null
  try {
    engine = FormulaEngine.buildFromArray(engineRows, { licenseKey: 'gpl-v3' }, namedExpressionContext.namedExpressions)
    trace?.mark('engine-build')
    formulaCells.forEach(({ row, column }) => {
      const calculatedValue = engine?.getCellValue({ sheet: 0, row, col: column })
      cells[row][column] = createFormulaCellModel(
        normalizedRows[row]?.[column] ?? '',
        calculatedValue,
        sourceConfigs[headers[column] ?? ''],
      )
      if (isFormulaErrorValue(calculatedValue)) {
        errorKeys.add(createCellMetaKey(row, column))
      }
    })
    trace?.mark('cell-models')
  } catch (error) {
    console.warn('Failed to evaluate sheet formulas', error)
    formulaCells.forEach(({ row, column }) => {
      cells[row][column] = {
        formula: normalizedRows[row]?.[column] ?? '',
        value: '#ERROR!',
        value2: '#ERROR!',
        text: '#ERROR!',
      }
      errorKeys.add(createCellMetaKey(row, column))
    })
    trace?.mark('error-cell-models')
    finishTrace('error', {
      formulaCells: formulaCells.length,
      errorKeys: errorKeys.size,
      normalizedRows: normalizedRows.length,
      engineColumns: engineColumnCount,
      originalColumns: headers.length,
      headerRowCount,
    })
  } finally {
    engine?.destroy()
  }

  const nextState = { cells, errorKeys, dataStartRow: headerRowCount }
  setFormulaDisplayStateCacheValue(cacheSignature, nextState)
  finishTrace('ok', {
    formulaCells: formulaCells.length,
    errorKeys: errorKeys.size,
    normalizedRows: normalizedRows.length,
    engineColumns: engineColumnCount,
    originalColumns: headers.length,
    headerRowCount,
    cacheSize: formulaDisplayStateSignatureCache.size,
  })
  return nextState
}

function buildFormulaDefinedNameAliases(items: NoteSheetDefinedNameItem[]): SheetFormulaNameAlias[] {
  const aliases: SheetFormulaNameAlias[] = []
  const seen = new Set<string>()
  items.forEach((item) => {
    const name = normalizeCellValue(item.name).trim()
    const key = name.toLowerCase()
    if (!name || seen.has(key)) {
      return
    }
    seen.add(key)
    aliases.push({
      source: name,
      sourceLower: key,
      alias: `__cy_defined_name_${aliases.length}`,
    })
  })
  return aliases.sort((left, right) => right.source.length - left.source.length)
}

function replaceFormulaDefinedNameAliases(value: string, aliases: SheetFormulaNameAlias[]) {
  if (!aliases.length || !isFormulaExpression(value)) {
    return value
  }

  let result = ''
  let index = 0
  let inString = false
  while (index < value.length) {
    const char = value[index] ?? ''
    if (char === '"') {
      result += char
      if (inString && value[index + 1] === '"') {
        result += value[index + 1]
        index += 2
        continue
      }
      inString = !inString
      index += 1
      continue
    }

    if (!inString) {
      const matchedAlias = aliases.find((alias) => {
        const sourceText = value.slice(index, index + alias.source.length)
        return (
          sourceText.toLowerCase() === alias.sourceLower
          && !isFormulaIdentifierChar(value[index - 1])
          && !isFormulaIdentifierChar(value[index + alias.source.length])
        )
      })
      if (matchedAlias) {
        result += matchedAlias.alias
        index += matchedAlias.source.length
        continue
      }
    }

    result += char
    index += 1
  }
  return result
}

function buildFormulaNamedExpressionContextSignature(
  workbookItems: NoteSheetDefinedNameItem[],
  worksheetItems: NoteSheetDefinedNameItem[],
) {
  return JSON.stringify({
    workbook: workbookItems.map((item) => [item.name, item.formula]),
    worksheet: worksheetItems.map((item) => [item.name, item.formula]),
  })
}

function buildFormulaNamedExpressionContext(): SheetFormulaNamedExpressionContext {
  const workbookItems = normalizeDefinedNameItems(workbookDefinedNames.value, 'workbook')
  const worksheetItems = normalizeDefinedNameItems(sheetDefinedNames.value, 'worksheet')
  const signature = buildFormulaNamedExpressionContextSignature(workbookItems, worksheetItems)
  if (formulaNamedExpressionContextCache?.signature === signature) {
    return formulaNamedExpressionContextCache.context
  }
  const aliases = buildFormulaDefinedNameAliases([...workbookItems, ...worksheetItems])
  const aliasByName = new Map(aliases.map((item) => [item.sourceLower, item.alias]))
  const namedExpressions: SheetFormulaNamedExpression[] = []

  workbookItems.forEach((item) => {
    const alias = aliasByName.get(item.name.toLowerCase())
    if (alias && item.formula) {
      namedExpressions.push({
        name: alias,
        expression: replaceFormulaDefinedNameAliases(item.formula, aliases),
      })
    }
  })
  worksheetItems.forEach((item) => {
    const alias = aliasByName.get(item.name.toLowerCase())
    if (alias && item.formula) {
      namedExpressions.push({
        name: alias,
        expression: replaceFormulaDefinedNameAliases(item.formula, aliases),
        scope: 0,
      })
    }
  })

  const context = { namedExpressions, aliases }
  formulaNamedExpressionContextCache = { signature, context }
  return context
}

function buildFormulaDisplayState(): FormulaDisplayState {
  const headers = normalizeHeaders(columnHeaders.value)
  const headerRows = getCurrentFormulaHeaderRows(headers)
  return buildFormulaDisplayStateForRows(
    headers,
    rows.value,
    columnConfigs.value,
    {
      headerRows,
      headerRowCount: headerRows.length,
    },
  )
}

function getFormulaReferenceMaxColumnIndex(value: string) {
  if (!isFormulaExpression(value)) {
    return -1
  }
  let maxColumnIndex = -1
  FORMULA_CELL_REFERENCE_RE.lastIndex = 0
  value.replace(
    FORMULA_CELL_REFERENCE_RE,
    (
      _match,
      _prefix: string,
      _columnAbsoluteMarker: string,
      columnLabel: string,
    ) => {
      const columnIndex = getExcelColumnIndex(columnLabel)
      if (columnIndex != null && columnIndex > maxColumnIndex) {
        maxColumnIndex = columnIndex
      }
      return _match
    },
  )
  FORMULA_CELL_REFERENCE_RE.lastIndex = 0
  const formulaColumnReferenceRe = /(^|[^A-Za-z0-9_.$])(\$?)([A-Za-z]{1,3})(?::\$?([A-Za-z]{1,3}))(?![A-Za-z0-9_(])/g
  value.replace(
    formulaColumnReferenceRe,
    (
      _match,
      _prefix: string,
      _columnAbsoluteMarker: string,
      startColumnLabel: string,
      endColumnLabel: string,
    ) => {
      const startColumnIndex = getExcelColumnIndex(startColumnLabel)
      const endColumnIndex = getExcelColumnIndex(endColumnLabel)
      if (startColumnIndex != null && startColumnIndex > maxColumnIndex) {
        maxColumnIndex = startColumnIndex
      }
      if (endColumnIndex != null && endColumnIndex > maxColumnIndex) {
        maxColumnIndex = endColumnIndex
      }
      return _match
    },
  )
  return maxColumnIndex
}

function formulaRequiresFullWidthEngine(value: string) {
  return isFormulaExpression(value) && (
    value.includes('!')
    || /\b(?:INDIRECT|OFFSET)\s*\(/i.test(value)
  )
}

function getFormulaEngineColumnCount(
  normalizedRows: SheetRow[],
  formulaCells: Array<{ row: number; column: number }>,
  columnCount: number,
  namedExpressions: SheetFormulaNamedExpression[],
) {
  let maxColumnIndex = -1
  formulaCells.forEach(({ row, column }) => {
    const cellValue = normalizedRows[row]?.[column] ?? ''
    if (formulaRequiresFullWidthEngine(cellValue)) {
      maxColumnIndex = columnCount - 1
      return
    }
    maxColumnIndex = Math.max(maxColumnIndex, column)
    maxColumnIndex = Math.max(maxColumnIndex, getFormulaReferenceMaxColumnIndex(cellValue))
  })
  namedExpressions.forEach((item) => {
    if (formulaRequiresFullWidthEngine(item.expression)) {
      maxColumnIndex = columnCount - 1
      return
    }
    maxColumnIndex = Math.max(maxColumnIndex, getFormulaReferenceMaxColumnIndex(item.expression))
  })
  return Math.min(columnCount, Math.max(1, maxColumnIndex + 1))
}

function areFormulaDisplayCellsVisuallyEqual(left: FormulaCellModel | null | undefined, right: FormulaCellModel | null | undefined) {
  if (!left && !right) {
    return true
  }
  if (!left || !right) {
    return false
  }
  return left.formula === right.formula
    && left.text === right.text
}

function areFormulaDisplayStatesVisuallyEqual(left: FormulaDisplayState, right: FormulaDisplayState) {
  if (left.dataStartRow !== right.dataStartRow || left.errorKeys.size !== right.errorKeys.size) {
    return false
  }
  for (const key of left.errorKeys) {
    if (!right.errorKeys.has(key)) {
      return false
    }
  }
  if (left.cells.length !== right.cells.length) {
    return false
  }
  return left.cells.every((leftRow, rowIndex) => {
    const rightRow = right.cells[rowIndex] ?? []
    if (leftRow.length !== rightRow.length) {
      return false
    }
    return leftRow.every((leftCell, columnIndex) => (
      areFormulaDisplayCellsVisuallyEqual(leftCell, rightRow[columnIndex])
    ))
  })
}

function refreshFormulaDisplayState() {
  const nextState = buildFormulaDisplayState()
  const changed = !areFormulaDisplayStatesVisuallyEqual(formulaDisplayState.value, nextState)
  formulaDisplayState.value = nextState
  return changed
}

function getFormulaDisplayTextFromState(
  displayState: FormulaDisplayState | null,
  rowIndex: number,
  columnIndex: number,
) {
  const gridRowIndex = (displayState?.dataStartRow ?? sheetHeaderRowCount.value) + rowIndex
  return displayState?.cells[gridRowIndex]?.[columnIndex]?.text ?? ''
}

function getFormulaCellModel(rowIndex: number, columnIndex: number) {
  if (rowIndex < 0 || columnIndex < 0) {
    return null
  }
  const row = rows.value[rowIndex]
  if (!row || !isFormulaExpression(row[columnIndex])) {
    return null
  }
  return getFormulaCellModelAtGridRow(formulaDisplayState.value.dataStartRow + rowIndex, columnIndex)
}

function getFormulaCellModelAtGridRow(gridRowIndex: number, columnIndex: number) {
  if (gridRowIndex < 0 || columnIndex < 0) {
    return null
  }
  return formulaDisplayState.value.cells[gridRowIndex]?.[columnIndex] ?? null
}

function getColumnConfigByIndex(
  columnIndex: number,
  headers = columnHeaders.value,
  sourceConfigs: Record<string, SheetColumnConfig> = columnConfigs.value,
) {
  return sourceConfigs[headers[columnIndex] ?? '']
}

function getCellDisplayText(
  rowIndex: number,
  columnIndex: number,
  rawValue: unknown,
  displayState?: FormulaDisplayState | null,
  headers = columnHeaders.value,
  sourceConfigs: Record<string, SheetColumnConfig> = columnConfigs.value,
) {
  const normalizedValue = normalizeCellValue(rawValue)
  if (isFormulaExpression(normalizedValue)) {
    const state = displayState === undefined ? formulaDisplayState.value : displayState
    return getFormulaDisplayTextFromState(state, rowIndex, columnIndex)
  }
  return formatCellDisplayValueCached(normalizedValue, getColumnConfigByIndex(columnIndex, headers, sourceConfigs))
}

function getCellSemanticValue(rowIndex: number, columnIndex: number, rawValue: unknown) {
  const normalizedValue = normalizeCellValue(rawValue)
  if (!isFormulaExpression(normalizedValue)) {
    return normalizedValue
  }
  return getFormulaCellModel(rowIndex, columnIndex)?.value2 ?? ''
}

function normalizeColumnFilterQuery(value: unknown) {
  return normalizeCellValue(value).trim()
}

function normalizeColumnFilterSearchText(value: unknown) {
  return normalizeCellValue(value).trim().toLowerCase()
}

function normalizeColumnFilterOptionValue(value: unknown) {
  return normalizeCellValue(value).trim()
}

function formatColumnFilterCount(value: unknown) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) {
    return '0'
  }
  return Math.max(0, Math.round(numeric)).toLocaleString('zh-CN')
}

function getColumnFilterOptionLabel(value: string) {
  return value || '(空白)'
}

function getColumnFilterOptionGroupKey(option: ColumnFilterOptionView) {
  const label = option.label.trim()
  if (!label || label === '(空白)') {
    return ''
  }

  const match = label.match(/^([^\s/\\:：,，、|;；()（）\[\]【】\-]+)(?:[\s/\\:：,，、|;；()（）\[\]【】\-]|$)/)
  const key = match?.[1]?.trim() ?? ''
  return key.length >= 2 ? key : ''
}

function getGroupedColumnFilterChildLabel(option: ColumnFilterOptionView, groupLabel: string) {
  const label = option.label.trim()
  if (!label || label === groupLabel) {
    return option.label
  }

  const suffix = label
    .slice(groupLabel.length)
    .replace(/^[\s/\\:：,，、|;；()（）\[\]【】\-]+/, '')
    .trim()
  return suffix || option.label
}

function buildColumnFilterOptionEntries(options: ColumnFilterOptionView[]): ColumnFilterOptionListEntry[] {
  if (options.length < COLUMN_FILTER_OPTION_GROUP_MIN_CHILDREN) {
    return options.map((option) => ({ kind: 'option', option }))
  }

  const buckets = new Map<string, ColumnFilterOptionView[]>()
  options.forEach((option) => {
    const key = getColumnFilterOptionGroupKey(option)
    if (!key) {
      return
    }
    buckets.set(key, [...(buckets.get(key) ?? []), option])
  })

  const groupKeys = new Set(
    [...buckets.entries()]
      .filter(([, children]) => children.length >= COLUMN_FILTER_OPTION_GROUP_MIN_CHILDREN)
      .map(([key]) => key),
  )
  if (!groupKeys.size) {
    return options.map((option) => ({ kind: 'option', option }))
  }

  const emittedGroups = new Set<string>()
  return options.flatMap((option) => {
    const key = getColumnFilterOptionGroupKey(option)
    if (!key || !groupKeys.has(key)) {
      return [{ kind: 'option', option } satisfies ColumnFilterOptionListEntry]
    }
    if (emittedGroups.has(key)) {
      return []
    }

    emittedGroups.add(key)
    const children = (buckets.get(key) ?? []).map((child) => ({
      ...child,
      displayLabel: getGroupedColumnFilterChildLabel(child, key),
    }))
    const selectedCount = children.filter((child) => child.selected).length
    const expanded = expandedColumnFilterOptionGroups.value.has(key)
      || (selectedCount > 0 && selectedCount < children.length)
    return [{
      kind: 'group',
      group: {
        key,
        label: key,
        count: children.reduce((sum, child) => sum + child.count, 0),
        selected: selectedCount === children.length,
        indeterminate: selectedCount > 0 && selectedCount < children.length,
        expanded,
        children,
      },
    } satisfies ColumnFilterOptionListEntry]
  })
}

function normalizeColumnFilterExcludedValues(value: unknown) {
  if (!Array.isArray(value)) {
    return []
  }

  const seen = new Set<string>()
  const values: string[] = []
  value.forEach((item) => {
    const normalized = normalizeColumnFilterOptionValue(item)
    if (seen.has(normalized)) {
      return
    }
    seen.add(normalized)
    values.push(normalized)
  })
  return values
}

function formatColumnFilterDateParts(parts: FormulaDateParts) {
  return `${parts.year}-${String(parts.month).padStart(2, '0')}-${String(parts.day).padStart(2, '0')}`
}

function formatDateInputValue(value: Date) {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`
}

function normalizeColumnFilterDateValue(value: unknown) {
  const parts = parseDateDisplayValue(value)
  return parts ? formatColumnFilterDateParts(parts) : ''
}

function normalizeColumnFilterDateRange(value: unknown): Pick<ColumnFilterState, 'dateStart' | 'dateEnd'> {
  const source = Array.isArray(value) ? value : []
  const dateStart = normalizeColumnFilterDateValue(source[0])
  const dateEnd = normalizeColumnFilterDateValue(source[1])
  if (dateStart && dateEnd && dateStart > dateEnd) {
    return { dateStart: dateEnd, dateEnd: dateStart }
  }
  return { dateStart, dateEnd }
}

function getColumnFilterDateDraftRange(state: ColumnFilterState) {
  return state.dateStart && state.dateEnd ? [state.dateStart, state.dateEnd] : []
}

function normalizeColumnFilterNumberOperator(value: unknown): ColumnFilterNumberOperator {
  return COLUMN_FILTER_NUMBER_OPERATOR_OPTIONS.some((option) => option.value === value)
    ? value as ColumnFilterNumberOperator
    : DEFAULT_COLUMN_FILTER_NUMBER_OPERATOR
}

function parseColumnFilterNumberValue(value: unknown) {
  if (typeof value === 'number') {
    return Number.isFinite(value) ? value : Number.NaN
  }

  let text = normalizeCellValue(value).trim()
  if (!text) {
    return Number.NaN
  }

  let sign = 1
  const parenthesizedNegative = text.match(/^\((.+)\)$/)
  if (parenthesizedNegative) {
    sign = -1
    text = parenthesizedNegative[1].trim()
  }

  let multiplier = 1
  if (/%$/.test(text)) {
    multiplier = 0.01
    text = text.replace(/%$/, '')
  }
  if (/万$/.test(text)) {
    multiplier *= 10_000
    text = text.replace(/万$/, '')
  } else if (/亿$/.test(text)) {
    multiplier *= 100_000_000
    text = text.replace(/亿$/, '')
  }

  const normalized = text.replace(/[￥¥,，\s]/g, '')
  if (!/^[-+]?(?:\d+(?:\.\d+)?|\.\d+)$/.test(normalized)) {
    return Number.NaN
  }
  return Number(normalized) * multiplier * sign
}

function normalizeColumnFilterNumberInput(value: unknown) {
  const text = normalizeCellValue(value).trim()
  return Number.isFinite(parseColumnFilterNumberValue(text)) ? text : ''
}

function createEmptyColumnFilterNumberState(): Pick<ColumnFilterState, 'numberOperator' | 'numberValue' | 'numberValueTo'> {
  return {
    numberOperator: DEFAULT_COLUMN_FILTER_NUMBER_OPERATOR,
    numberValue: '',
    numberValueTo: '',
  }
}

function normalizeColumnFilterNumberState(value: unknown): Pick<ColumnFilterState, 'numberOperator' | 'numberValue' | 'numberValueTo'> {
  if (!value || typeof value !== 'object') {
    return createEmptyColumnFilterNumberState()
  }

  const record = value as Record<string, unknown>
  const numberOperator = normalizeColumnFilterNumberOperator(record.numberOperator ?? record.number_operator)
  let numberValue = normalizeColumnFilterNumberInput(record.numberValue ?? record.number_value)
  let numberValueTo = numberOperator === 'between'
    ? normalizeColumnFilterNumberInput(record.numberValueTo ?? record.number_value_to)
    : ''

  if (numberOperator === 'between' && numberValue && numberValueTo) {
    const leftNumber = parseColumnFilterNumberValue(numberValue)
    const rightNumber = parseColumnFilterNumberValue(numberValueTo)
    if (Number.isFinite(leftNumber) && Number.isFinite(rightNumber) && leftNumber > rightNumber) {
      [numberValue, numberValueTo] = [numberValueTo, numberValue]
    }
  }

  return { numberOperator, numberValue, numberValueTo }
}

function isColumnFilterNumberStateActive(state: ColumnFilterState) {
  if (!Number.isFinite(parseColumnFilterNumberValue(state.numberValue))) {
    return false
  }
  if (state.numberOperator !== 'between') {
    return true
  }
  return Number.isFinite(parseColumnFilterNumberValue(state.numberValueTo))
}

function normalizeColumnFilterState(value: unknown): ColumnFilterState {
  if (typeof value === 'string') {
    return {
      query: normalizeColumnFilterQuery(value),
      excludedValues: [],
      dateStart: '',
      dateEnd: '',
      ...createEmptyColumnFilterNumberState(),
    }
  }
  if (!value || typeof value !== 'object') {
    return {
      query: '',
      excludedValues: [],
      dateStart: '',
      dateEnd: '',
      ...createEmptyColumnFilterNumberState(),
    }
  }

  const record = value as Record<string, unknown>
  const legacyRange = normalizeColumnFilterDateRange(record.dateRange ?? record.date_range)
  const explicitDateStart = normalizeColumnFilterDateValue(record.dateStart ?? record.date_start)
  const explicitDateEnd = normalizeColumnFilterDateValue(record.dateEnd ?? record.date_end)
  const dateStart = explicitDateStart || legacyRange.dateStart
  const dateEnd = explicitDateEnd || legacyRange.dateEnd
  const numberState = normalizeColumnFilterNumberState(record)
  return {
    query: normalizeColumnFilterQuery(record.query),
    excludedValues: normalizeColumnFilterExcludedValues(record.excludedValues ?? record.excluded_values),
    ...(dateStart && dateEnd && dateStart > dateEnd
      ? { dateStart: dateEnd, dateEnd: dateStart }
      : { dateStart, dateEnd }),
    ...numberState,
  }
}

function isColumnFilterStateEmpty(state: ColumnFilterState) {
  return (
    !state.query
    && state.excludedValues.length === 0
    && !state.dateStart
    && !state.dateEnd
    && !isColumnFilterNumberStateActive(state)
  )
}

function getColumnFilterState(header: string) {
  return normalizeColumnFilterState(columnFilters.value[header])
}

function setColumnFilterState(header: string, state: ColumnFilterState) {
  const normalized = normalizeColumnFilterState(state)
  const nextFilters = { ...columnFilters.value }
  if (isColumnFilterStateEmpty(normalized)) {
    delete nextFilters[header]
  } else {
    nextFilters[header] = normalized
  }
  columnFilters.value = nextFilters
}

function isColumnFilterEnabled(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  return !!header && normalizeColumnConfig(columnConfigs.value[header]).filter_enabled
}

function isColumnFilterOptionMode(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  return !!header && normalizeColumnConfig(columnConfigs.value[header]).value_mode === 'fixed_options'
}

function isColumnFilterDateMode(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  return !!header && normalizeColumnConfig(columnConfigs.value[header]).value_type === 'date'
}

function isColumnFilterNumberMode(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  const valueType = header ? normalizeColumnConfig(columnConfigs.value[header]).value_type : null
  return valueType === 'number' || valueType === 'percent'
}

function getColumnFilterOptions(columnIndex: number): ColumnFilterOptionStat[] {
  const counts = new Map<string, number>()
  rows.value.forEach((row, rowIndex) => {
    const rawValue = row?.[columnIndex] ?? ''
    const displayText = getCellDisplayText(rowIndex, columnIndex, rawValue)
    const value = normalizeColumnFilterOptionValue(displayText)
    counts.set(value, (counts.get(value) ?? 0) + 1)
  })

  return [...counts.entries()]
    .map(([value, count]) => ({
      value,
      label: getColumnFilterOptionLabel(value),
      count,
    }))
    .sort((left, right) => (
      right.count - left.count
      || HASH_COLOR_SEED_COLLATOR.compare(left.label, right.label)
    ))
}

function normalizeExternalRowFilterProgram(value?: ExternalSheetRowFilterProgram | null): NormalizedExternalSheetRowFilterProgram {
  return {
    default: typeof value?.default === 'boolean' ? value.default : false,
    rules: Array.isArray(value?.rules) ? value.rules.map((rule) => ({
      action: rule.action === 'exclude' || rule.action === 'filter' ? rule.action : 'include',
      matcher: normalizeExternalRowFilterMatcher(rule.matcher),
    })) : [],
  }
}

function normalizeExternalRowFilterMatcher(value?: ExternalSheetRowFilterMatcher | null): NormalizedExternalSheetRowFilterMatcher {
  const kind = value?.kind === 'none' || value?.kind === 'field' || value?.kind === 'full_text_contains'
    ? value.kind
    : 'all'
  return {
    kind,
    field: typeof value?.field === 'string' ? value.field : null,
    op: value?.op ?? (kind === 'field' ? 'contains' : null),
    value: value?.value ?? '',
    values: Array.isArray(value?.values) ? value.values : [],
  }
}

function isExternalRowFilterProgramActive(program: NormalizedExternalSheetRowFilterProgram) {
  return program.rules.some((rule) => isExternalRowFilterRuleMeaningful(rule))
}

function isExternalRowFilterRuleMeaningful(rule: NormalizedExternalSheetRowFilterRule) {
  const matcher = normalizeExternalRowFilterMatcher(rule.matcher)
  if (matcher.kind === 'none') return true
  if (matcher.kind === 'all') return rule.action !== 'include'
  if (matcher.kind === 'full_text_contains') return String(matcher.value ?? '').trim() !== ''
  if (matcher.kind !== 'field' || !matcher.field) return false
  if (matcher.op === 'between' || matcher.op === 'in' || matcher.op === 'not_in') {
    return matcher.values.some((item) => String(item ?? '').trim() !== '')
  }
  return String(matcher.value ?? '').trim() !== ''
}

function doesRowMatchExternalRowFilterProgram(
  row: SheetRow,
  rowIndex: number,
  program: NormalizedExternalSheetRowFilterProgram,
) {
  let decision = program.default
  for (const rule of program.rules) {
    const matcher = normalizeExternalRowFilterMatcher(rule.matcher)
    if (!isExternalRowFilterRuleMeaningful({ ...rule, matcher })) {
      continue
    }
    const matched = doesRowMatchExternalRowFilterMatcher(row, rowIndex, matcher)
    if (rule.action === 'filter') {
      decision = decision && matched
    } else if (rule.action === 'exclude') {
      decision = decision && !matched
    } else {
      decision = decision || matched
    }
  }
  return decision
}

function doesRowMatchExternalRowFilterMatcher(
  row: SheetRow,
  rowIndex: number,
  matcher: NormalizedExternalSheetRowFilterMatcher,
) {
  if (matcher.kind === 'all') return true
  if (matcher.kind === 'none') return false
  if (matcher.kind === 'full_text_contains') {
    const keyword = normalizeColumnFilterSearchText(String(matcher.value ?? ''))
    if (!keyword) return true
    return row.some((rawValue, columnIndex) => {
      const displayText = getCellDisplayText(rowIndex, columnIndex, rawValue)
      return normalizeColumnFilterSearchText(displayText).includes(keyword)
    })
  }
  if (matcher.kind !== 'field' || !matcher.field) return true

  const columnIndex = getExternalRowFilterFieldIndex(matcher.field)
  if (columnIndex < 0) return true
  const displayText = getCellDisplayText(rowIndex, columnIndex, row[columnIndex] ?? '')
  return compareExternalRowFilterValue(displayText, matcher)
}

function getExternalRowFilterFieldIndex(field: string) {
  const normalizedField = normalizeCellValue(field).trim()
  return columnHeaders.value.findIndex((header) => normalizeCellValue(header).trim() === normalizedField)
}

function compareExternalRowFilterValue(
  rawText: string,
  matcher: NormalizedExternalSheetRowFilterMatcher,
) {
  const op = matcher.op || 'contains'
  const text = normalizeCellValue(rawText).trim()
  const value = normalizeCellValue(matcher.value).trim()
  const values = matcher.values.map((item) => normalizeCellValue(item).trim())

  if (op === 'contains') return normalizeColumnFilterSearchText(text).includes(normalizeColumnFilterSearchText(value))
  if (op === 'not_contains') return !normalizeColumnFilterSearchText(text).includes(normalizeColumnFilterSearchText(value))
  if (op === 'eq') return text === value
  if (op === 'neq') return text !== value
  if (op === 'in') return values.includes(text)
  if (op === 'not_in') return !values.includes(text)
  if (op === 'between') {
    if (values.length < 2 || !values[0] || !values[1]) return true
    return compareExternalComparableValue(text, values[0]) >= 0
      && compareExternalComparableValue(text, values[1]) <= 0
  }
  if (op === 'gte') return compareExternalComparableValue(text, value) >= 0
  if (op === 'lte') return compareExternalComparableValue(text, value) <= 0
  return true
}

function compareExternalComparableValue(left: string, right: string) {
  const leftNumber = parseExternalNumber(left)
  const rightNumber = parseExternalNumber(right)
  if (Number.isFinite(leftNumber) && Number.isFinite(rightNumber)) {
    return leftNumber - rightNumber
  }

  const leftDate = parseExternalDate(left)
  const rightDate = parseExternalDate(right)
  if (Number.isFinite(leftDate) && Number.isFinite(rightDate)) {
    return leftDate - rightDate
  }

  return left.localeCompare(right, 'zh-Hans-CN', { numeric: true, sensitivity: 'base' })
}

function parseExternalNumber(value: string) {
  const normalized = value.replace(/[,，￥¥\s]/g, '')
  if (!normalized || !/^[+-]?\d+(\.\d+)?$/.test(normalized)) return Number.NaN
  return Number(normalized)
}

function parseExternalDate(value: string) {
  const match = value.trim().match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})/)
  if (!match) return Number.NaN
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
  return date.getTime()
}

function getColumnFilterDateDayValue(value: unknown) {
  const parts = parseDateDisplayValue(value)
  if (!parts) {
    return Number.NaN
  }
  return Date.UTC(parts.year, parts.month - 1, parts.day) / 86_400_000
}

function getRowColumnFilterDateDayValue(rowIndex: number, columnIndex: number, rawValue: unknown) {
  const semanticValue = getCellSemanticValue(rowIndex, columnIndex, rawValue)
  const semanticDay = getColumnFilterDateDayValue(semanticValue)
  if (Number.isFinite(semanticDay)) {
    return semanticDay
  }

  const rawDay = getColumnFilterDateDayValue(rawValue)
  if (Number.isFinite(rawDay)) {
    return rawDay
  }

  return getColumnFilterDateDayValue(getCellDisplayText(rowIndex, columnIndex, rawValue))
}

function getRowColumnFilterNumberValue(rowIndex: number, columnIndex: number, rawValue: unknown) {
  const semanticValue = getCellSemanticValue(rowIndex, columnIndex, rawValue)
  const semanticNumber = parseColumnFilterNumberValue(semanticValue)
  if (Number.isFinite(semanticNumber)) {
    return semanticNumber
  }

  const rawNumber = parseColumnFilterNumberValue(rawValue)
  if (Number.isFinite(rawNumber)) {
    return rawNumber
  }

  return parseColumnFilterNumberValue(getCellDisplayText(rowIndex, columnIndex, rawValue))
}

function doesNumberValueMatchColumnFilter(
  value: number,
  operator: ColumnFilterNumberOperator,
  left: number,
  right: number,
) {
  if (operator === 'eq') return value === left
  if (operator === 'neq') return value !== left
  if (operator === 'gt') return value > left
  if (operator === 'gte') return value >= left
  if (operator === 'lt') return value < left
  if (operator === 'lte') return value <= left
  if (operator === 'between') return value >= left && value <= right
  return true
}

function isColumnFilterActive(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  if (!header || !isColumnFilterEnabled(columnIndex)) {
    return false
  }
  const state = getColumnFilterState(header)
  return (
    state.query !== ''
    || (isColumnFilterOptionMode(columnIndex) && state.excludedValues.length > 0)
    || (isColumnFilterDateMode(columnIndex) && (!!state.dateStart || !!state.dateEnd))
    || (isColumnFilterNumberMode(columnIndex) && isColumnFilterNumberStateActive(state))
  )
}

function getActiveColumnFilterEntries() {
  return columnHeaders.value
    .map((header, columnIndex) => {
      const state = getColumnFilterState(header)
      const excludedValues = isColumnFilterOptionMode(columnIndex)
        ? state.excludedValues
        : []
      const dateMode = isColumnFilterDateMode(columnIndex)
      const numberMode = isColumnFilterNumberMode(columnIndex)
      return {
        header,
        columnIndex,
        query: state.query,
        excludedValues: new Set(excludedValues),
        dateStartDay: dateMode ? getColumnFilterDateDayValue(state.dateStart) : Number.NaN,
        dateEndDay: dateMode ? getColumnFilterDateDayValue(state.dateEnd) : Number.NaN,
        numberOperator: state.numberOperator,
        numberValue: numberMode ? parseColumnFilterNumberValue(state.numberValue) : Number.NaN,
        numberValueTo: numberMode ? parseColumnFilterNumberValue(state.numberValueTo) : Number.NaN,
      }
    })
    .filter((item) => (
      isColumnFilterEnabled(item.columnIndex)
      && (
        item.query !== ''
        || item.excludedValues.size > 0
        || Number.isFinite(item.dateStartDay)
        || Number.isFinite(item.dateEndDay)
        || (
          Number.isFinite(item.numberValue)
          && (item.numberOperator !== 'between' || Number.isFinite(item.numberValueTo))
        )
      )
    ))
}

function doesRowMatchColumnFilters(row: SheetRow, rowIndex: number) {
  for (const filter of activeColumnFilterEntries.value) {
    const rawValue = row[filter.columnIndex] ?? ''
    const displayText = getCellDisplayText(rowIndex, filter.columnIndex, rawValue)
    if (
      filter.query
      && !normalizeColumnFilterSearchText(displayText).includes(normalizeColumnFilterSearchText(filter.query))
    ) {
      return false
    }
    if (filter.excludedValues.has(normalizeColumnFilterOptionValue(displayText))) {
      return false
    }
    if (Number.isFinite(filter.dateStartDay) || Number.isFinite(filter.dateEndDay)) {
      const dayValue = getRowColumnFilterDateDayValue(rowIndex, filter.columnIndex, rawValue)
      if (!Number.isFinite(dayValue)) {
        return false
      }
      if (Number.isFinite(filter.dateStartDay) && dayValue < filter.dateStartDay) {
        return false
      }
      if (Number.isFinite(filter.dateEndDay) && dayValue > filter.dateEndDay) {
        return false
      }
    }
    if (
      Number.isFinite(filter.numberValue)
      && (filter.numberOperator !== 'between' || Number.isFinite(filter.numberValueTo))
    ) {
      const numberValue = getRowColumnFilterNumberValue(rowIndex, filter.columnIndex, rawValue)
      if (!Number.isFinite(numberValue)) {
        return false
      }
      if (!doesNumberValueMatchColumnFilter(
        numberValue,
        filter.numberOperator,
        filter.numberValue,
        filter.numberValueTo,
      )) {
        return false
      }
    }
  }
  return true
}

function pruneColumnFilters() {
  const nextFilters: Record<string, ColumnFilterState> = {}
  columnHeaders.value.forEach((header, columnIndex) => {
    if (!isColumnFilterEnabled(columnIndex)) {
      return
    }
    const state = getColumnFilterState(header)
    const normalized: ColumnFilterState = {
      query: state.query,
      excludedValues: isColumnFilterOptionMode(columnIndex) ? state.excludedValues : [],
      dateStart: isColumnFilterDateMode(columnIndex) ? state.dateStart : '',
      dateEnd: isColumnFilterDateMode(columnIndex) ? state.dateEnd : '',
      ...(isColumnFilterNumberMode(columnIndex)
        ? normalizeColumnFilterNumberState(state)
        : createEmptyColumnFilterNumberState()),
    }
    if (!isColumnFilterStateEmpty(normalized)) {
      nextFilters[header] = normalized
    }
  })
  if (JSON.stringify(nextFilters) !== JSON.stringify(columnFilters.value)) {
    columnFilters.value = nextFilters
  }
  const popoverColumn = columnFilterPopover.value.columnIndex
  if (popoverColumn != null && !isColumnFilterEnabled(popoverColumn)) {
    closeColumnFilterPopover()
  }
}

function getCellTextForLayout(rowIndex: number, columnIndex: number, rawValue: unknown) {
  return getCellDisplayText(rowIndex, columnIndex, rawValue)
}

function getExcelColumnIndex(label: string) {
  let index = 0
  const normalizedLabel = label.toUpperCase()
  for (const char of normalizedLabel) {
    const charCode = char.charCodeAt(0)
    if (charCode < 65 || charCode > 90) {
      return null
    }
    index = index * 26 + charCode - 64
  }
  return index - 1
}

function applyFormulaReferenceColumnCase(label: string, sourceLabel: string) {
  return sourceLabel === sourceLabel.toLowerCase() ? label.toLowerCase() : label
}

function shiftFormulaCellReferences(formula: string, rowDelta: number, columnDelta: number) {
  if (!isFormulaExpression(formula) || (!rowDelta && !columnDelta)) {
    return formula
  }

  return formula.replace(
    FORMULA_CELL_REFERENCE_RE,
    (
      _match,
      prefix: string,
      columnAbsoluteMarker: string,
      columnLabel: string,
      rowAbsoluteMarker: string,
      rowLabel: string,
    ) => {
      const sourceColumnIndex = getExcelColumnIndex(columnLabel)
      const sourceRowNumber = Number(rowLabel)
      if (sourceColumnIndex == null || !Number.isInteger(sourceRowNumber) || sourceRowNumber < 1) {
        return `${prefix}#REF!`
      }

      const nextColumnIndex = columnAbsoluteMarker ? sourceColumnIndex : sourceColumnIndex + columnDelta
      const nextRowNumber = rowAbsoluteMarker ? sourceRowNumber : sourceRowNumber + rowDelta
      if (nextColumnIndex < 0 || nextRowNumber < 1) {
        return `${prefix}#REF!`
      }

      const nextColumnLabel = applyFormulaReferenceColumnCase(getExcelColumnLabel(nextColumnIndex), columnLabel)
      return `${prefix}${columnAbsoluteMarker}${nextColumnLabel}${rowAbsoluteMarker}${nextRowNumber}`
    },
  )
}

function remapFormulaCellReferences(
  value: unknown,
  rowIndexMapper?: (rowIndex: number) => number | null,
  columnIndexMapper?: (columnIndex: number) => number | null,
) {
  const formula = normalizeCellValue(value)
  if (!isFormulaExpression(formula)) {
    return formula
  }

  return formula.replace(
    FORMULA_CELL_REFERENCE_RE,
    (
      _match,
      prefix: string,
      columnAbsoluteMarker: string,
      columnLabel: string,
      rowAbsoluteMarker: string,
      rowLabel: string,
    ) => {
      const sourceColumnIndex = getExcelColumnIndex(columnLabel)
      const sourceRowNumber = Number(rowLabel)
      if (sourceColumnIndex == null || !Number.isInteger(sourceRowNumber) || sourceRowNumber < 1) {
        return `${prefix}#REF!`
      }

      const sourceRowIndex = sourceRowNumber - 1
      const nextColumnIndex = columnIndexMapper ? columnIndexMapper(sourceColumnIndex) : sourceColumnIndex
      const nextRowIndex = rowIndexMapper ? rowIndexMapper(sourceRowIndex) : sourceRowIndex
      if (nextColumnIndex == null || nextRowIndex == null || nextColumnIndex < 0 || nextRowIndex < 0) {
        return `${prefix}#REF!`
      }

      const nextColumnLabel = applyFormulaReferenceColumnCase(getExcelColumnLabel(nextColumnIndex), columnLabel)
      return `${prefix}${columnAbsoluteMarker}${nextColumnLabel}${rowAbsoluteMarker}${nextRowIndex + 1}`
    },
  )
}

function remapRowsFormulaReferencesByRowDelta(sourceRows: SheetRow[], rowDelta: number) {
  if (rowDelta === 0) {
    return sourceRows
  }

  let changed = false
  const nextRows = sourceRows.map((row) => row.map((cellValue) => {
    if (!isFormulaExpression(cellValue)) {
      return cellValue
    }
    const nextValue = remapFormulaCellReferences(cellValue, (rowIndex) => {
      const nextRowIndex = rowIndex + rowDelta
      return nextRowIndex >= 0 ? nextRowIndex : null
    })
    if (nextValue !== cellValue) {
      changed = true
    }
    return nextValue
  }))
  return changed ? nextRows : sourceRows
}

function remapRowsFormulaReferencesForHeaderRowCountChange(
  sourceRows: SheetRow[],
  previousHeaderRowCount: number,
  nextHeaderRowCount: number,
) {
  const delta = nextHeaderRowCount - previousHeaderRowCount
  if (delta === 0) {
    return sourceRows
  }

  let changed = false
  const nextRows = sourceRows.map((row) => row.map((cellValue) => {
    if (!isFormulaExpression(cellValue)) {
      return cellValue
    }

    const nextValue = remapFormulaCellReferences(cellValue, (rowIndex) => {
      if (delta > 0) {
        return rowIndex >= previousHeaderRowCount ? rowIndex + delta : rowIndex
      }
      if (rowIndex >= nextHeaderRowCount && rowIndex < previousHeaderRowCount) {
        return null
      }
      return rowIndex >= previousHeaderRowCount ? rowIndex + delta : rowIndex
    })
    if (nextValue !== cellValue) {
      changed = true
    }
    return nextValue
  }))
  return changed ? nextRows : sourceRows
}

function normalizeAutofillRange(range: SheetAutofillRange) {
  const topStart = range.getTopStartCorner()
  const bottomEnd = range.getBottomEndCorner()
  const startRow = Math.min(topStart.row, bottomEnd.row)
  const endRow = Math.max(topStart.row, bottomEnd.row)
  const startColumn = Math.min(topStart.col, bottomEnd.col)
  const endColumn = Math.max(topStart.col, bottomEnd.col)
  return {
    startRow,
    endRow,
    startColumn,
    endColumn,
    rowCount: endRow - startRow + 1,
    columnCount: endColumn - startColumn + 1,
  }
}

function shiftAutofillRange(range: SheetAutofillRange, rowOffset: number, columnOffset = 0): SheetAutofillRange {
  return {
    getTopStartCorner: () => {
      const corner = range.getTopStartCorner()
      return { row: corner.row + rowOffset, col: corner.col + columnOffset }
    },
    getBottomEndCorner: () => {
      const corner = range.getBottomEndCorner()
      return { row: corner.row + rowOffset, col: corner.col + columnOffset }
    },
  }
}

function getAutofillSourceOffset(
  targetOffset: number,
  targetLength: number,
  sourceLength: number,
  reverse: boolean,
) {
  if (sourceLength <= 0) {
    return 0
  }
  if (!reverse) {
    return targetOffset % sourceLength
  }

  const fillOffset = targetLength % sourceLength
  return (targetOffset + sourceLength - fillOffset) % sourceLength
}

function buildFormulaAutofillData(
  sourceRange: SheetAutofillRange,
  targetRange: SheetAutofillRange,
  direction: SheetAutofillDirection,
) {
  const sourceBounds = normalizeAutofillRange(sourceRange)
  const targetBounds = normalizeAutofillRange(targetRange)
  if (
    sourceBounds.rowCount <= 0
    || sourceBounds.columnCount <= 0
    || targetBounds.rowCount <= 0
    || targetBounds.columnCount <= 0
  ) {
    return null
  }

  const sourceHasFormula = Array.from({ length: sourceBounds.rowCount }).some((_, rowOffset) => (
    Array.from({ length: sourceBounds.columnCount }).some((__, columnOffset) => (
      isFormulaExpression(getRawCellValue(
        sourceBounds.startRow + rowOffset,
        sourceBounds.startColumn + columnOffset,
      ))
    ))
  ))
  if (!sourceHasFormula) {
    return null
  }

  return Array.from({ length: targetBounds.rowCount }, (_, targetRowOffset) => (
    Array.from({ length: targetBounds.columnCount }, (__, targetColumnOffset) => {
      const sourceRowOffset = getAutofillSourceOffset(
        targetRowOffset,
        targetBounds.rowCount,
        sourceBounds.rowCount,
        direction === 'up',
      )
      const sourceColumnOffset = getAutofillSourceOffset(
        targetColumnOffset,
        targetBounds.columnCount,
        sourceBounds.columnCount,
        direction === 'left',
      )
      const sourceRow = sourceBounds.startRow + sourceRowOffset
      const sourceColumn = sourceBounds.startColumn + sourceColumnOffset
      const targetRow = targetBounds.startRow + targetRowOffset
      const targetColumn = targetBounds.startColumn + targetColumnOffset
      const sourceValue = getRawCellValue(sourceRow, sourceColumn)
      if (!isFormulaExpression(sourceValue)) {
        return sourceValue
      }
      return shiftFormulaCellReferences(sourceValue, targetRow - sourceRow, targetColumn - sourceColumn)
    })
  ))
}

function setRenderedCellText(TD: HTMLTableCellElement, text: string) {
  const ellipsisElement = TD.querySelector('.htTextEllipsis') as HTMLElement | null
  if (ellipsisElement) {
    if (ellipsisElement.textContent !== text) {
      ellipsisElement.textContent = text
    }
    return
  }
  if (TD.textContent !== text) {
    TD.textContent = text
  }
}

function areRichTextStylesEqual(left: SheetRichTextStyle | null | undefined, right: SheetRichTextStyle | null | undefined) {
  return (left?.text_color ?? '') === (right?.text_color ?? '')
    && (left?.background_color ?? '') === (right?.background_color ?? '')
    && !!left?.bold === !!right?.bold
    && !!left?.italic === !!right?.italic
    && !!left?.underline === !!right?.underline
}

function mergeRichTextStyles(
  base: SheetRichTextStyle | null | undefined,
  patch: SheetRichTextStyle | null | undefined,
) {
  const next: SheetRichTextStyle = { ...(base ?? {}) }
  if (!patch) {
    return hasRichTextStyleValue(next) ? next : null
  }
  if (patch.text_color !== undefined) {
    if (patch.text_color) {
      next.text_color = patch.text_color
    } else {
      delete next.text_color
    }
  }
  if (patch.background_color !== undefined) {
    if (patch.background_color) {
      next.background_color = patch.background_color
    } else {
      delete next.background_color
    }
  }
  if (patch.bold !== undefined) {
    if (patch.bold) {
      next.bold = true
    } else {
      delete next.bold
    }
  }
  if (patch.italic !== undefined) {
    if (patch.italic) {
      next.italic = true
    } else {
      delete next.italic
    }
  }
  if (patch.underline !== undefined) {
    if (patch.underline) {
      next.underline = true
    } else {
      delete next.underline
    }
  }
  return hasRichTextStyleValue(next) ? next : null
}

function cloneRichTextStyle(style: SheetRichTextStyle | null | undefined) {
  return style && hasRichTextStyleValue(style) ? { ...style } : null
}

function buildRichTextStyleSlots(textLength: number, spans: SheetRichTextSpan[]) {
  const slots: Array<SheetRichTextStyle | null> = Array.from({ length: textLength }, () => null)
  normalizeRichTextSpans(spans, textLength).forEach((span) => {
    for (let index = span.start; index < span.end; index += 1) {
      slots[index] = mergeRichTextStyles(slots[index], span.style)
    }
  })
  return slots
}

function compressRichTextStyleSlots(slots: Array<SheetRichTextStyle | null>): SheetRichTextSpan[] {
  const spans: SheetRichTextSpan[] = []
  let start = 0
  while (start < slots.length) {
    const style = slots[start]
    let end = start + 1
    while (end < slots.length && areRichTextStylesEqual(style, slots[end])) {
      end += 1
    }
    if (style && hasRichTextStyleValue(style)) {
      spans.push({ start, end, style })
    }
    start = end
  }
  return spans
}

function buildRichTextSegments(text: string, richText: SheetRichText | null | undefined): SheetRichTextSegment[] {
  if (!text) {
    return []
  }
  const spans = normalizeRichTextSpans(richText?.spans, text.length)
  if (!spans.length) {
    return [{ text, style: null }]
  }
  const slots = buildRichTextStyleSlots(text.length, spans)
  const segments: SheetRichTextSegment[] = []
  let start = 0
  while (start < text.length) {
    const style = slots[start]
    let end = start + 1
    while (end < text.length && areRichTextStylesEqual(style, slots[end])) {
      end += 1
    }
    segments.push({ text: text.slice(start, end), style })
    start = end
  }
  return segments
}

function getRichTextSegmentStyle(style: SheetRichTextStyle | null | undefined) {
  if (!style) {
    return {}
  }
  const css: Record<string, string> = {}
  if (style.text_color) {
    css.color = style.text_color
  }
  if (style.background_color) {
    css.backgroundColor = style.background_color
  }
  if (style.bold) {
    css.fontWeight = '700'
  }
  if (style.italic) {
    css.fontStyle = 'italic'
  }
  if (style.underline) {
    css.textDecoration = 'underline'
    css.textUnderlineOffset = '2px'
  }
  return css
}

function applyRichTextSegmentDomStyle(element: HTMLElement, style: SheetRichTextStyle | null | undefined) {
  if (!style) {
    return
  }
  if (style.text_color) {
    element.style.color = style.text_color
  }
  if (style.background_color) {
    element.style.backgroundColor = style.background_color
  }
  if (style.bold) {
    element.style.fontWeight = '700'
  }
  if (style.italic) {
    element.style.fontStyle = 'italic'
  }
  if (style.underline) {
    element.style.textDecoration = 'underline'
    element.style.textUnderlineOffset = '2px'
  }
}

function renderRichTextCell(TD: HTMLTableCellElement, text: string, richText: SheetRichText) {
  TD.textContent = ''
  buildRichTextSegments(text, richText).forEach((segment) => {
    const span = document.createElement('span')
    span.className = 'sheet-rich-text-segment'
    span.textContent = segment.text
    applyRichTextSegmentDomStyle(span, segment.style)
    TD.appendChild(span)
  })
}

function getCellActionDisplayLabel(action: SheetCellAction, rawText: string) {
  return rawText.trim() || action.label?.trim() || SHEET_CELL_ACTION_LABELS[action.type]
}

function getCellActionButtonLabel(action: SheetCellAction, fallbackLabel: string) {
  return fallbackLabel
}

function getCellActionTitle(action: SheetCellAction) {
  if (action.type === SHEET_CELL_ACTION_EXCEL_IMPORT_RESET) {
    return '用 AI 识别新 Excel 的字段与格式，并按当前表格结构标准化导入'
  }
  if (action.type === SHEET_CELL_ACTION_REGISTRATION_ADD_STUDENT) {
    return '添加一条空白学员记录并打开详情编辑'
  }
  if (action.type === SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH) {
    return '按微信支付订单号补全订单日期、商户订单号、订单金额和已返款'
  }
  if (action.type === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH) {
    return '本地用户库优先，未命中时可用小鹅通回查'
  }
  if (action.type === SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE) {
    return '补齐订单信息和用户ID，本地未命中时用小鹅通实时回查，并把新学员同步到考勤表'
  }
  if (action.type === SHEET_CELL_ACTION_ATTENDANCE_EXPORT) {
    return '导出考勤表，导出文件会按报名表学号把手机号补到昵称后面'
  }
  if (action.type === SHEET_CELL_ACTION_SHEET_EXPORT) {
    return '导出当前工作表，所有具有查看权限的用户都可以使用'
  }
  if (action.type === SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT) {
    return '从名称管理器的“打卡根目录”开始识别共学、共修打卡数据页，并写回当前打卡配置'
  }
  if (action.type === SHEET_CELL_ACTION_ATTENDANCE_COURSE_UPDATE_DATA) {
    return '重新执行当前梵呗/念住/觉观/禅宗/修道班考勤表的 step2 和 step3，并更新返款相关数据'
  }
  return ''
}

function getActiveRegistrationRunForAction(actionType: SheetCellActionType) {
  const run = userMatchRunStatus.value
  if (!run || !isRegistrationMatchRunActive(run) || !isRegistrationAsyncAction(actionType)) {
    return null
  }
  return run
}

function getActiveClockinLinkDetectionRunForAction(actionType: SheetCellActionType) {
  const run = clockinLinkDetectionRunStatus.value
  if (!run || !isClockinLinkDetectionRunActive(run) || actionType !== SHEET_CELL_ACTION_CLOCKIN_LINK_DETECT) {
    return null
  }
  return run
}

function isCellActionBlockedByActiveRun(actionType: SheetCellActionType) {
  return !!getActiveRegistrationRunForAction(actionType) || !!getActiveClockinLinkDetectionRunForAction(actionType)
}

function getCellActionRunningLabel(action: SheetCellAction, label: string) {
  const run = getActiveRegistrationRunForAction(action.type)
  const clockinRun = getActiveClockinLinkDetectionRunForAction(action.type)
  if (sheetCellActionRunning.value === action.type) {
    return `${SHEET_CELL_ACTION_LABELS[action.type] || label}中`
  }
  if (clockinRun) {
    return `${SHEET_CELL_ACTION_LABELS[action.type] || label}中`
  }
  if (!run || run.action !== action.type) {
    return label
  }
  return `${SHEET_CELL_ACTION_LABELS[action.type] || label}中`
}

function renderCellActionButton(
  TD: HTMLTableCellElement,
  label: string,
  action: SheetCellAction,
  actionCell: { documentRow: number; column: number },
  rawText = '',
) {
  TD.textContent = ''
  const button = document.createElement('button')
  button.type = 'button'
  button.tabIndex = -1
  button.className = 'sheet-cell-action-button-inner'
  button.dataset.sheetActionType = action.type
  button.title = getCellActionTitle(action)
  const activeRun = getActiveRegistrationRunForAction(action.type)
  const activeClockinRun = getActiveClockinLinkDetectionRunForAction(action.type)
  const isRunningSelf = (!!activeRun && activeRun.action === action.type) || !!activeClockinRun || sheetCellActionRunning.value === action.type
  const isBlocked = isCellActionBlockedByActiveRun(action.type)
  const isPermissionDisabled = isSheetCellActionDisabledByPermission(action.type)
  if (isRunningSelf) {
    button.classList.add('is-running')
  } else if (isBlocked || isPermissionDisabled) {
    button.classList.add('is-disabled')
    button.disabled = true
  }
  button.textContent = getCellActionRunningLabel(action, getCellActionButtonLabel(action, label))
  const trigger = (event: Event) => {
    triggerSheetCellActionButtonFromEvent(event, action, actionCell)
  }
  button.addEventListener('pointerdown', (event) => {
    if (event.pointerType === 'mouse') {
      return
    }
    trigger(event)
  }, { capture: true })
  button.addEventListener('touchstart', trigger, { capture: true })
  button.addEventListener('mousedown', trigger, { capture: true })
  button.addEventListener('click', trigger, { capture: true })
  TD.appendChild(button)
}

function areDefaultSheetHeaders(headers: string[]) {
  return (
    headers.length === DEFAULT_SHEET_COLUMNS.length
    && headers.every((header, index) => header === DEFAULT_SHEET_COLUMNS[index])
  )
}

function hasMeaningfulSheetDocumentContent(document: SheetDocument) {
  const headers = normalizeHeaders(document.columns)
  const normalizedRows = trimTrailingBlankRows(document.rows.map((row) => normalizeRow(row, headers)))
  if (normalizedRows.length > 0 || !areDefaultSheetHeaders(headers)) {
    return true
  }

  return (
    normalizeHeaderGroups(document.header_groups, headers.length).length > 0
    || Object.keys(normalizeCellMetaMap(document.cell_meta, headers.length)).length > 0
    || Object.keys(normalizeEntityCellMap(document.entity_cells)).length > 0
    || Object.keys(normalizeColumnConfigs(document.column_configs, headers)).length > 0
  )
}

function buildCurrentPagePatchState(): SheetPagePatchState {
  return {
    paginationEnabled: paginationEnabled.value === true,
    page: currentPage.value,
    pageSize: pageSize.value,
    rowOffset: pageRowOffset.value,
    loadedRowCount: pageLoadedRowCount.value,
    rowIndexes: pageRowIndexes.value ? [...pageRowIndexes.value] : null,
    deletedRowIndexes: pendingDeletedPageRowIndexes.value.length
      ? [...pendingDeletedPageRowIndexes.value]
      : null,
  }
}

function cloneSheetDocumentSnapshot(document: SheetDocument): SheetDocument {
  return JSON.parse(JSON.stringify(document)) as SheetDocument
}

function buildLocalHistoryPageState(): SheetLocalHistoryPageState {
  return {
    ...buildCurrentPagePatchState(),
    pageCount: pageCount.value,
    totalRowCount: totalRowCount.value,
    unfilteredTotalRowCount: unfilteredTotalRowCount.value,
  }
}

function buildLocalHistorySnapshot(): SheetLocalHistorySnapshot {
  return {
    title: sheetTitle.value.trim() || '未命名表格',
    document: cloneSheetDocumentSnapshot(buildCurrentDocument()),
    pageState: buildLocalHistoryPageState(),
  }
}

function resetLocalUndoHistory() {
  localHistory.reset()
}

function createLocalUndoEntry() {
  if (suppressPersistence || suppressLocalHistory || !sheetContentReady.value || !canPersistSheet.value) return null
  return localHistory.capture()
}

function pushLocalUndoEntry(entry: ReturnType<typeof createLocalUndoEntry>, skipCurrentCompare = false) {
  if (entry && !suppressLocalHistory) localHistory.push(entry, skipCurrentCompare)
}

function pushLocalUndoSnapshot() {
  pushLocalUndoEntry(createLocalUndoEntry(), true)
}

function restoreLocalHistorySnapshot(snapshot: SheetLocalHistorySnapshot) {
  suppressLocalHistory = true
  suppressPersistence = true
  try {
    sheetTitle.value = snapshot.title || '未命名表格'
    currentPage.value = normalizePositivePageNumber(snapshot.pageState.page, 1)
    pageSize.value = normalizePositivePageNumber(snapshot.pageState.pageSize, pageSize.value)
    pageCount.value = normalizePositivePageNumber(snapshot.pageState.pageCount, 1)
    totalRowCount.value = normalizeNonNegativeInt(snapshot.pageState.totalRowCount)
    unfilteredTotalRowCount.value = Math.max(
      totalRowCount.value,
      normalizeNonNegativeInt(snapshot.pageState.unfilteredTotalRowCount),
    )
    pageRowOffset.value = normalizeNonNegativeInt(snapshot.pageState.rowOffset)
    pageLoadedRowCount.value = normalizeNonNegativeInt(snapshot.pageState.loadedRowCount)
    pageRowIndexes.value = normalizePaginationRowIndexes(snapshot.pageState.rowIndexes)
    pendingDeletedPageRowIndexes.value = normalizePaginationDeletedRowIndexes(snapshot.pageState.deletedRowIndexes) ?? []

    beginSheetCoreRenderPhase()
    const snapshotDocument = cloneSheetDocumentSnapshot(snapshot.document)
    loadSheetDocument(normalizeSheetDocument(
      snapshotDocument,
      {},
      getDefaultSheetHeightMode(),
    ), snapshotDocument)
    markSheetContentReadyForHotMount()
    scheduleSheetRenderEnhancement()
    void prepareSheetHotViewportBeforeMount('local-history-restore')
    invalidateColumnFilterGlobalOptionsCache()
  } finally {
    suppressPersistence = false
    suppressLocalHistory = false
  }

  scheduleRemoteSave(0)
  void refreshComputedRowHeights()
}

function undoSheetChange() {
  return canPersistSheet.value && localHistory.undo()
}

function redoSheetChange() {
  return canPersistSheet.value && localHistory.redo()
}

function isDraftDocumentRowCountCompatibleWithPage(document: SheetDocument, pageState: SheetPagePatchState | null) {
  if (!pageState?.paginationEnabled) return true
  const headers = normalizeHeaders(document.columns)
  const rowCount = trimTrailingBlankRows(document.rows.map(row => normalizeRow(row, headers))).length
  return rowCount <= pageState.loadedRowCount || pageState.page >= pageCount.value
}

function readDraftPayload(): SheetDraftPayload | null {
  const keys = draftKeys.value
  if (!keys) return null
  if (!canPersistSheet.value) {
    clearDraftStorage()
    return null
  }
  return withSheetDraftStorage<SheetDraftPayload | null>(null, storage => readSheetDraft(
    storage, keys, buildCurrentPagePatchState(),
    (document, rowOffset) => normalizeSheetDocument(document, { rowOffset }, getDefaultSheetHeightMode()),
  ))
}

function persistDraftDocument(document: SheetDocument) {
  const keys = draftKeys.value
  if (!keys) return
  if (!canPersistSheet.value) {
    clearDraftStorage()
    return
  }
  withSheetDraftStorage(undefined, storage => writeSheetDraft(storage, keys, {
    version: 1,
    updatedAt: Date.now(),
    sheetVersion: sheetVersion.value || null,
    title: sheetTitle.value.trim() || '未命名表格',
    document,
    pageState: buildCurrentPagePatchState(),
  }))
}

function clearDraftStorage() {
  const keys = draftKeys.value
  if (keys) withSheetDraftStorage(undefined, storage => storage.removeItem(keys.scoped))
}

function clearEditingColumnState() {
  editingColumnIndex.value = null
  editingColumnTitle.value = ''
  editingHeaderInputEl = null
}

function getHotInstance() {
  return hotTableRef.value
}

function getUndoRedoPlugin() {
  return getHotInstance()?.getPlugin('undoRedo') as {
    isUndoAvailable?: () => boolean
    isRedoAvailable?: () => boolean
    undo?: () => void
    redo?: () => void
    clear?: () => void
  } | null
}

function getContextMenuPlugin() {
  return getHotInstance()?.getPlugin('contextMenu') as SheetContextMenuPlugin | null
}

function getCopyPastePlugin() {
  return getHotInstance()?.getPlugin('copyPaste') as SheetCopyPastePlugin | null
}

function shouldShowMobileTextClipboardContextMenuGroup() {
  return isMobileOrTabletDevice() && hasSheetCellSelection()
}

function canPasteTextFromMobileMenu() {
  return shouldShowMobileTextClipboardContextMenuGroup() && (canEditData.value || canEditPartialData.value)
}

function copySelectedTextFromMobileMenu() {
  const hot = getHotInstance()
  const plugin = getCopyPastePlugin()
  if (!hot || !plugin?.copy || !hasSheetCellSelection()) {
    return
  }

  hot.listen()
  getContextMenuPlugin()?.close?.()
  plugin.copy('cells-only')
  ElMessage.success('已复制文本')
}

async function readTextForMobilePaste() {
  if (navigator.clipboard?.readText) {
    try {
      return await navigator.clipboard.readText()
    } catch (error) {
      console.warn('Failed to read clipboard for sheet mobile paste:', error)
    }
  }

  try {
    const result = await ElMessageBox.prompt('把要粘贴的文本放到这里', '粘贴文本', {
      confirmButtonText: '粘贴',
      cancelButtonText: '取消',
      inputType: 'textarea',
      inputPlaceholder: '支持多行和制表符分隔内容',
    })
    return result.value
  } catch {
    return null
  }
}

async function pasteTextFromMobileMenu() {
  const hot = getHotInstance()
  const plugin = getCopyPastePlugin()
  if (!hot || !plugin?.paste || !hasSheetCellSelection()) {
    return
  }
  if (!canPasteTextFromMobileMenu()) {
    warnReadOnlyAction()
    return
  }

  getContextMenuPlugin()?.close?.()
  const text = await readTextForMobilePaste()
  if (text == null) {
    return
  }
  hot.listen()
  plugin.paste(text, text)
}

function handleColumnSortParentMenuMouseUp(event: MouseEvent) {
  if (event.button !== 0) {
    return
  }

  event.preventDefault()
  event.stopPropagation()
  event.stopImmediatePropagation()
  getContextMenuPlugin()?.close?.()
  void handleSelectedColumnSort('asc')
}

function handleOpenCellLinkParentMenuMouseUp(event: MouseEvent) {
  if (event.button !== 0) {
    return
  }

  event.preventDefault()
  event.stopPropagation()
  event.stopImmediatePropagation()
  getContextMenuPlugin()?.close?.()
  openSelectedCellLinkDefault()
}

function bindContextMenuParentAction(
  menuHot: Handsontable,
  itemKey: string,
  title: string,
  onMouseUp: (event: MouseEvent) => void,
) {
  for (let rowIndex = 0; rowIndex < menuHot.countRows(); rowIndex += 1) {
    const item = menuHot.getSourceDataAtRow(rowIndex) as SheetContextMenuItem | null
    if (item?.key !== itemKey) {
      continue
    }
    const cell = menuHot.getCell(rowIndex, 0)
    if (cell) {
      cell.title = title
      cell.addEventListener('mouseup', onMouseUp, { capture: true })
    }
    break
  }
}

function handleAfterContextMenuShow(plugin: SheetContextMenuPlugin) {
  const menuHot = plugin.menu?.hotMenu
  if (!menuHot) {
    return
  }

  bindContextMenuParentAction(
    menuHot,
    'column_sort',
    '默认按当前列升序排序；悬浮可选择降序',
    handleColumnSortParentMenuMouseUp,
  )
  bindContextMenuParentAction(
    menuHot,
    'open_cell_link',
    '有链接时直接打开；无链接时进入设置',
    handleOpenCellLinkParentMenuMouseUp,
  )
}

function shouldEnableTouchContextMenuFallback() {
  if (typeof window === 'undefined' || typeof navigator === 'undefined') {
    return false
  }

  const maxTouchPoints = Number(navigator.maxTouchPoints || 0)
  const coarsePointer = window.matchMedia?.('(pointer: coarse)').matches ?? false
  const userAgent = navigator.userAgent || ''
  const isSafari = /Safari/i.test(userAgent)
    && !/(Chrome|Chromium|CriOS|FxiOS|Edg|OPR|Android)/i.test(userAgent)
  const isAppleTouchDevice = /iPad|iPhone|iPod/.test(userAgent)
    || (navigator.platform === 'MacIntel' && maxTouchPoints > 1)
  return coarsePointer || isAppleTouchDevice || isSafari
}

function isMobileOrTabletDevice() {
  if (typeof window === 'undefined' || typeof navigator === 'undefined') {
    return false
  }

  const maxTouchPoints = Number(navigator.maxTouchPoints || 0)
  const coarsePointer = window.matchMedia?.('(pointer: coarse)').matches ?? false
  const userAgent = navigator.userAgent || ''
  const platform = navigator.platform || ''
  const mobileOrTabletUserAgent = /Android|iPad|iPhone|iPod|Mobile|Tablet/i.test(userAgent)
  const appleTabletDesktopUserAgent = platform === 'MacIntel' && maxTouchPoints > 1
  return coarsePointer || mobileOrTabletUserAgent || appleTabletDesktopUserAgent
}

function shouldDefaultToStudentLookupView() {
  return sheetViewSettings.value.mobile_default_view === 'lookup' && isMobileOrTabletDevice()
}

function refreshContextMenuFallbackSelectionState() {
  hasContextMenuFallbackSelection.value = !!getHotInstance()?.getSelectedLast()
}

function openTouchContextMenuFallback(event: MouseEvent | TouchEvent) {
  event.preventDefault()
  event.stopPropagation()
  const rect = contextMenuFallbackButtonRef.value?.getBoundingClientRect()
  const left = rect ? rect.left : window.innerWidth - 64
  const top = rect ? rect.top : window.innerHeight - 96
  openSelectedSheetContextMenu({
    left: Math.max(12, Math.min(left, window.innerWidth - 12)),
    top: Math.max(12, Math.min(top, window.innerHeight - 12)),
  })
}

function syncContextMenuSelectionFromEvent(event: MouseEvent) {
  const target = event.target
  if (!(target instanceof HTMLElement)) {
    return
  }

  const cell = target.closest('td, th') as HTMLElement | null
  if (!cell || !sheetFrameRef.value?.contains(cell)) {
    return
  }

  // The capture handler stops Handsontable's native contextmenu handler.
  // Select the clicked data cell here so menu actions do not use a stale cell.
  if (cell.tagName === 'TD') {
    const hot = getHotInstance()
    const coords = hot?.getCoords(cell as HTMLTableCellElement)
    if (coords && coords.row >= 0 && coords.col >= 0) {
      if (!shouldPreserveSelectionForContextPointer(event, coords.row, coords.col)) {
        hot?.selectCell(coords.row, coords.col, coords.row, coords.col, true, false)
      }
      return
    }
  }

  const rowMarkerValue = cell.dataset.sheetRowMarker
  if (rowMarkerValue != null) {
    const row = normalizeNonNegativeInt(rowMarkerValue, -1)
    if (row >= 0) {
      if (shouldPreserveSelectionForContextPointer(event, row, 0)) {
        return
      }
      selectRowFromMarker(row, event.shiftKey)
    }
    return
  }

  const headerLevel = normalizeNonNegativeInt(cell.dataset.sheetHeaderLevel, -1)
  const headerColumn = normalizeNonNegativeInt(cell.dataset.sheetHeaderColumn, -1)
  if (headerLevel < 0 || headerColumn < 0 || headerColumn >= columnHeaders.value.length) {
    return
  }

  const anchor = getMergeAnchorForGridCell(headerLevel, headerColumn)
  if (shouldPreserveSelectionForContextPointer(event, anchor.row, toHotColumnIndex(anchor.column))) {
    return
  }
  const anchoredHeaderLevel = getSheetHeaderGridLevel(anchor.row)
  selectedSheetHeaderCell.value = { column: anchor.column, headerLevel: anchoredHeaderLevel }
  clearColumnMarkerSelection()
  setFormulaBarGridCell(anchor.row, anchor.column)
  const hot = getHotInstance()
  if (hot) {
    hot.selectCell(anchor.row, toHotColumnIndex(anchor.column), anchor.row, toHotColumnIndex(anchor.column), true, false)
    hot.listen()
  }
  if (shouldRealignOverlayForSelection(anchor.row, anchor.column)) {
    scheduleSheetOverlayAlignment()
  }
}

function openSheetContextMenuAt(event: MouseEvent) {
  event.preventDefault()
  event.stopPropagation()
  event.stopImmediatePropagation()
  syncContextMenuSelectionFromEvent(event)
  showRichTextInlineToolbarFromContextMenu(event)
  openSelectedSheetContextMenu({ left: event.clientX, top: event.clientY })
}

// Right click, touch hold and the menu button share one selected-range action.
function openSelectedSheetContextMenu(position: { left: number; top: number }) {
  const hot = getHotInstance()
  const plugin = getContextMenuPlugin()
  if (!hot || !plugin?.open || !hasSelection()) {
    refreshContextMenuFallbackSelectionState()
    return
  }

  hot.listen()
  plugin.open(position, {
    above: 8,
    below: 8,
    left: 8,
    right: 8,
  })
}

async function refreshComputedRowHeights(options: { force?: boolean } = {}) {
  const hot = getHotInstance()
  if (!hot) {
    return
  }
  if (!options.force && !hasLoadedCurrentHotInitialGridRows(hot)) {
    return
  }
  if (!options.force && !shouldUseEnhancedSheetRenderSettings.value) {
    return
  }

  const trace = startSheetPerfTrace('sheet.rowHeights', {
    detail: {
      forced: !!options.force,
      rows: rows.value.length,
      columns: columnHeaders.value.length,
    },
  })
  try {
    hot.updateSettings({
      cells: sheetHotRenderCellMetaResolver.value,
      rowHeights: sheetHotRenderRowHeightResolver.value,
    })
    trace?.mark('update-settings')
    await nextTick()
    trace?.mark('next-tick')
    if (renderHotWithReason(hot, 'row-heights-refresh')) {
      trace?.mark('render')
      void updateSheetViewportHeight()
    }
    trace?.finish({
      detail: {
        forced: !!options.force,
        rows: rows.value.length,
        columns: columnHeaders.value.length,
      },
    })
  } catch (error) {
    trace?.finish({
      detail: {
        forced: !!options.force,
        error: error instanceof Error ? error.message : String(error),
      },
    })
    throw error
  }
}

function hasSelection() {
  return !!getHotInstance()?.getSelectedLast()
}

function isSelectedByColumnHeader() {
  return !!getHotInstance()?.selection?.isSelectedByColumnHeader?.()
}

function isSelectedByRowHeader() {
  return !!getHotInstance()?.selection?.isSelectedByRowHeader?.()
}

function isSelectedByCorner() {
  return !!getHotInstance()?.selection?.isSelectedByCorner?.()
}

function isSelectedByRowMarkerSelection() {
  if (rowMarkerColumnCount.value <= 0) {
    return false
  }
  const selection = getHotInstance()?.getSelectedLast()
  if (!selection) {
    return false
  }
  const startRow = Math.min(selection[0], selection[2])
  const endRow = Math.max(selection[0], selection[2])
  const startColumn = Math.min(selection[1], selection[3])
  const endColumn = Math.max(selection[1], selection[3])
  return (
    endRow >= sheetHeaderRowCount.value
    && startRow >= 0
    && startColumn <= 0
    && endColumn >= getHotColumnCount() - 1
  )
}

function isSingleRowMarkerCellSelection(selection = getHotInstance()?.getSelectedLast()) {
  if (rowMarkerColumnCount.value <= 0 || !selection) {
    return false
  }
  return (
    selection[0] === selection[2]
    && selection[1] === 0
    && selection[3] === 0
    && selection[0] >= 0
  )
}

function selectFirstSheetCellInGridRow(gridRow: number) {
  const hot = getHotInstance()
  if (!hot || gridRow < 0 || columnHeaders.value.length <= 0) {
    return false
  }

  hot.selectCell(gridRow, toHotColumnIndex(0), gridRow, toHotColumnIndex(0), true, false)
  hot.listen()
  return true
}

function redirectSingleRowMarkerSelection(selection = getHotInstance()?.getSelectedLast()) {
  if (!isSingleRowMarkerCellSelection(selection)) {
    return false
  }
  return selectFirstSheetCellInGridRow(selection![0])
}

function shouldBlockRowMarkerKeyboardNavigation(event: KeyboardEvent) {
  if (
    rowMarkerColumnCount.value <= 0
    || event.ctrlKey
    || event.metaKey
    || event.altKey
    || event.isComposing
  ) {
    return false
  }

  const selection = getHotInstance()?.getSelectedLast()
  if (!selection) {
    return false
  }
  const startColumn = Math.min(selection[1], selection[3])
  if (event.key === 'ArrowLeft') {
    return startColumn <= rowMarkerColumnCount.value
  }
  if (event.key === 'Home') {
    return startColumn <= rowMarkerColumnCount.value
  }
  if (event.key === 'Tab' && event.shiftKey) {
    return startColumn <= rowMarkerColumnCount.value
  }
  return false
}

function isHotGridCellInsideSelection(gridRow: number, hotColumn: number) {
  const hot = getHotInstance()
  const selections = hot?.getSelected?.() as number[][] | undefined
  if (!selections?.length) {
    return false
  }

  return selections.some((selection) => {
    if (!Array.isArray(selection) || selection.length < 4) {
      return false
    }
    const startRow = Math.min(selection[0], selection[2])
    const endRow = Math.max(selection[0], selection[2])
    const startColumn = Math.min(selection[1], selection[3])
    const endColumn = Math.max(selection[1], selection[3])
    return (
      gridRow >= startRow
      && gridRow <= endRow
      && hotColumn >= startColumn
      && hotColumn <= endColumn
    )
  })
}

function shouldPreserveSelectionForContextPointer(event: MouseEvent, gridRow: number, hotColumn: number) {
  return (
    (event.button === 2 || event.type === 'contextmenu')
    && !event.shiftKey
    && gridRow >= 0
    && hotColumn >= 0
    && isHotGridCellInsideSelection(gridRow, hotColumn)
  )
}

function clearScheduledRowMarkerSelection() {
  if (rowMarkerSelectionTimer != null && typeof window !== 'undefined') {
    window.clearTimeout(rowMarkerSelectionTimer)
  }
  rowMarkerSelectionTimer = null
}

function clearRowMarkerSelectionAnchor() {
  rowMarkerSelectionAnchor = null
}

function getRowMarkerSelectionAnchor(gridRow: number, extendSelection: boolean) {
  if (!extendSelection) {
    return gridRow
  }

  const currentRowBounds = getSelectionRowBounds()
  const anchorDataRow = rowMarkerSelectionAnchor == null ? -1 : getDataRowIndex(rowMarkerSelectionAnchor)
  if (
    rowMarkerSelectionAnchor != null
    && isSelectedByRowMarkerSelection()
    && currentRowBounds
    && anchorDataRow >= currentRowBounds.start
    && anchorDataRow <= currentRowBounds.end
  ) {
    return rowMarkerSelectionAnchor
  }

  const selection = normalizeHotSelectionRange(getHotInstance()?.getSelectedLast())
  if (!selection) {
    return gridRow
  }

  if (selection[0] >= sheetHeaderRowCount.value) {
    return selection[0]
  }
  if (selection[2] >= sheetHeaderRowCount.value) {
    return selection[2]
  }
  return gridRow
}

function selectRowFromMarker(gridRow: number, extendSelection = false) {
  const hot = getHotInstance()
  if (!hot || gridRow < 0) {
    return false
  }

  clearScheduledRowMarkerSelection()
  const anchorRow = getRowMarkerSelectionAnchor(gridRow, extendSelection)
  const startRow = Math.min(anchorRow, gridRow)
  const endRow = Math.max(anchorRow, gridRow)
  const run = () => {
    rowMarkerSelectionTimer = null
    const latestHot = getHotInstance()
    if (!latestHot) {
      return
    }

    rowMarkerSelectionAnchor = anchorRow
    latestHot.selectCell(startRow, 0, endRow, Math.max(0, getHotColumnCount() - 1), true, false)
    latestHot.listen()
    refreshContextMenuFallbackSelectionState()
  }

  if (typeof window === 'undefined') {
    run()
  } else {
    run()
    rowMarkerSelectionTimer = window.setTimeout(run, 0)
  }
  return true
}

function shouldShowRowActions() {
  return hasSelection() && (isSelectedByRowHeader() || isSelectedByCorner() || isSelectedByRowMarkerSelection())
}

function shouldShowColumnActions() {
  return hasSelection() && (isSelectedByColumnHeader() || isSelectedByCorner())
}

function isWholeRowSelection() {
  return isSelectedByRowHeader() || isSelectedByRowMarkerSelection()
}

function getMainScrollContainer() {
  return sheetFrameRef.value?.closest('.page-shell-main') as HTMLElement | null
}

function getTextMeasureContext() {
  if (textMeasureContext) {
    return textMeasureContext
  }

  if (typeof document === 'undefined') {
    return null
  }

  const canvas = document.createElement('canvas')
  textMeasureContext = canvas.getContext('2d')
  if (textMeasureContext) {
    textMeasureContext.font = TABLE_FONT
  }
  return textMeasureContext
}

function measureTextWidth(text: string, font = TABLE_FONT) {
  if (!text) {
    return 0
  }

  const cacheKey = `${font}::${text}`
  const cached = textMeasureCache.get(cacheKey)
  if (cached != null) {
    return cached
  }

  const context = getTextMeasureContext()
  if (context) {
    context.font = font
  }
  const width = context ? context.measureText(text).width : text.length * 14
  textMeasureCache.set(cacheKey, width)
  return width
}

function getAdaptiveColumnWidth(header: string) {
  const width = Math.ceil(measureTextWidth(header.trim() || '列', TABLE_HEADER_FONT)) + HEADER_WIDTH_PADDING
  return Math.min(Math.max(width, MIN_COLUMN_WIDTH), MAX_COLUMN_WIDTH)
}

function normalizeColumnWidthValue(value: unknown) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric) || numeric <= 0) {
    return MIN_COLUMN_WIDTH
  }
  return Math.min(Math.max(Math.round(numeric), MIN_COLUMN_WIDTH), MAX_COLUMN_WIDTH)
}

function getColumnFontSizeFromConfig(config: SheetColumnConfig | undefined) {
  return normalizeColumnFontSize(config?.font_size)
}

function getColumnFontFamilyFromConfig(config: SheetColumnConfig | undefined) {
  return normalizeColumnFontFamily(config?.font_family)
}

function getContentFontFamilyCss(fontFamily: ColumnFontFamily) {
  return fontFamily === 'monospace' ? MONOSPACE_FONT_FAMILY : TABLE_FONT_FAMILY
}

function getColumnFontFamilyStyle(config: SheetColumnConfig | undefined) {
  const fontFamily = getColumnFontFamilyFromConfig(config)
  return fontFamily === 'default' ? '' : getContentFontFamilyCss(fontFamily)
}

function getCellFontFamilyStyle(fontFamily: CellFontFamily) {
  return getContentFontFamilyCss(fontFamily)
}

function getColumnCellFontFromSize(fontSize: number, fontFamily: ColumnFontFamily = 'default') {
  if (fontSize === DEFAULT_COLUMN_FONT_SIZE && fontFamily === 'default') {
    return TABLE_FONT
  }
  const resolvedFontSize = fontSize === DEFAULT_COLUMN_FONT_SIZE ? 14 : fontSize
  return `400 ${resolvedFontSize}px ${getContentFontFamilyCss(fontFamily)}`
}

function getColumnLineHeightFromFontSize(fontSize: number) {
  if (fontSize === DEFAULT_COLUMN_FONT_SIZE) {
    return TABLE_LINE_HEIGHT
  }
  return Math.max(TABLE_LINE_HEIGHT, Math.ceil(fontSize * 1.45))
}

function getAutoColumnWidth(
  columnIndex: number,
  headers = columnHeaders.value,
  sourceRows = rows.value,
  sourceConfigs: Record<string, SheetColumnConfig> = columnConfigs.value,
  sourceFormulaDisplayState?: FormulaDisplayState | null,
) {
  const header = headers[columnIndex] ?? createFallbackHeader(columnIndex)
  const columnConfig = sourceConfigs[header]
  const cellFont = getColumnCellFontFromSize(
    getColumnFontSizeFromConfig(columnConfig),
    getColumnFontFamilyFromConfig(columnConfig),
  )
  let width = getAdaptiveColumnWidth(header)
  const sampleLimit = Math.min(sourceRows.length, 40)
  let formulaDisplayForWidths = sourceFormulaDisplayState

  for (let rowIndex = 0; rowIndex < sampleLimit; rowIndex += 1) {
    const rawCellText = normalizeCellValue(sourceRows[rowIndex]?.[columnIndex] ?? '')
    if (isFormulaExpression(rawCellText) && formulaDisplayForWidths === undefined) {
      formulaDisplayForWidths = buildFormulaDisplayStateForRows(headers, sourceRows, sourceConfigs)
    }
    const cellText = getCellDisplayText(
      rowIndex,
      columnIndex,
      rawCellText,
      formulaDisplayForWidths ?? null,
      headers,
      sourceConfigs,
    ).trim()
    if (!cellText) {
      continue
    }
    width = Math.max(
      width,
      Math.min(
        Math.ceil(measureTextWidth(cellText, cellFont)) + HEADER_WIDTH_PADDING,
        MAX_COLUMN_WIDTH,
      ),
    )
  }

  return Math.min(Math.max(width, MIN_COLUMN_WIDTH), MAX_COLUMN_WIDTH)
}

function getEditingColumnInputWidth(title: string) {
  const width = Math.ceil(measureTextWidth(title || ' ', TABLE_HEADER_FONT)) + INLINE_HEADER_INPUT_PADDING
  return `${Math.min(Math.max(width, 32), MAX_COLUMN_WIDTH)}px`
}

function getEffectiveColumnWidth(columnIndex: number) {
  const hot = getHotInstance()
  const liveWidth = hot?.getColWidth(columnIndex)
  if (typeof liveWidth === 'number' && Number.isFinite(liveWidth) && liveWidth > 0) {
    return liveWidth
  }

  return columnWidths.value[columnIndex] ?? MIN_COLUMN_WIDTH
}

type ColumnWidthUpdateOptions = {
  refreshRowHeights?: boolean
  commitFixedWidth?: boolean
  commitAdaptiveWidth?: boolean
  save?: boolean
}

function setColumnWidthMode(columnIndex: number, widthMode: ColumnWidthMode) {
  if (!canEditConfig.value) {
    return false
  }

  const header = columnHeaders.value[columnIndex]
  if (!header) {
    return false
  }

  const currentNormalizedConfigs = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
  const currentConfig = normalizeColumnConfig(currentNormalizedConfigs[header])
  if (currentConfig.width_mode === widthMode) {
    return false
  }

  const nextNormalizedConfigs = { ...currentNormalizedConfigs }
  const nextConfig = {
    ...currentConfig,
    width_mode: widthMode,
  }
  const storedConfig = createStoredColumnConfig(
    nextConfig,
    pickPreservedColumnConfig(currentNormalizedConfigs[header]),
  )
  if (storedConfig) {
    nextNormalizedConfigs[header] = storedConfig
  } else {
    delete nextNormalizedConfigs[header]
  }
  columnConfigs.value = nextNormalizedConfigs
  return true
}

function setColumnWidth(columnIndex: number, width: number, options: ColumnWidthUpdateOptions = {}) {
  if (columnIndex < 0 || columnIndex >= columnHeaders.value.length) {
    return
  }

  const nextWidth = normalizeColumnWidthValue(width)
  const previousWidth = columnWidths.value[columnIndex] ?? null
  const previousConfig = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)[columnHeaders.value[columnIndex]] ?? {}
  const currentWidth = normalizeColumnWidthValue(columnWidths.value[columnIndex] ?? getEffectiveColumnWidth(columnIndex))
  let changed = false
  const undoEntry = options.save ? createLocalUndoEntry() : null

  if (nextWidth !== currentWidth) {
    const nextWidths = [...columnWidths.value]
    nextWidths[columnIndex] = nextWidth
    columnWidths.value = nextWidths

    const hot = getHotInstance()
    if (hot) {
      hot.updateSettings({
        colWidths: [...nextWidths],
      })
      renderHotWithReason(hot, 'column-width-update')
    }
    changed = true
  }

  if (options.commitAdaptiveWidth) {
    changed = setColumnWidthMode(columnIndex, 'adaptive') || changed
  } else if (options.commitFixedWidth) {
    changed = setColumnWidthMode(columnIndex, 'fixed') || changed
  }

  if (!changed) {
    return
  }

  if (options.refreshRowHeights) {
    void refreshComputedRowHeights()
  }
  if (options.save) {
    pushLocalUndoEntry(undoEntry)
    const header = columnHeaders.value[columnIndex]
    const operations: NoteSheetPatchOperation[] = [{
      op: 'set-column-width',
      column_index: columnIndex,
      column_id: columnEntityIds.value[columnIndex],
      expected_width: previousWidth,
      width: nextWidth,
    }]
    if (header) {
      operations.push({
        op: 'set-column-config',
        column_index: columnIndex,
        column_id: columnEntityIds.value[columnIndex],
        expected_config: previousConfig,
        config: normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)[header] ?? {},
      })
    }
    suppressNextRemoteSaveWatcher = true
    queueImmediateColumnConfigPatchSave(operations)
  }
}

function columnHasFormulaValue(columnIndex: number, sourceRows = rows.value) {
  return sourceRows.some((row) => isFormulaExpression(normalizeCellValue(row?.[columnIndex] ?? '')))
}

function refreshAdaptiveFormulaColumnWidths() {
  if (!formulaEngineClass.value || !columnHeaders.value.length) {
    return
  }

  const headers = normalizeHeaders(columnHeaders.value)
  const normalizedRows = rows.value.map((row) => normalizeRow(row, headers))
  const normalizedConfigs = normalizeColumnConfigs(columnConfigs.value, headers)
  const formulaDisplayForWidths = buildFormulaDisplayStateForRows(headers, normalizedRows, normalizedConfigs)
  const nextWidths = [...columnWidths.value]
  let changed = false

  headers.forEach((header, columnIndex) => {
    const columnConfig = normalizeColumnConfig(columnConfigs.value[header])
    if (columnConfig.width_mode !== 'adaptive' || !columnHasFormulaValue(columnIndex, normalizedRows)) {
      return
    }

    const nextWidth = getAutoColumnWidth(
      columnIndex,
      headers,
      normalizedRows,
      normalizedConfigs,
      formulaDisplayForWidths,
    )
    if (normalizeColumnWidthValue(nextWidths[columnIndex] ?? MIN_COLUMN_WIDTH) !== nextWidth) {
      nextWidths[columnIndex] = nextWidth
      changed = true
    }
  })

  if (!changed) {
    return
  }

  columnWidths.value = nextWidths
  refreshGridStructure()
  void refreshComputedRowHeights()
}

function getWrappedLineCount(text: string, availableWidth: number, font = TABLE_FONT) {
  if (!text) {
    return 1
  }

  if (!Number.isFinite(availableWidth) || availableWidth <= 0) {
    return 1
  }

  return text
    .split(/\r?\n/)
    .reduce((sum, segment) => {
      if (!segment) {
        return sum + 1
      }

      const normalizedSegment = segment.trim()
      if (!normalizedSegment) {
        return sum + 1
      }

      const containsCjk = /[\u3400-\u9FFF\uF900-\uFAFF]/.test(normalizedSegment)
      const containsWrapSeparator = /\s/.test(normalizedSegment)
      if (!containsCjk && !containsWrapSeparator) {
        return sum + 1
      }

      return sum + Math.max(1, Math.ceil(measureTextWidth(segment, font) / availableWidth))
    }, 0)
}

function resolveRowHeight(rowIndex: number) {
  const perfStart = getSheetPerfRenderCallbackStart()
  try {
    if (isSheetHeaderGridRow(rowIndex)) {
      if (rowIndex < normalizedHeaderGroups.value.length) {
        return 32
      }
      if (rowIndex === columnHeaderLevel.value) {
        return 36
      }
      return 92
    }

    const dataRowIndex = getDataRowIndex(rowIndex)
    const layoutState = rowHeightLayoutState.value
    if (!layoutState.hasWrappedColumns) {
      return layoutState.singleLineHeight
    }

    const row = rows.value[dataRowIndex] ?? []
    let maxContentHeight = layoutState.singleLineHeight - TABLE_CELL_VERTICAL_PADDING * 2 - TABLE_CELL_BORDER_WIDTH

    for (const columnLayout of layoutState.wrappedColumns) {
      const cellText = getCellTextForLayout(dataRowIndex, columnLayout.index, row[columnLayout.index] ?? '')
      if (!cellText) {
        maxContentHeight = Math.max(maxContentHeight, columnLayout.lineHeight)
        continue
      }

      const availableWidth = Math.max(
        getEffectiveColumnWidth(columnLayout.index) - TABLE_CELL_HORIZONTAL_PADDING * 2,
        12,
      )
      const cellFont = getColumnCellFontFromSize(columnLayout.fontSize, columnLayout.fontFamily)
      maxContentHeight = Math.max(
        maxContentHeight,
        getWrappedLineCount(cellText, availableWidth, cellFont) * columnLayout.lineHeight,
      )
    }

    return maxContentHeight + TABLE_CELL_VERTICAL_PADDING * 2 + TABLE_CELL_BORDER_WIDTH
  } finally {
    recordSheetPerfRenderCallback('rowHeight', perfStart)
  }
}

function resolveCoreRowHeight(rowIndex: number) {
  const perfStart = getSheetPerfRenderCallbackStart()
  try {
    if (isSheetHeaderGridRow(rowIndex)) {
      if (rowIndex < normalizedHeaderGroups.value.length) {
        return 32
      }
      if (rowIndex === columnHeaderLevel.value) {
        return 36
      }
      return 40
    }
    return rowHeightLayoutState.value.singleLineHeight
  } finally {
    recordSheetPerfRenderCallback('rowHeight', perfStart)
  }
}

function updateSheetViewportHeight(reason = 'unknown') {
  pendingSheetViewportHeightUpdateReasons.add(reason)
  if (pendingSheetViewportHeightUpdate) {
    return pendingSheetViewportHeightUpdate
  }
  pendingSheetViewportHeightUpdate = updateSheetViewportHeightNow(() => (
    Array.from(pendingSheetViewportHeightUpdateReasons).join('+') || 'unknown'
  )).finally(() => {
    pendingSheetViewportHeightUpdate = null
    pendingSheetViewportHeightUpdateReasons = new Set<string>()
  })
  return pendingSheetViewportHeightUpdate
}

async function updateSheetViewportHeightNow(getReason: () => string) {
  if (isSheetDocumentHidden()) {
    return false
  }
  const perfStart = sheetPerfLoggingEnabled.value ? getSheetPerfNow() : 0
  const previousHeight = sheetViewportHeight.value
  const finishPerfLog = (
    nextHeight: number | 'auto',
    changed: boolean,
    rendered: boolean,
    detail: Record<string, unknown> = {},
  ) => {
    if (!perfStart) {
      return
    }
    const perfEnd = getSheetPerfNow()
    recordSheetPerfEvent('layout.viewportHeight', {
      duration: roundSheetPerfMs(perfEnd - perfStart),
      perfStart: roundSheetPerfMs(perfStart),
      perfEnd: roundSheetPerfMs(perfEnd),
      detail: {
        reason: getReason(),
        previousHeight,
        nextHeight,
        changed,
        rendered,
        ...detail,
      },
    })
  }

  await nextTick()

  const sheetFrame = sheetFrameRef.value
  if (!sheetFrame || props.sheetId == null || isContentHeightMode.value) {
    const changed = sheetViewportHeight.value !== 'auto'
    sheetViewportHeight.value = 'auto'
    let rendered = false
    if (changed) {
      rendered = renderCurrentHotWithReason('viewport-height-auto')
    }
    finishPerfLog('auto', changed, rendered, {
      hasSheetFrame: !!sheetFrame,
      sheetId: props.sheetId,
      isContentHeightMode: isContentHeightMode.value,
    })
    return rendered
  }

  const frameRect = sheetFrame.getBoundingClientRect()
  const containerHeight = Math.floor(sheetFrame.clientHeight || frameRect.height)
  const windowHeight = Math.floor(window.innerHeight || document.documentElement.clientHeight || 0)
  const viewportRemainingHeight = windowHeight > 0
    ? Math.floor(windowHeight - frameRect.top - SHEET_VIEWPORT_BOTTOM_GAP)
    : 0
  const availableHeight = viewportRemainingHeight > 0
    ? Math.min(containerHeight, viewportRemainingHeight)
    : containerHeight
  if (!Number.isFinite(availableHeight) || availableHeight <= 0) {
    finishPerfLog(previousHeight, false, false, {
      availableHeight,
      containerHeight,
      viewportRemainingHeight,
      windowHeight,
      frameTop: frameRect.top,
      frameClientHeight: sheetFrame.clientHeight,
      frameRectHeight: frameRect.height,
    })
    return false
  }

  const changed = sheetViewportHeight.value !== availableHeight
  let rendered = false
  if (changed) {
    sheetViewportHeight.value = availableHeight
    rendered = renderCurrentHotWithReason('viewport-height-changed')
  }
  finishPerfLog(availableHeight, changed, rendered, {
    containerHeight,
    viewportRemainingHeight,
    windowHeight,
    frameTop: frameRect.top,
    frameClientHeight: sheetFrame.clientHeight,
    frameRectHeight: frameRect.height,
  })
  return rendered
}

async function prepareSheetHotViewportBeforeMount(reason = 'beforeHotMount') {
  if (!sheetHotViewportMountPending.value) {
    return 'not-gated'
  }
  await nextTick()
  if (!shouldRenderSheetContent.value || !isOriginalSheetViewActive.value || isContentHeightMode.value) {
    clearSheetHotViewportMountGate()
    return 'skipped'
  }
  await updateSheetViewportHeight(reason)
  clearSheetHotViewportMountGate()
  await nextTick()
  return 'ready'
}

function handleWindowResize() {
  scheduleSheetFreezeMeasurement()
  if (isSheetDocumentHidden()) {
    return
  }
  closeColumnNotePopover()
  scheduleRichTextInlineToolbarSync()
  updateRichTextContentEditorPosition()
  void updateSheetViewportHeight('windowResize')
}

function handleWindowScroll(event: Event) {
  if (!(event.target instanceof Element && event.target.closest('.sheet-column-filter-popover, .sheet-column-note-popover'))) {
    if (columnFilterPopover.value.visible) closeColumnFilterPopover()
    if (columnNotePopover.value.visible) closeColumnNotePopover()
  }
  updateRichTextContentEditorPosition()
  scheduleRichTextInlineToolbarSync()
}

function handleSheetVisibilityChange() {
  if (isSheetDocumentHidden()) {
    sheetHiddenFrameSize = measureSheetFrameSize()
    if (sheetRenderEnhancementFrame != null || sheetRenderPhase.value !== 'ready') {
      finishSheetRenderEnhancement()
    }
    return
  }

  const previousFrameSize = sheetHiddenFrameSize
  sheetHiddenFrameSize = null
  const currentFrameSize = measureSheetFrameSize()
  if (previousFrameSize && currentFrameSize && !isSameSheetFrameSize(previousFrameSize, currentFrameSize)) {
    void updateSheetViewportHeight('visibilityRestore')
  }
}

function captureSheetScrollPosition() {
  const gridElement = sheetFrameRef.value?.querySelector('.ht_master .wtHolder') as HTMLElement | null
  const pageElement = getMainScrollContainer()
  return {
    gridLeft: gridElement?.scrollLeft ?? 0,
    gridTop: gridElement?.scrollTop ?? 0,
    pageLeft: pageElement?.scrollLeft ?? 0,
    pageTop: pageElement?.scrollTop ?? 0,
  }
}

function restoreSheetScrollPosition(position: ReturnType<typeof captureSheetScrollPosition>) {
  void nextTick(() => {
    const gridElement = sheetFrameRef.value?.querySelector('.ht_master .wtHolder') as HTMLElement | null
    const pageElement = getMainScrollContainer()
    if (gridElement) {
      gridElement.scrollLeft = position.gridLeft
      gridElement.scrollTop = position.gridTop
    }
    if (pageElement) {
      pageElement.scrollLeft = position.pageLeft
      pageElement.scrollTop = position.pageTop
    }
  })
}

function clearSheetOverlayAlignmentFrame() {
  if (sheetOverlayAlignmentFrame != null && typeof window !== 'undefined') {
    window.cancelAnimationFrame(sheetOverlayAlignmentFrame)
  }
  sheetOverlayAlignmentFrame = null
  sheetOverlayAlignmentPending = false
  if (sheetOverlayScrollSyncFrame != null && typeof window !== 'undefined') {
    window.cancelAnimationFrame(sheetOverlayScrollSyncFrame)
  }
  sheetOverlayScrollSyncFrame = null
}

function syncSheetOverlayScrollFromMaster() {
  const sheetFrame = sheetFrameRef.value
  const masterHolder = sheetFrame?.querySelector('.ht_master .wtHolder') as HTMLElement | null
  if (!sheetFrame || !masterHolder) {
    return
  }

  const { scrollLeft, scrollTop } = masterHolder
  const masterClientWidth = masterHolder.clientWidth
  const masterClientHeight = masterHolder.clientHeight
  sheetFrame.querySelectorAll<HTMLElement>('.ht_clone_top .wtHolder, .ht_clone_bottom .wtHolder')
    .forEach((holder) => {
      // The master holder can be narrower by the vertical scrollbar width.
      // Give horizontal overlays the same viewport before copying scrollLeft;
      // otherwise their smaller max scroll offset leaves frozen rows shifted
      // near the right edge of wide sheets.
      if (masterClientWidth > 0 && holder.clientWidth !== masterClientWidth) {
        holder.style.width = `${masterClientWidth}px`
        holder.style.maxWidth = `${masterClientWidth}px`
      }
      if (holder.scrollLeft !== scrollLeft) {
        holder.scrollLeft = scrollLeft
      }
    })
  sheetFrame.querySelectorAll<HTMLElement>('.ht_clone_inline_start .wtHolder, .ht_clone_left .wtHolder')
    .forEach((holder) => {
      if (masterClientHeight > 0 && holder.clientHeight !== masterClientHeight) {
        holder.style.height = `${masterClientHeight}px`
        holder.style.maxHeight = `${masterClientHeight}px`
      }
      if (holder.scrollTop !== scrollTop) {
        holder.scrollTop = scrollTop
      }
    })
}

function scheduleSheetOverlayScrollSyncFromMaster() {
  if (typeof window === 'undefined') {
    syncSheetOverlayScrollFromMaster()
    return
  }
  if (sheetOverlayScrollSyncFrame != null) {
    window.cancelAnimationFrame(sheetOverlayScrollSyncFrame)
  }
  sheetOverlayScrollSyncFrame = window.requestAnimationFrame(() => {
    sheetOverlayScrollSyncFrame = null
    syncSheetOverlayScrollFromMaster()
  })
}

function refreshSheetOverlayAlignment() {
  const hot = getHotInstance() as SheetHotWithInternalView | null
  if (!hot) {
    return
  }

  const view = hot.view
  const walkontable = view?._wt
  const overlays = walkontable?.wtOverlays
  try {
    hot.render()
    syncSheetOverlayScrollFromMaster()
    view?.adjustElementsSize?.()
    overlays?.syncScrollPositions?.()
    overlays?.syncScrollWithMaster?.()
    overlays?.adjustElementsSize?.()
    overlays?.refresh?.(true)
    overlays?.refreshAll?.()
    walkontable?.selectionManager?.refreshAllBorderHandleStyles?.()
    syncSheetOverlayScrollFromMaster()
    scheduleSheetOverlayScrollSyncFromMaster()
  } catch (error) {
    console.warn('Failed to align note sheet overlays:', error)
  }
}

function scheduleSheetOverlayAlignment() {
  if (sheetOverlayAlignmentPending) {
    return
  }
  sheetOverlayAlignmentPending = true
  void nextTick(() => {
    if (typeof window === 'undefined') {
      sheetOverlayAlignmentPending = false
      refreshSheetOverlayAlignment()
      return
    }
    sheetOverlayAlignmentFrame = window.requestAnimationFrame(() => {
      sheetOverlayAlignmentFrame = null
      sheetOverlayAlignmentPending = false
      refreshSheetOverlayAlignment()
      updateRichTextContentEditorPosition()
    })
  })
}

function shouldRealignOverlayForSelection(row: number, column: number) {
  if (row < 0 || column < 0) {
    return false
  }

  const merge = findMergedCellAtGridCell(row, column)
  return !!merge && (merge.rowspan > 1 || merge.colspan > 1)
}

function scheduleSheetFreezeMeasurement() {
  if (typeof window === 'undefined' || sheetFreezeMeasurementFrame != null) return
  sheetFreezeMeasurementFrame = window.requestAnimationFrame(() => {
    sheetFreezeMeasurementFrame = null
    const frame = sheetFrameRef.value
    const holder = frame?.querySelector<HTMLElement>('.ht_master .wtHolder')
    const hot = getHotInstance()
    if (!frame || !holder || !hot || isSheetDocumentHidden()) return

    const bounds = holder.getBoundingClientRect()
    const viewport = window.visualViewport
    const viewportLeft = viewport?.offsetLeft ?? 0
    const viewportTop = viewport?.offsetTop ?? 0
    const width = Math.max(0, Math.min(bounds.left + holder.clientWidth, viewportLeft + (viewport?.width ?? window.innerWidth)) - Math.max(bounds.left, viewportLeft))
    const height = Math.max(0, Math.min(bounds.top + holder.clientHeight, viewportTop + (viewport?.height ?? window.innerHeight)) - Math.max(bounds.top, viewportTop))
    if (width <= 0 || height <= 0) return

    const hiddenColumns = hotHiddenColumnIndexSet.value
    let frozenWidth = rowMarkerColumnCount.value > 0 ? rowMarkerColumnWidth.value : 0
    for (let column = 0; column < configuredFrozenColumns.value; column += 1) {
      const hotColumn = toHotColumnIndex(column)
      if (!hiddenColumns.has(hotColumn)) {
        frozenWidth += hot.getColWidth(hotColumn)
      }
    }

    const hiddenRows = new Set(sheetFilterHiddenRows.value)
    const header = holder.querySelector('thead')
    let frozenHeight = header instanceof HTMLElement ? header.offsetHeight : 0
    for (let row = 0; row < configuredFrozenRows.value; row += 1) {
      if (!hiddenRows.has(row)) {
        frozenHeight += hot.getRowHeight(row) ?? sheetHotRenderRowHeightResolver.value(row)
      }
    }
    sheetColumnFreezeFits.value = frozenWidth <= width / 2
    sheetRowFreezeFits.value = frozenHeight <= height / 2
  })
}

function bindSheetLayoutObserver() {
  sheetLayoutObserver?.disconnect()
  sheetLayoutObserver = null

  if (typeof ResizeObserver === 'undefined') {
    return
  }

  const scrollContainer = getMainScrollContainer()
  if (!scrollContainer) {
    return
  }

  sheetLayoutObserver = new ResizeObserver(() => {
    scheduleSheetFreezeMeasurement()
    if (isSheetDocumentHidden()) {
      return
    }
    void updateSheetViewportHeight('layoutResizeObserver')
  })
  sheetLayoutObserver.observe(scrollContainer)
  if (sheetFrameRef.value) sheetLayoutObserver.observe(sheetFrameRef.value)
}

function syncRowsFromGrid() {
  const hot = getHotInstance()
  if (!hot) {
    return rows.value
  }

  const sourceRows = hot.getSourceData() as unknown[]
  const currentHotGridRows = sheetHotGridRows.value
  if (
    sourceRows.length > currentHotGridRows.length
    && (workspaceLoading.value || suppressPersistence || sheetRenderPhase.value !== 'ready')
  ) {
    hot.loadData(currentHotGridRows)
    renderHotWithReason(hot, 'sync-rows-revert-during-load')
    return rows.value
  }
  rows.value = sourceRows
    .slice(sheetHeaderRowCount.value)
    .map((row) => normalizeRow(Array.isArray(row) ? row.slice(rowMarkerColumnCount.value) : row, columnHeaders.value))
  return rows.value
}

function refreshGridStructure() {
  const hot = getHotInstance()
  if (!hot) {
    return
  }

  updateHotSettingsWithMergeReset(hot, {
    colHeaders: sheetColumnHeaders.value,
    colWidths: [...sheetHotColumnWidths.value],
    rowHeaders: false,
    fixedRowsTop: fixedRowsTop.value,
    fixedColumnsStart: fixedHotColumnsStart.value,
    hiddenColumns: {
      columns: [...hotHiddenColumnIndexes.value],
      indicators: false,
    },
    hiddenRows: {
      rows: [...sheetFilterHiddenRows.value],
      indicators: false,
    },
    ...getCurrentSheetHotRenderSettings(),
  })
  loadCurrentHotGridRows(hot)
  renderHotWithReason(hot, 'grid-structure-refresh')
}

function selectColumnMarker(columnIndex: number, extendSelection = false) {
  const hot = getHotInstance()
  if (!hot || columnIndex < 0 || columnIndex >= columnHeaders.value.length) {
    return false
  }

  clearEditingColumnState()
  closeColumnNotePopover()
  if (formulaBarFocused.value) {
    commitFormulaBarDraft()
  }
  clearSheetHeaderSelection()
  clearFormulaBarSelection()
  const anchor = extendSelection
    ? (columnMarkerSelectionAnchor ?? selectedColumnMarkerBounds.value?.start ?? columnIndex)
    : columnIndex
  const startColumn = Math.min(anchor, columnIndex)
  const endColumn = Math.max(anchor, columnIndex)
  const selected = startColumn === endColumn
    ? hot.selectColumns(toHotColumnIndex(startColumn))
    : hot.selectColumns(toHotColumnIndex(startColumn), toHotColumnIndex(endColumn))
  if (selected) {
    columnMarkerSelectionAnchor = anchor
  }
  hot.listen()
  syncColumnMarkerSelection()
  refreshContextMenuFallbackSelectionState()
  return selected
}

function normalizeMovedColumnIndexes(movedColumns: number[]) {
  return Array.from(new Set(
    movedColumns
      .filter((index) => Number.isInteger(index) && index >= 0 && index < columnHeaders.value.length),
  )).sort((left, right) => left - right)
}

function normalizeMovedRowIndexes(movedRows: number[]) {
  return Array.from(new Set(
    movedRows
      .map((index) => getDataRowIndex(index))
      .filter((index) => Number.isInteger(index) && index >= 0 && index < rows.value.length),
  )).sort((left, right) => left - right)
}

function countMoveFinalIndex(movedColumns: number[], dropIndex: number | undefined, fallbackFinalIndex: number) {
  if (dropIndex == null) {
    return fallbackFinalIndex
  }

  let lowerThanDropIndex = 0
  for (const columnIndex of movedColumns) {
    if (columnIndex < dropIndex) {
      lowerThanDropIndex += 1
    }
  }

  return dropIndex - lowerThanDropIndex
}

function getEffectiveMovedColumnsForDrag(movedColumns: number[]) {
  const normalizedMovedColumns = normalizeMovedColumnIndexes(movedColumns)
  const bounds = getSelectionColumnBounds()

  if (!bounds || bounds.start === bounds.end || isSelectedByCorner()) {
    return normalizedMovedColumns
  }

  if (!normalizedMovedColumns.length) {
    return normalizedMovedColumns
  }

  const selectionContainsDraggedColumn = normalizedMovedColumns.every((columnIndex) => (
    columnIndex >= bounds.start && columnIndex <= bounds.end
  ))
  if (!selectionContainsDraggedColumn) {
    return normalizedMovedColumns
  }

  return Array.from({ length: bounds.end - bounds.start + 1 }, (_, offset) => bounds.start + offset)
}

function getEffectiveMovedRowsForDrag(movedRows: number[]) {
  const normalizedMovedRows = normalizeMovedRowIndexes(movedRows)
  const bounds = getSelectionRowBounds()

  if (!bounds || bounds.start === bounds.end || isSelectedByCorner()) {
    return normalizedMovedRows
  }

  if (!normalizedMovedRows.length) {
    return normalizedMovedRows
  }

  const selectionContainsDraggedRow = normalizedMovedRows.every((rowIndex) => (
    rowIndex >= bounds.start && rowIndex <= bounds.end
  ))
  if (!selectionContainsDraggedRow) {
    return normalizedMovedRows
  }

  return Array.from({ length: bounds.end - bounds.start + 1 }, (_, offset) => bounds.start + offset)
}

function reorderItemsByMove<T>(items: T[], movedIndexes: number[], finalIndex: number) {
  if (!items.length || !movedIndexes.length) {
    return [...items]
  }

  const normalizedIndexes = Array.from(new Set(
    movedIndexes
      .filter((index) => Number.isInteger(index) && index >= 0 && index < items.length),
  )).sort((left, right) => left - right)

  if (!normalizedIndexes.length) {
    return [...items]
  }

  const movedIndexSet = new Set(normalizedIndexes)
  const movedItems = normalizedIndexes.map((index) => items[index] as T)
  const remainingItems = items.filter((_, index) => !movedIndexSet.has(index))
  const insertionIndex = Math.min(Math.max(finalIndex, 0), remainingItems.length)

  remainingItems.splice(insertionIndex, 0, ...movedItems)
  return remainingItems
}

function insertDataEntityRows(startIndex: number, amount: number) {
  if (amount <= 0) {
    return
  }
  const nextIds = [...dataRowEntityIds.value]
  nextIds.splice(
    Math.min(Math.max(startIndex, 0), nextIds.length),
    0,
    ...Array.from({ length: amount }, (_, offset) => (
      createSheetEntityId(`row_${getDocumentRowIndex(startIndex + offset)}`)
    )),
  )
  dataRowEntityIds.value = nextIds
}

function removeDataEntityRows(startIndex: number, amount: number) {
  if (amount <= 0) {
    return
  }
  const nextIds = [...dataRowEntityIds.value]
  const removedIds = nextIds.splice(Math.max(startIndex, 0), amount)
  dataRowEntityIds.value = nextIds
  if (!removedIds.length) {
    return
  }

  const removed = new Set(removedIds)
  const nextCells: SheetEntityCellMap = { ...entityCells.value }
  removed.forEach((rowId) => {
    delete nextCells[rowId]
  })
  entityCells.value = nextCells
}

function moveDataEntityRows(movedRows: number[], finalIndex: number) {
  dataRowEntityIds.value = reorderItemsByMove(dataRowEntityIds.value, movedRows, finalIndex)
}

function insertColumnEntityIds(startIndex: number, amount: number) {
  if (amount <= 0) {
    return
  }
  const nextIds = [...columnEntityIds.value]
  nextIds.splice(
    Math.min(Math.max(startIndex, 0), nextIds.length),
    0,
    ...Array.from({ length: amount }, (_, offset) => (
      createSheetEntityId(`col_${startIndex + offset}`)
    )),
  )
  columnEntityIds.value = nextIds
}

function removeColumnEntityIds(startIndex: number, amount: number) {
  if (amount <= 0) {
    return
  }
  const nextIds = [...columnEntityIds.value]
  const removedIds = nextIds.splice(Math.max(startIndex, 0), amount)
  columnEntityIds.value = nextIds
  if (!removedIds.length) {
    return
  }

  const removed = new Set(removedIds)
  const nextCells: SheetEntityCellMap = {}
  for (const [rowId, rowCells] of Object.entries(entityCells.value)) {
    const nextRowCells = { ...rowCells }
    removed.forEach((columnId) => {
      delete nextRowCells[columnId]
    })
    if (Object.keys(nextRowCells).length) {
      nextCells[rowId] = nextRowCells
    }
  }
  entityCells.value = nextCells
}

function moveColumnEntityIds(movedColumns: number[], finalIndex: number) {
  columnEntityIds.value = reorderItemsByMove(columnEntityIds.value, movedColumns, finalIndex)
}

function transformCellMetaPositions(
  source: SheetCellMetaMap,
  mapper: (position: { row: number; column: number }) => { row: number; column: number } | null,
) {
  const nextMeta: SheetCellMetaMap = {}
  for (const [key, meta] of Object.entries(source)) {
    const position = parseCellMetaKey(key)
    if (!position) {
      continue
    }

    const nextPosition = mapper(position)
    if (!nextPosition || nextPosition.row < 0 || nextPosition.column < 0) {
      continue
    }
    nextMeta[createCellMetaKey(nextPosition.row, nextPosition.column)] = meta
  }
  return normalizeCellMetaMap(nextMeta, columnHeaders.value.length)
}

function shiftCellMetaRows(startDocumentRow: number, amount: number) {
  if (amount === 0) {
    return
  }

  cellMeta.value = transformCellMetaPositions(cellMeta.value, ({ row, column }) => ({
    row: row >= startDocumentRow ? row + amount : row,
    column,
  }))
}

function removeCellMetaRows(startDocumentRow: number, amount: number) {
  if (amount <= 0) {
    return
  }
  const endDocumentRow = startDocumentRow + amount

  cellMeta.value = transformCellMetaPositions(cellMeta.value, ({ row, column }) => {
    if (row >= startDocumentRow && row < endDocumentRow) {
      return null
    }
    return {
      row: row >= endDocumentRow ? row - amount : row,
      column,
    }
  })
}

function shiftCellMetaColumns(startColumn: number, amount: number) {
  if (amount === 0) {
    return
  }

  cellMeta.value = transformCellMetaPositions(cellMeta.value, ({ row, column }) => ({
    row,
    column: column >= startColumn ? column + amount : column,
  }))
}

function removeCellMetaColumns(startColumn: number, amount: number) {
  if (amount <= 0) {
    return
  }
  const endColumn = startColumn + amount

  cellMeta.value = transformCellMetaPositions(cellMeta.value, ({ row, column }) => {
    if (column >= startColumn && column < endColumn) {
      return null
    }
    return {
      row,
      column: column >= endColumn ? column - amount : column,
    }
  })
}

function normalizeCurrentMergedCells(
  source = mergedCells.value,
  rowCount = getMergedCellsDocumentRowCount(),
  columnCount = columnHeaders.value.length,
) {
  return normalizeMergedCells(source, rowCount, columnCount)
}

function insertMergedCellRows(startRow: number, amount: number) {
  if (amount <= 0) {
    return
  }
  mergedCells.value = normalizeCurrentMergedCells(mergedCells.value.map((cell) => {
    if (cell.row < startRow && startRow < cell.row + cell.rowspan) {
      return { ...cell, rowspan: cell.rowspan + amount }
    }
    return cell.row >= startRow ? { ...cell, row: cell.row + amount } : cell
  }), getMergedCellsDocumentRowCount() + amount)
}

function removeMergedCellRows(startRow: number, amount: number) {
  if (amount <= 0) {
    return
  }
  const endRow = startRow + amount
  mergedCells.value = normalizeCurrentMergedCells(mergedCells.value.map((cell) => {
    const cellEnd = cell.row + cell.rowspan
    if (cellEnd <= startRow) {
      return cell
    }
    if (cell.row >= endRow) {
      return { ...cell, row: cell.row - amount }
    }
    const overlap = Math.min(cellEnd, endRow) - Math.max(cell.row, startRow)
    const nextRowspan = cell.rowspan - Math.max(0, overlap)
    const nextRow = cell.row >= startRow ? startRow : cell.row
    return { ...cell, row: nextRow, rowspan: nextRowspan }
  }).filter((cell) => cell.rowspan > 1 || cell.colspan > 1))
}

function insertDocumentGridRows(startDocumentRow: number, amount: number) {
  if (amount <= 0) {
    return
  }
  shiftCellMetaRows(startDocumentRow, amount)
  insertMergedCellRows(startDocumentRow, amount)
}

function removeDocumentGridRows(startDocumentRow: number, amount: number) {
  if (amount <= 0) {
    return
  }
  removeCellMetaRows(startDocumentRow, amount)
  removeMergedCellRows(startDocumentRow, amount)
}

function remapDocumentAnchorsForHeaderRowCountChange(previousHeaderRowCount: number, nextHeaderRowCount: number) {
  const delta = nextHeaderRowCount - previousHeaderRowCount
  if (delta === 0) {
    return
  }

  if (delta > 0) {
    insertDocumentGridRows(previousHeaderRowCount, delta)
    return
  }

  removeDocumentGridRows(nextHeaderRowCount, -delta)
}

function insertMergedCellColumns(startColumn: number, amount: number) {
  if (amount <= 0) {
    return
  }
  mergedCells.value = normalizeCurrentMergedCells(mergedCells.value.map((cell) => {
    if (cell.col < startColumn && startColumn < cell.col + cell.colspan) {
      return { ...cell, colspan: cell.colspan + amount }
    }
    return cell.col >= startColumn ? { ...cell, col: cell.col + amount } : cell
  }), getMergedCellsDocumentRowCount(), columnHeaders.value.length + amount)
}

function removeMergedCellColumns(startColumn: number, amount: number) {
  if (amount <= 0) {
    return
  }
  const endColumn = startColumn + amount
  mergedCells.value = normalizeCurrentMergedCells(mergedCells.value.map((cell) => {
    const cellEnd = cell.col + cell.colspan
    if (cellEnd <= startColumn) {
      return cell
    }
    if (cell.col >= endColumn) {
      return { ...cell, col: cell.col - amount }
    }
    const overlap = Math.min(cellEnd, endColumn) - Math.max(cell.col, startColumn)
    const nextColspan = cell.colspan - Math.max(0, overlap)
    const nextCol = cell.col >= startColumn ? startColumn : cell.col
    return { ...cell, col: nextCol, colspan: nextColspan }
  }).filter((cell) => cell.rowspan > 1 || cell.colspan > 1))
}

function buildMoveIndexMap(length: number, movedIndexes: number[], finalIndex: number) {
  const sourceIndexes = Array.from({ length }, (_, index) => index)
  const nextOrder = reorderItemsByMove(sourceIndexes, movedIndexes, finalIndex)
  const indexMap = new Map<number, number>()
  nextOrder.forEach((sourceIndex, nextIndex) => {
    indexMap.set(sourceIndex, nextIndex)
  })
  return indexMap
}

function remapRowsWithFormulaReferenceMaps(
  sourceRows: SheetRow[],
  rowIndexMap?: Map<number, number>,
  columnIndexMap?: Map<number, number>,
) {
  const headers = columnHeaders.value
  const nextRows = Array.from({ length: sourceRows.length }, () => createEmptyRow(headers.length))

  const headerRowCount = sheetHeaderRowCount.value
  const pageStart = getDocumentRowIndex(0)
  const pageEnd = pageStart + sourceRows.length
  const formulaRowIndexMapper = rowIndexMap
    ? (rowIndex: number) => {
        if (rowIndex < headerRowCount) {
          return rowIndex
        }
        const documentDataRowIndex = rowIndex - headerRowCount
        if (documentDataRowIndex < pageStart || documentDataRowIndex >= pageEnd) {
          return rowIndex
        }
        const localDataRowIndex = documentDataRowIndex - pageStart
        return headerRowCount + pageStart + (rowIndexMap.get(localDataRowIndex) ?? localDataRowIndex)
      }
    : undefined

  sourceRows.forEach((row, sourceRowIndex) => {
    const normalizedRow = normalizeRow(row, headers)
    const targetRowIndex = rowIndexMap?.get(sourceRowIndex) ?? sourceRowIndex
    if (targetRowIndex < 0 || targetRowIndex >= nextRows.length) {
      return
    }

    normalizedRow.forEach((cellValue, sourceColumnIndex) => {
      const targetColumnIndex = columnIndexMap?.get(sourceColumnIndex) ?? sourceColumnIndex
      if (targetColumnIndex < 0 || targetColumnIndex >= headers.length) {
        return
      }

      nextRows[targetRowIndex][targetColumnIndex] = remapFormulaCellReferences(
        cellValue,
        formulaRowIndexMapper,
        columnIndexMap ? (columnIndex) => columnIndexMap.get(columnIndex) ?? columnIndex : undefined,
      )
    })
  })

  return nextRows
}

function remapFormulaReferencesInRows(
  rowIndexMapper?: (rowIndex: number) => number | null,
  columnIndexMapper?: (columnIndex: number) => number | null,
) {
  if (!rowIndexMapper && !columnIndexMapper) {
    return rows.value
  }

  let changed = false
  const headers = columnHeaders.value
  const headerRowCount = sheetHeaderRowCount.value
  const formulaRowIndexMapper = rowIndexMapper
    ? (rowIndex: number) => {
        if (rowIndex < headerRowCount) {
          return rowIndex
        }
        const documentDataRowIndex = rowIndex - headerRowCount
        const nextDocumentDataRowIndex = rowIndexMapper(documentDataRowIndex)
        return nextDocumentDataRowIndex == null ? null : headerRowCount + nextDocumentDataRowIndex
      }
    : undefined
  const nextRows = rows.value.map((row, rowIndex) => (
    normalizeRow(row, headers).map((cellValue, columnIndex) => {
      if (!isFormulaExpression(cellValue)) {
        return cellValue
      }

      const nextValue = remapFormulaCellReferences(cellValue, formulaRowIndexMapper, columnIndexMapper)
      if (nextValue !== cellValue) {
        changed = true
      }
      return nextValue
    })
  ))

  if (!changed) {
    return rows.value
  }

  rows.value = nextRows
  loadCurrentHotGridRows(getHotInstance())
  return nextRows
}

function moveCellMetaColumns(movedColumns: number[], finalIndex: number) {
  const indexMap = buildMoveIndexMap(columnHeaders.value.length, movedColumns, finalIndex)
  cellMeta.value = transformCellMetaPositions(cellMeta.value, ({ row, column }) => ({
    row,
    column: indexMap.get(column) ?? column,
  }))
}

function moveCellMetaRows(movedRows: number[], finalIndex: number) {
  const pageStart = sheetHeaderRowCount.value + getDocumentRowIndex(0)
  const indexMap = buildMoveIndexMap(rows.value.length, movedRows, finalIndex)
  const pageEnd = pageStart + rows.value.length

  cellMeta.value = transformCellMetaPositions(cellMeta.value, ({ row, column }) => {
    if (row < pageStart || row >= pageEnd) {
      return { row, column }
    }
    const localRow = row - pageStart
    return {
      row: pageStart + (indexMap.get(localRow) ?? localRow),
      column,
    }
  })
}

function canMoveMergedCellsColumns(movedColumns: number[]) {
  const moved = new Set(movedColumns)
  return normalizeCurrentMergedCells().every((cell) => {
    let touched = 0
    for (let column = cell.col; column < cell.col + cell.colspan; column += 1) {
      if (moved.has(column)) {
        touched += 1
      }
    }
    return touched === 0 || touched === cell.colspan
  })
}

function moveMergedCellsColumns(movedColumns: number[], finalIndex: number) {
  const indexMap = buildMoveIndexMap(columnHeaders.value.length, movedColumns, finalIndex)
  mergedCells.value = normalizeCurrentMergedCells(mergedCells.value.map((cell) => {
    const mappedColumns = Array.from({ length: cell.colspan }, (_, offset) => indexMap.get(cell.col + offset) ?? cell.col + offset)
      .sort((left, right) => left - right)
    return { ...cell, col: mappedColumns[0] ?? cell.col }
  }))
}

function canMoveMergedCellsRows(movedRows: number[]) {
  const pageStart = sheetHeaderRowCount.value + getDocumentRowIndex(0)
  const moved = new Set(movedRows.map((row) => pageStart + row))
  return normalizeCurrentMergedCells().every((cell) => {
    let touched = 0
    for (let row = cell.row; row < cell.row + cell.rowspan; row += 1) {
      if (moved.has(row)) {
        touched += 1
      }
    }
    return touched === 0 || touched === cell.rowspan
  })
}

function moveMergedCellsRows(movedRows: number[], finalIndex: number) {
  const pageStart = sheetHeaderRowCount.value + getDocumentRowIndex(0)
  const indexMap = buildMoveIndexMap(rows.value.length, movedRows, finalIndex)
  mergedCells.value = normalizeCurrentMergedCells(mergedCells.value.map((cell) => {
    if (cell.row < pageStart || cell.row >= pageStart + rows.value.length) {
      return cell
    }
    const mappedRows = Array.from({ length: cell.rowspan }, (_, offset) => {
      const localRow = cell.row + offset - pageStart
      return pageStart + (indexMap.get(localRow) ?? localRow)
    }).sort((left, right) => left - right)
    return { ...cell, row: mappedRows[0] ?? cell.row }
  }))
}

function moveDataRowsToFinalIndex(movedRows: number[], finalIndex: number) {
  const effectiveMovedRows = normalizeMovedRowIndexes(movedRows.map((row) => getGridRowIndex(row)))
  const effectiveFinalIndex = Math.min(Math.max(finalIndex, 0), rows.value.length - effectiveMovedRows.length)
  const effectiveMovePossible = (
    effectiveMovedRows.length > 0
    && effectiveFinalIndex >= 0
    && effectiveFinalIndex + effectiveMovedRows.length <= rows.value.length
    && canMoveMergedCellsRows(effectiveMovedRows)
  )

  if (!effectiveMovePossible) {
    return false
  }

  const rowIndexMap = buildMoveIndexMap(rows.value.length, effectiveMovedRows, effectiveFinalIndex)
  const orderChanged = Array.from({ length: rows.value.length }, (_, index) => index)
    .some((index) => (rowIndexMap.get(index) ?? index) !== index)
  if (!orderChanged) {
    return false
  }

  const nextRows = remapRowsWithFormulaReferenceMaps(rows.value, rowIndexMap)

  pushLocalUndoSnapshot()
  clearEditingColumnState()
  moveDataEntityRows(effectiveMovedRows, effectiveFinalIndex)
  moveCellMetaRows(effectiveMovedRows, effectiveFinalIndex)
  moveMergedCellsRows(effectiveMovedRows, effectiveFinalIndex)
  rows.value = nextRows
  const movedRangeStart = effectiveFinalIndex
  const movedRangeEnd = effectiveFinalIndex + effectiveMovedRows.length - 1
  const hot = getHotInstance()
  if (hot) {
    loadCurrentHotGridRows(hot)
    renderHotWithReason(hot, 'row-move')
    void nextTick(() => {
      hot.selectRows(getGridRowIndex(movedRangeStart), getGridRowIndex(movedRangeEnd))
    })
  }
  void refreshComputedRowHeights()

  return true
}

function remapVisiblePageCellMetaRows(rowIndexMap: Map<number, number>) {
  const pageStart = sheetHeaderRowCount.value + getDocumentRowIndex(0)
  const pageEnd = pageStart + rows.value.length
  cellMeta.value = transformCellMetaPositions(cellMeta.value, ({ row, column }) => {
    if (row < pageStart || row >= pageEnd) {
      return { row, column }
    }
    const localRow = row - pageStart
    return {
      row: pageStart + (rowIndexMap.get(localRow) ?? localRow),
      column,
    }
  })
}

function handleBeforeColumnMove(
  movedColumns: number[],
  finalIndex: number,
  dropIndex: number | undefined,
  movePossible: boolean,
) {
  if (!canEditConfig.value) {
    return false
  }

  if (movedColumns.some((column) => isRowMarkerHotColumn(column))) {
    return false
  }

  const movedSheetColumns = movedColumns.map((column) => toSheetColumnIndex(column))
  const sheetFinalIndex = Math.max(0, toSheetColumnIndex(finalIndex))
  const sheetDropIndex = dropIndex == null ? undefined : Math.max(0, toSheetColumnIndex(dropIndex))
  const effectiveMovedColumns = getEffectiveMovedColumnsForDrag(movedSheetColumns)
  const effectiveFinalIndex = countMoveFinalIndex(effectiveMovedColumns, sheetDropIndex, sheetFinalIndex)
  const effectiveMovePossible = (
    movePossible
    && effectiveMovedColumns.length > 0
    && effectiveFinalIndex >= 0
    && effectiveFinalIndex + effectiveMovedColumns.length <= columnHeaders.value.length
    && canMoveMergedCellsColumns(effectiveMovedColumns)
  )

  if (!effectiveMovePossible) {
    return false
  }

  const nextHeaders = reorderItemsByMove(columnHeaders.value, effectiveMovedColumns, effectiveFinalIndex)
  const nextWidths = reorderItemsByMove(columnWidths.value, effectiveMovedColumns, effectiveFinalIndex)
  const columnIndexMap = buildMoveIndexMap(columnHeaders.value.length, effectiveMovedColumns, effectiveFinalIndex)
  const nextRows = remapRowsWithFormulaReferenceMaps(rows.value, undefined, columnIndexMap)

  const headersChanged = nextHeaders.some((header, index) => header !== columnHeaders.value[index])
  if (!headersChanged) {
    return false
  }

  pushLocalUndoSnapshot()
  clearEditingColumnState()
  moveColumnEntityIds(effectiveMovedColumns, effectiveFinalIndex)
  moveCellMetaColumns(effectiveMovedColumns, effectiveFinalIndex)
  moveMergedCellsColumns(effectiveMovedColumns, effectiveFinalIndex)
  columnHeaders.value = nextHeaders
  columnWidths.value = nextWidths
  rows.value = nextRows
  columnConfigs.value = normalizeColumnConfigs(columnConfigs.value, nextHeaders)
  const movedRangeStart = effectiveFinalIndex
  const movedRangeEnd = effectiveFinalIndex + effectiveMovedColumns.length - 1
  const hot = getHotInstance()
  if (hot) {
    updateHotSettingsWithMergeReset(hot, {
      colHeaders: sheetColumnHeaders.value,
      colWidths: [...sheetHotColumnWidths.value],
      fixedRowsTop: fixedRowsTop.value,
      fixedColumnsStart: fixedHotColumnsStart.value,
      mergeCells: sheetHotRenderMergeCells.value,
    })
    loadCurrentHotGridRows(hot)
    renderHotWithReason(hot, 'column-move')
    void nextTick(() => {
      hot.selectColumns(toHotColumnIndex(movedRangeStart), toHotColumnIndex(movedRangeEnd))
    })
  } else {
    refreshGridStructure()
  }
  void refreshComputedRowHeights()

  return false
}

function handleBeforeRowMove(
  movedRows: number[],
  finalIndex: number,
  dropIndex: number | undefined,
  movePossible: boolean,
) {
  if (!canEditData.value) {
    return false
  }

  const effectiveMovedRows = getEffectiveMovedRowsForDrag(movedRows)
  const dataFinalIndex = Math.max(0, getDataRowIndex(finalIndex))
  const dataDropIndex = dropIndex == null ? undefined : Math.max(0, getDataRowIndex(dropIndex))
  const effectiveFinalIndex = countMoveFinalIndex(effectiveMovedRows, dataDropIndex, dataFinalIndex)
  const effectiveMovePossible = (
    movePossible
    && effectiveMovedRows.length > 0
    && effectiveFinalIndex >= 0
    && effectiveFinalIndex + effectiveMovedRows.length <= rows.value.length
    && canMoveMergedCellsRows(effectiveMovedRows)
  )

  if (!effectiveMovePossible) {
    return false
  }

  moveDataRowsToFinalIndex(effectiveMovedRows, effectiveFinalIndex)

  return false
}

function focusEditingColumnInput(select = true) {
  void nextTick(() => {
    const input = editingHeaderInputEl
    if (!input) {
      return
    }
    input.focus()
    if (select) {
      input.select()
    }
  })
}

function startInlineRenameColumn(columnIndex: number) {
  if (!ensureCanEditConfig()) {
    return
  }

  if (columnIndex < 0 || columnIndex >= columnHeaders.value.length) {
    return
  }

  editingColumnIndex.value = columnIndex
  editingColumnTitle.value = columnHeaders.value[columnIndex] ?? createFallbackHeader(columnIndex)
  refreshGridStructure()
  focusEditingColumnInput()
}

function commitInlineRenameColumn() {
  if (!canEditConfig.value) {
    clearEditingColumnState()
    refreshGridStructure()
    return
  }

  const columnIndex = editingColumnIndex.value
  if (columnIndex == null || columnIndex < 0 || columnIndex >= columnHeaders.value.length) {
    clearEditingColumnState()
    return
  }

  const currentHeader = columnHeaders.value[columnIndex] ?? createFallbackHeader(columnIndex)
  const nextHeader = editingColumnTitle.value.trim()

  if (nextHeader === currentHeader) {
    clearEditingColumnState()
    refreshGridStructure()
    return
  }

  if (!renameColumnHeaderAtIndex(columnIndex, nextHeader, { focusOnInvalid: true })) {
    return
  }

  clearEditingColumnState()
  refreshGridStructure()
}

function renameColumnHeaderAtIndex(
  columnIndex: number,
  nextHeaderSource: string,
  options: { focusOnInvalid?: boolean } = {},
) {
  if (columnIndex < 0 || columnIndex >= columnHeaders.value.length) {
    return false
  }

  const currentHeader = columnHeaders.value[columnIndex] ?? createFallbackHeader(columnIndex)
  const nextHeader = nextHeaderSource.trim()

  if (!nextHeader) {
    ElMessage.warning('字段名不能为空')
    if (options.focusOnInvalid) {
      focusEditingColumnInput()
    }
    return false
  }

  if (columnHeaders.value.some((header, index) => index !== columnIndex && header === nextHeader)) {
    ElMessage.warning('字段名不能重复')
    if (options.focusOnInvalid) {
      focusEditingColumnInput()
    }
    return false
  }

  if (nextHeader === currentHeader) {
    return false
  }

  const nextHeaders = [...columnHeaders.value]
  nextHeaders[columnIndex] = nextHeader
  columnHeaders.value = nextHeaders
  const nextWidths = [...columnWidths.value]
  nextWidths[columnIndex] = Math.max(nextWidths[columnIndex] ?? MIN_COLUMN_WIDTH, getAdaptiveColumnWidth(nextHeader))
  columnWidths.value = nextWidths

  const nextConfigs = { ...columnConfigs.value }
  const currentConfig = nextConfigs[currentHeader]
  delete nextConfigs[currentHeader]
  if (currentConfig) {
    nextConfigs[nextHeader] = { ...currentConfig }
  }
  columnConfigs.value = nextConfigs
  return true
}

function setColumnNoteAtIndex(columnIndex: number, nextNoteSource: string) {
  const header = columnHeaders.value[columnIndex]
  if (!header) {
    return false
  }

  const nextNote = normalizeColumnNote(nextNoteSource)
  const currentNote = getColumnNote(columnIndex)
  if (nextNote === currentNote) {
    return false
  }

  const nextConfigs = { ...columnConfigs.value }
  const nextConfig: SheetColumnConfig = { ...(nextConfigs[header] ?? {}) }
  if (nextNote) {
    nextConfig.note = nextNote
  } else {
    delete nextConfig.note
  }
  nextConfigs[header] = nextConfig
  const previousHeaderRowCount = sheetHeaderRowCount.value
  const normalizedNextConfigs = normalizeColumnConfigs(nextConfigs, columnHeaders.value)
  const willHaveColumnNoteEntityRow = hasColumnNoteEntityRow.value || nextNote !== ''
  const nextHeaderRowCount = getSheetHeaderRowCountForColumnNoteEntity(willHaveColumnNoteEntityRow)
  const nextRows = remapRowsFormulaReferencesForHeaderRowCountChange(
    rows.value,
    previousHeaderRowCount,
    nextHeaderRowCount,
  )
  columnConfigs.value = normalizedNextConfigs
  if (nextRows !== rows.value) {
    rows.value = nextRows
  }
  remapDocumentAnchorsForHeaderRowCountChange(previousHeaderRowCount, nextHeaderRowCount)
  if (willHaveColumnNoteEntityRow) {
    materializeColumnNotePrefixRow({ [columnIndex]: nextNote })
  }
  return true
}

function setHeaderGroupLabelAtGridCell(rowIndex: number, columnIndex: number, nextLabelSource: string) {
  if (rowIndex < 0 || rowIndex >= normalizedHeaderGroups.value.length || columnIndex < 0) {
    return false
  }

  const nextGroups = normalizedHeaderGroups.value.map((row) => row.map((cell) => ({ ...cell })))
  const row = nextGroups[rowIndex]
  if (!row) {
    return false
  }

  let startColumn = 0
  for (let cellIndex = 0; cellIndex < row.length; cellIndex += 1) {
    const cell = row[cellIndex]
    const colspan = Math.max(1, cell.colspan ?? 1)
    const endColumn = startColumn + colspan - 1
    if (columnIndex >= startColumn && columnIndex <= endColumn) {
      const nextLabel = normalizeCellValue(nextLabelSource)
      if (nextLabel === cell.label) {
        return false
      }
      row[cellIndex] = { ...cell, label: nextLabel }
      headerGroups.value = normalizeHeaderGroups(nextGroups, columnHeaders.value.length)
      return true
    }
    startColumn += colspan
  }

  return false
}

function applySheetHeaderGridChange(gridRowIndex: number, columnIndex: number, nextValue: unknown) {
  if (columnIndex < 0 || !isSheetHeaderGridRow(gridRowIndex)) {
    return false
  }

  const textValue = normalizeCellValue(nextValue)
  const clearRichTextAfterChange = (changed: boolean) => {
    if (changed) {
      const documentRow = getDocumentGridRowIndex(gridRowIndex)
      if (isFormulaExpression(textValue)) {
        clearCellRichTextFormat(documentRow, columnIndex)
      } else {
        clearCellRichText(documentRow, columnIndex)
      }
    }
    return changed
  }
  if (gridRowIndex < normalizedHeaderGroups.value.length) {
    return clearRichTextAfterChange(setHeaderGroupLabelAtGridCell(gridRowIndex, columnIndex, textValue))
  }
  if (gridRowIndex === columnHeaderLevel.value) {
    return clearRichTextAfterChange(renameColumnHeaderAtIndex(columnIndex, textValue))
  }
  if (gridRowIndex === columnNoteHeaderLevel.value) {
    return clearRichTextAfterChange(setColumnNoteAtIndex(columnIndex, textValue))
  }
  return false
}

function cancelInlineRenameColumn() {
  clearEditingColumnState()
  refreshGridStructure()
}

function isManualColumnResizerMouseTarget(event: MouseEvent) {
  const target = event.target
  return target instanceof Element && !!target.closest('.manualColumnResizer')
}

function isSheetCellActionButtonMouseTarget(event: MouseEvent) {
  const target = event.target
  return target instanceof Element && !!target.closest('.sheet-cell-action-button-inner')
}

function shouldTriggerSheetCellActionFromMouseEvent(event: MouseEvent) {
  return isSheetCellActionButtonMouseTarget(event) || touchContextMenuFallbackEnabled.value
}

function normalizeHotSelectionRange(value: unknown): SheetSelectionRange | null {
  if (!Array.isArray(value) || value.length < 4) {
    return null
  }
  const range = value.slice(0, 4).map((item) => Number(item))
  return range.every((item) => Number.isInteger(item))
    ? range as SheetSelectionRange
    : null
}

function shouldDeferCellSelectionForDrag(event: MouseEvent) {
  return (
    touchContextMenuFallbackEnabled.value
    && event.button === 0
    && !event.ctrlKey
    && !event.metaKey
    && !isFormulaReferencePickMode()
    && !formulaReferenceRangeState
  )
}

function disableNativeCellSelection(controller?: CellMouseSelectionController) {
  if (controller) {
    controller.row = false
    controller.column = false
    controller.cell = false
  }
}

function stopNativeCellSelectionForDeferredDrag(
  event: MouseEvent,
  controller?: CellMouseSelectionController,
) {
  disableNativeCellSelection(controller)
  event.stopImmediatePropagation()
}

function isCellLinkOpenMouseEvent(event: MouseEvent) {
  return event.button === 0 && (event.ctrlKey || event.metaKey) && !event.altKey
}

function clearFormulaReferenceInteractionState() {
  finishFormulaReferenceRange()
  clearFormulaReferencePreviewRange()
  clearFormulaReferenceReplacementSpan()
  clearFormulaReferencePointerDownReset()
  formulaReferencePointerDown = false
}

function clearCellLinkOpenPointerGuard() {
  window.removeEventListener('mousemove', handleCellLinkOpenPointerGuardEvent, true)
  window.removeEventListener('mouseover', handleCellLinkOpenPointerGuardEvent, true)
  window.removeEventListener('mouseup', handleCellLinkOpenPointerGuardMouseUp)
  window.removeEventListener('click', handleCellLinkOpenPointerGuardEvent, true)
  if (cellLinkOpenPointerGuardTimer != null) {
    window.clearTimeout(cellLinkOpenPointerGuardTimer)
    cellLinkOpenPointerGuardTimer = null
  }
  cellLinkOpenPointerGuardActive = false
  cellLinkOpenPendingLink = null
  cellLinkOpenPendingCompleted = false
}

function completePendingCellLinkOpen() {
  if (!cellLinkOpenPointerGuardActive || cellLinkOpenPendingCompleted || !cellLinkOpenPendingLink) {
    return
  }

  const link = cellLinkOpenPendingLink
  cellLinkOpenPendingCompleted = true
  openCellLink(link)
}

function handleCellLinkOpenPointerGuardEvent(event: MouseEvent) {
  if (!cellLinkOpenPointerGuardActive) {
    return
  }

  event.preventDefault()
  event.stopImmediatePropagation()
  if (event.type === 'click') {
    completePendingCellLinkOpen()
    clearCellLinkOpenPointerGuard()
  }
}

function handleCellLinkOpenPointerGuardMouseUp(event: MouseEvent) {
  if (!cellLinkOpenPointerGuardActive) {
    return
  }

  event.preventDefault()
  completePendingCellLinkOpen()
  if (cellLinkOpenPointerGuardTimer != null) {
    window.clearTimeout(cellLinkOpenPointerGuardTimer)
  }
  cellLinkOpenPointerGuardTimer = window.setTimeout(() => {
    clearCellLinkOpenPointerGuard()
  }, 250)
}

function beginCellLinkOpenPointerGuard(link: SheetCellLink) {
  clearCellLinkOpenPointerGuard()
  cellLinkOpenPointerGuardActive = true
  cellLinkOpenPendingLink = link
  cellLinkOpenPendingCompleted = false
  window.addEventListener('mousemove', handleCellLinkOpenPointerGuardEvent, true)
  window.addEventListener('mouseover', handleCellLinkOpenPointerGuardEvent, true)
  window.addEventListener('mouseup', handleCellLinkOpenPointerGuardMouseUp)
  window.addEventListener('click', handleCellLinkOpenPointerGuardEvent, true)
  cellLinkOpenPointerGuardTimer = window.setTimeout(() => {
    clearCellLinkOpenPointerGuard()
  }, 1200)
}

function selectCellForLinkOpen(gridRowIndex: number, columnIndex: number) {
  const hotColumn = toHotColumnIndex(columnIndex)
  if (gridRowIndex < 0 || hotColumn < 0) {
    return
  }

  clearFormulaReferenceInteractionState()
  if (formulaBarFocused.value) {
    commitFormulaBarDraft()
    blurFormulaBarInput()
  }

  const editor = getActiveOpenedEditor()
  if (editor && typeof editor.finishEditing === 'function') {
    editor.finishEditing(false)
  }

  const applySelection = () => {
    const hot = getHotInstance()
    if (hot && !hot.isDestroyed) {
      hot.selectCell(gridRowIndex, hotColumn, gridRowIndex, hotColumn, true, false)
      hot.listen()
    } else {
      setFormulaBarGridCell(gridRowIndex, columnIndex)
    }
    syncColumnMarkerSelection()
    refreshContextMenuFallbackSelectionState()
  }

  applySelection()
  window.setTimeout(applySelection, 0)
}

function openCellLinkFromMouseEvent(
  event: MouseEvent,
  controller: CellMouseSelectionController,
  link: SheetCellLink | null,
  gridRowIndex: number,
  columnIndex: number,
) {
  if (!link || !isCellLinkOpenMouseEvent(event)) {
    return false
  }

  disableNativeCellSelection(controller)
  event.preventDefault()
  event.stopImmediatePropagation()
  selectCellForLinkOpen(gridRowIndex, columnIndex)
  beginCellLinkOpenPointerGuard(link)
  return true
}

function clearDeferredCellSelectionState() {
  window.removeEventListener('mousemove', handleDeferredCellSelectionPointerMove, true)
  window.removeEventListener('mouseup', handleDeferredCellSelectionWindowMouseUp)
  deferredCellSelectionState = null
}

function markDeferredCellSelectionDragFromPoint(clientX: number, clientY: number) {
  const state = deferredCellSelectionState
  if (!state || state.dragged) {
    return
  }
  const distance = Math.hypot(clientX - state.startX, clientY - state.startY)
  if (distance >= DEFERRED_CELL_SELECTION_DRAG_THRESHOLD_PX) {
    state.dragged = true
  }
}

function handleDeferredCellSelectionPointerMove(event: MouseEvent) {
  markDeferredCellSelectionDragFromPoint(event.clientX, event.clientY)
}

function restoreSelectionBeforeDeferredCellDrag(state: DeferredCellSelectionState) {
  const hot = getHotInstance()
  if (hot && state.previousSelection) {
    hot.selectCell(
      state.previousSelection[0],
      state.previousSelection[1],
      state.previousSelection[2],
      state.previousSelection[3],
      true,
      false,
    )
  } else {
    hot?.deselectCell?.()
  }
  formulaBarCell.value = state.previousFormulaBarCell
    ? { ...state.previousFormulaBarCell }
    : null
  selectedSheetHeaderCell.value = state.previousSheetHeaderCell
    ? { ...state.previousSheetHeaderCell }
    : null
  syncFormulaBarDraftFromSelectedCell(true)
  refreshContextMenuFallbackSelectionState()
}

function selectDeferredCell(row: number, hotColumn: number) {
  const column = toSheetColumnIndex(hotColumn)
  if (row < 0 || column < 0) {
    return
  }

  const anchor = getMergeAnchorForGridCell(row, column)
  const hot = getHotInstance()
  if (hot) {
    hot.selectCell(anchor.row, toHotColumnIndex(anchor.column), anchor.row, toHotColumnIndex(anchor.column), true, false)
    hot.listen()
  } else {
    setFormulaBarGridCell(anchor.row, anchor.column)
  }
}

function finishDeferredCellSelectionFromCell(event: MouseEvent, coords: { row: number; col: number }) {
  const state = deferredCellSelectionState
  if (!state) {
    return false
  }

  markDeferredCellSelectionDragFromPoint(event.clientX, event.clientY)
  const isSameCell = coords.row === state.startRow && coords.col === state.startHotColumn
  clearDeferredCellSelectionState()

  if (!state.dragged && isSameCell) {
    selectDeferredCell(state.startRow, state.startHotColumn)
  } else {
    restoreSelectionBeforeDeferredCellDrag(state)
  }

  event.stopImmediatePropagation()
  return true
}

function handleDeferredCellSelectionWindowMouseUp() {
  const state = deferredCellSelectionState
  if (!state) {
    return
  }
  clearDeferredCellSelectionState()
  if (state.dragged) {
    restoreSelectionBeforeDeferredCellDrag(state)
  } else {
    selectDeferredCell(state.startRow, state.startHotColumn)
  }
}

function beginDeferredCellSelectionForDrag(event: MouseEvent, coords: { row: number; col: number }) {
  const previousFormulaBarCell = formulaBarCell.value ? { ...formulaBarCell.value } : null
  const previousSheetHeaderCell = selectedSheetHeaderCell.value ? { ...selectedSheetHeaderCell.value } : null
  deferredCellSelectionState = {
    startRow: coords.row,
    startHotColumn: coords.col,
    startX: event.clientX,
    startY: event.clientY,
    dragged: false,
    previousSelection: normalizeHotSelectionRange(getHotInstance()?.getSelectedLast()),
    previousFormulaBarCell,
    previousSheetHeaderCell,
  }
  window.addEventListener('mousemove', handleDeferredCellSelectionPointerMove, true)
  window.addEventListener('mouseup', handleDeferredCellSelectionWindowMouseUp)
}

function handleBeforeCellMouseDown(
  event: MouseEvent,
  coords: { row: number; col: number },
  _td: HTMLTableCellElement,
  controller: CellMouseSelectionController,
) {
  markSheetPerfInput({
    kind: 'mouse',
    row: coords.row,
    hotColumn: coords.col,
    button: event.button,
  })

  if (coords.row < 0) {
    return
  }

  if (coords.col < 0) {
    return
  }

  if (shouldPreserveSelectionForContextPointer(event, coords.row, coords.col)) {
    disableNativeCellSelection(controller)
    event.stopImmediatePropagation()
    return
  }

  if (isRowMarkerHotColumn(coords.col)) {
    event.preventDefault()
    event.stopImmediatePropagation()
    if (controller) {
      controller.row = false
      controller.column = false
      controller.cell = false
    }
    clearSheetHeaderSelection()
    clearFormulaBarSelection()
    selectRowFromMarker(coords.row, event.shiftKey)
    return
  }

  const column = toSheetColumnIndex(coords.col)
  if (column < 0) {
    return
  }

  const anchor = getMergeAnchorForGridCell(coords.row, column)

  if (isSheetHeaderGridRow(coords.row) && isManualColumnResizerMouseTarget(event)) {
    return
  }

  const sheetCellAction = event.button === 0
    ? getSheetCellActionAtDocumentCell(anchor.documentRow, anchor.column)
    : null
  if (sheetCellAction && shouldTriggerSheetCellActionFromMouseEvent(event)) {
    disableNativeCellSelection(controller)
    triggerSheetCellActionButtonFromEvent(event, sheetCellAction, {
      documentRow: anchor.documentRow,
      column: anchor.column,
    })
    return
  }

  if (isSheetHeaderGridRow(coords.row)) {
    const headerLevel = getSheetHeaderGridLevel(anchor.row)
    const headerLink = headerLevel === columnHeaderLevel.value
      ? getCellLinkAt(anchor.documentRow, anchor.column) ?? getColumnHeaderLink(anchor.column)
      : null
    if (openCellLinkFromMouseEvent(event, controller, headerLink, anchor.row, anchor.column)) {
      return
    }

    if (
      event.button === 0
      && insertFormulaReferenceText(getCellReferenceLabelForSheetRow(anchor.documentRow, anchor.column))
    ) {
      markFormulaReferencePointerDown()
      stopFormulaReferenceCellSelection(event, controller)
      return
    }

    if (shouldDeferCellSelectionForDrag(event)) {
      beginDeferredCellSelectionForDrag(event, coords)
      stopNativeCellSelectionForDeferredDrag(event, controller)
      return
    }
    selectedSheetHeaderCell.value = { column: anchor.column, headerLevel }
    return
  }

  clearSheetHeaderSelection()
  if (event.button !== 0) {
    return
  }

  const dataRow = getDataRowIndex(anchor.row)
  if (dataRow < 0) {
    return
  }
  if (shouldDeferCellSelectionForDrag(event)) {
    beginDeferredCellSelectionForDrag(event, coords)
    stopNativeCellSelectionForDeferredDrag(event, controller)
    return
  }
  const link = getCellLinkAt(anchor.documentRow, anchor.column)
  if (openCellLinkFromMouseEvent(event, controller, link, anchor.row, anchor.column)) {
    return
  }
  if (beginFormulaReferenceRange(dataRow, anchor.column)) {
    stopFormulaReferenceCellSelection(event, controller)
    return
  }
}

function handleBeforeCellMouseOver(
  event: MouseEvent,
  coords: { row: number; col: number },
  _td: HTMLTableCellElement,
  controller: CellMouseSelectionController,
) {
  if (cellLinkOpenPointerGuardActive) {
    disableNativeCellSelection(controller)
    event.preventDefault()
    event.stopImmediatePropagation()
    return
  }

  if (deferredCellSelectionState) {
    if (
      coords.row !== deferredCellSelectionState.startRow
      || coords.col !== deferredCellSelectionState.startHotColumn
    ) {
      deferredCellSelectionState.dragged = true
    }
    markDeferredCellSelectionDragFromPoint(event.clientX, event.clientY)
    stopNativeCellSelectionForDeferredDrag(event, controller)
    return
  }

  if (!formulaReferenceRangeState || coords.row < 0 || coords.col < 0) {
    return
  }
  const column = toSheetColumnIndex(coords.col)
  if (column < 0) {
    return
  }
  const dataRow = getDataRowIndex(coords.row)
  if (dataRow < 0) {
    return
  }

  if (event.buttons !== 1) {
    finishFormulaReferenceRange({ restoreFocus: true })
    return
  }

  updateFormulaReferenceRange(dataRow, column)
  stopFormulaReferenceCellSelection(event, controller)
}

function handleBeforeCellMouseUp(
  event: MouseEvent,
  coords: { row: number; col: number },
) {
  if (cellLinkOpenPointerGuardActive) {
    event.preventDefault()
    return
  }

  if (finishDeferredCellSelectionFromCell(event, coords)) {
    return
  }

  if (!formulaReferenceRangeState) {
    return
  }

  if (coords.row >= 0 && coords.col >= 0) {
    const column = toSheetColumnIndex(coords.col)
    const dataRow = getDataRowIndex(coords.row)
    if (dataRow >= 0 && column >= 0) {
      updateFormulaReferenceRange(dataRow, column)
    }
  }
  finishFormulaReferenceRange({ restoreFocus: true })
  event.preventDefault()
}

function handleHeaderMouseDown(event: MouseEvent, coords: { row: number; col: number }) {
  const column = coords.col >= 0 ? toSheetColumnIndex(coords.col) : -1
  const dataRow = coords.row >= 0 ? getDataRowIndex(coords.row) : -1
  if (dataRow >= 0 && column >= 0 && event.button === 0 && isFormulaReferencePickMode()) {
    markFormulaReferencePointerDown()
    return
  }

  clearSheetHeaderSelection()
}

function applyHeaderCellStyle(
  column: number,
  th: HTMLTableHeaderCellElement,
  headerLevel: number,
  explicitCellStyle: SheetCellStyle | null = null,
) {
  th.style.removeProperty('background-color')
  th.style.removeProperty('color')
  th.style.removeProperty('font-weight')

  if (column < 0 || headerLevel < 0) {
    return
  }

  if (isRegistrationStandardUserIdHeaderColumn(column, headerLevel)) {
    th.style.setProperty('background-color', REGISTRATION_STANDARD_USER_ID_HEADER_BACKGROUND, 'important')
    th.style.setProperty('font-weight', '600')
    return
  }

  if (explicitCellStyle?.background_color || explicitCellStyle?.text_color) {
    if (explicitCellStyle.background_color) {
      th.style.setProperty('background-color', explicitCellStyle.background_color, 'important')
    }
    if (explicitCellStyle.text_color) {
      th.style.setProperty('color', explicitCellStyle.text_color, 'important')
    }
    th.style.setProperty('font-weight', '600')
    return
  }

  const baseStyle = nestedHeaderStyleRows.value[headerLevel]?.[column] ?? null
  const style = headerLevel === columnHeaderLevel.value
    ? resolveGridFieldHeaderStyle(column, baseStyle)
    : baseStyle
  if (!style) {
    return
  }

  if (style.background_color) {
    th.style.setProperty('background-color', style.background_color, 'important')
  }
  if (style.text_color) {
    th.style.setProperty('color', style.text_color, 'important')
  }
  if (style.background_color || style.text_color) {
    th.style.setProperty('font-weight', '600')
  }
}

function applyCellMetaStyle(TD: HTMLTableCellElement, style: SheetCellStyle | null) {
  if (style?.background_color) {
    TD.style.setProperty('background-color', style.background_color, 'important')
  }
  if (style?.text_color) {
    TD.style.setProperty('color', style.text_color, 'important')
  }
  if (style?.font_family) {
    TD.style.setProperty('font-family', getCellFontFamilyStyle(style.font_family), 'important')
  }
  if (style?.font_size) {
    TD.style.setProperty('font-size', `${style.font_size}px`, 'important')
    TD.style.setProperty('line-height', `${getColumnLineHeightFromFontSize(style.font_size)}px`, 'important')
  }
  if (style?.text_align) {
    TD.style.setProperty('text-align', style.text_align, 'important')
  }
  if (style?.vertical_align) {
    TD.style.setProperty('vertical-align', style.vertical_align, 'important')
  }
}

function resetRenderedCellState(TD: HTMLTableCellElement) {
  TD.classList.remove(
    'htDimmed',
    'sheet-cell-has-link',
    'sheet-cell-has-action',
    'sheet-cell-formula',
    'sheet-cell-formula-error',
    'sheet-cell-formula-reference-preview',
    'sheet-cell-single-line',
    'sheet-cell-wrap',
    'sheet-freeze-column-boundary',
    'sheet-freeze-row-boundary',
    'sheet-row-marker-cell',
    'sheet-grid-header-cell',
    'sheet-grid-group-header-cell',
    'sheet-grid-field-header-cell',
    'sheet-grid-field-header-cell-filtered',
    'sheet-grid-note-header-cell',
    'sheet-hidden-column-cell',
  )
  TD.style.removeProperty('background-color')
  TD.style.removeProperty('color')
  TD.style.removeProperty('font-family')
  TD.style.removeProperty('font-size')
  TD.style.removeProperty('font-weight')
  TD.style.removeProperty('line-height')
  TD.style.removeProperty('text-align')
  TD.style.removeProperty('vertical-align')
  if (TD.dataset.hyperlinkUrl) {
    delete TD.dataset.hyperlinkUrl
  }
  if (TD.dataset.sheetRowMarker) {
    delete TD.dataset.sheetRowMarker
  }
  if (TD.title) {
    TD.removeAttribute('title')
  }
  TD.onmousedown = null
}

function renderFieldHeaderCell(TD: HTMLTableCellElement, column: number) {
  const headerTitle = columnHeaders.value[column] ?? createFallbackHeader(column)
  if (editingColumnIndex.value !== column) {
    if (editingHeaderInputEl && editingHeaderInputEl.closest('td') === TD) {
      editingHeaderInputEl = null
    }
    TD.textContent = ''
    const label = document.createElement('span')
    label.className = 'sheet-header-label'
    const cellStyle = getCellStyleAt(getDocumentGridRowIndex(columnHeaderLevel.value), column)
    if (cellStyle?.text_align === 'left') {
      label.style.justifyContent = 'flex-start'
    } else if (cellStyle?.text_align === 'right') {
      label.style.justifyContent = 'flex-end'
    } else if (cellStyle?.text_align === 'center') {
      label.style.justifyContent = 'center'
    }

    const titleEl = document.createElement('span')
    titleEl.className = 'sheet-header-title'
    titleEl.textContent = headerTitle
    const note = getColumnNote(column)
    const headerLink = getCellLinkAt(getDocumentGridRowIndex(columnHeaderLevel.value), column) ?? getColumnHeaderLink(column)
    if (headerLink) {
      TD.classList.add('sheet-cell-has-link')
      TD.dataset.hyperlinkUrl = headerLink.url
      titleEl.classList.add('has-link')
      titleEl.dataset.hyperlinkUrl = headerLink.url
    }
    if (note && columnNoteDisplayMode.value === 'hover') {
      const title = headerLink ? `${note}\n${headerLink.url}` : note
      titleEl.setAttribute('aria-label', title)
      label.addEventListener('mouseenter', () => {
        openColumnNotePopover(column, label.getBoundingClientRect())
      })
      label.addEventListener('mouseleave', () => {
        closeColumnNotePopover()
      })
    } else if (headerLink) {
      titleEl.title = headerLink.url
      titleEl.setAttribute('aria-label', headerLink.url)
      TD.title = headerLink.url
    }
    label.appendChild(titleEl)
    if (isColumnFilterEnabled(column)) {
      const filterButton = document.createElement('button')
      filterButton.type = 'button'
      filterButton.className = 'sheet-header-filter-button'
      filterButton.classList.toggle('is-active', isColumnFilterActive(column))
      filterButton.title = isColumnFilterActive(column) ? '筛选已生效' : '筛选'
      filterButton.setAttribute('aria-label', `${headerTitle} 筛选`)
      filterButton.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 3.5h11L9.2 8.4v3.2l-2.4 1.1V8.4L2.5 3.5Z"/></svg>'
      filterButton.addEventListener('mousedown', (event) => {
        event.stopPropagation()
      })
      filterButton.addEventListener('click', (event) => {
        event.preventDefault()
        event.stopPropagation()
        closeColumnNotePopover()
        openColumnFilterPopover(column, filterButton.getBoundingClientRect())
      })
      label.appendChild(filterButton)
    }
    TD.appendChild(label)
    return
  }

  const currentInput = TD.querySelector('.sheet-header-rename-input') as HTMLInputElement | null
  if (currentInput) {
    currentInput.value = editingColumnTitle.value
    currentInput.style.width = getEditingColumnInputWidth(editingColumnTitle.value)
    editingHeaderInputEl = currentInput
    return
  }

  TD.textContent = ''
  const input = document.createElement('input')
  input.className = 'sheet-header-rename-input'
  input.value = editingColumnTitle.value
  input.style.width = getEditingColumnInputWidth(editingColumnTitle.value)
  input.setAttribute('maxlength', '120')
  input.addEventListener('input', () => {
    editingColumnTitle.value = input.value
    input.style.width = getEditingColumnInputWidth(editingColumnTitle.value)
  })
  input.addEventListener('click', (event) => event.stopPropagation())
  input.addEventListener('mousedown', (event) => event.stopPropagation())
  input.addEventListener('dblclick', (event) => event.stopPropagation())
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault()
      commitInlineRenameColumn()
      return
    }
    if (event.key === 'Escape') {
      event.preventDefault()
      cancelInlineRenameColumn()
    }
  })
  input.addEventListener('blur', () => {
    commitInlineRenameColumn()
  })
  TD.appendChild(input)
  editingHeaderInputEl = input
  focusEditingColumnInput()
}

function renderRowMarkerCell(TD: HTMLTableCellElement, row: number) {
  resetRenderedCellState(TD)
  TD.classList.add('sheet-row-marker-cell')
  TD.classList.toggle('sheet-freeze-row-boundary', isFreezeRowBoundary(row))
  TD.dataset.sheetRowMarker = String(row)
  TD.onmousedown = (event) => {
    if (event.button !== 0 && event.button !== 2) {
      return
    }
    if (shouldPreserveSelectionForContextPointer(event, row, 0)) {
      return
    }
    clearSheetHeaderSelection()
    clearFormulaBarSelection()
    if (!selectRowFromMarker(row, event.shiftKey)) {
      return
    }
    if (event.button === 0) {
      event.preventDefault()
      event.stopPropagation()
    }
  }
  setRenderedCellText(TD, getSheetRowHeaderLabel(row))
}

function renderSheetHeaderGridCell(TD: HTMLTableCellElement, row: number, column: number, value: string) {
  resetRenderedCellState(TD)
  TD.classList.add('sheet-grid-header-cell')
  applyFreezePaneBoundaryClasses(TD, row, column)
  TD.dataset.sheetHeaderLevel = String(row)
  TD.dataset.sheetHeaderColumn = String(column)

  const documentRow = getDocumentGridRowIndex(row)
  const formulaCell = isFormulaExpression(value)
    ? getFormulaCellModelAtGridRow(row, column)
    : null
  const formulaText = formulaCell?.text ?? null
  const action = getCellActionAt(documentRow, column)
  if (action) {
    if (row < normalizedHeaderGroups.value.length) {
      TD.classList.add('sheet-grid-group-header-cell')
    } else if (row === columnHeaderLevel.value) {
      TD.classList.add('sheet-grid-field-header-cell')
    } else {
      TD.classList.add('sheet-grid-note-header-cell')
    }
    TD.classList.add('sheet-cell-has-action')
    const cellStyle = getCellStyleAt(documentRow, column)
    applyHeaderCellStyle(column, TD as unknown as HTMLTableHeaderCellElement, row, cellStyle)
    applyCellMetaStyle(TD, cellStyle)
    renderCellActionButton(TD, getCellActionDisplayLabel(action, value), action, {
      documentRow,
      column,
    }, value)
    const actionTitle = getCellActionTitle(action)
    if (actionTitle) {
      TD.title = actionTitle
    }
    return
  }

  if (row < normalizedHeaderGroups.value.length) {
    TD.classList.add('sheet-grid-group-header-cell')
    const cellStyle = getCellStyleAt(documentRow, column)
    applyHeaderCellStyle(column, TD as unknown as HTMLTableHeaderCellElement, row, cellStyle)
    applyCellMetaStyle(TD, cellStyle)
    const link = getCellLinkAt(documentRow, column)
    if (link) {
      TD.classList.add('sheet-cell-has-link')
      TD.dataset.hyperlinkUrl = link.url
      TD.title = link.url
    }
    const richText = formulaText == null ? getCellRichTextAt(documentRow, column, value) : null
    if (richText) {
      renderRichTextCell(TD, value, richText)
    } else {
      setRenderedCellText(TD, formulaText ?? value)
    }
    TD.classList.toggle('sheet-cell-formula', formulaText != null)
    TD.classList.toggle('sheet-cell-formula-error', formulaText != null && (isFormulaErrorValue(formulaCell?.value) || formulaCell.text.startsWith('#')))
    return
  }

  if (row === columnHeaderLevel.value) {
    TD.classList.add('sheet-grid-field-header-cell')
    TD.classList.toggle('sheet-grid-field-header-cell-filtered', isColumnFilterActive(column))
    const cellStyle = getCellStyleAt(documentRow, column)
    applyHeaderCellStyle(column, TD as unknown as HTMLTableHeaderCellElement, row, cellStyle)
    applyCellMetaStyle(TD, cellStyle)
    renderFieldHeaderCell(TD, column)
    return
  }

  TD.classList.add('sheet-grid-note-header-cell')
  const note = value || (hasMaterializedColumnNoteRow.value ? '' : getColumnNote(column))
  const renderedNote = formulaText ?? note
  applyCellMetaStyle(TD, getCellStyleAt(documentRow, column))
  const link = getCellLinkAt(documentRow, column)
  if (link) {
    TD.classList.add('sheet-cell-has-link')
    TD.dataset.hyperlinkUrl = link.url
  }
  const richText = formulaText == null ? getCellRichTextAt(documentRow, column, note) : null
  if (richText) {
    renderRichTextCell(TD, note, richText)
  } else {
    setRenderedCellText(TD, renderedNote)
  }
  TD.classList.toggle('sheet-cell-formula', formulaText != null)
  TD.classList.toggle('sheet-cell-formula-error', formulaText != null && (isFormulaErrorValue(formulaCell?.value) || formulaCell.text.startsWith('#')))
  if (link) {
    TD.title = link.url
  }
}

function renderCoreSheetHeaderGridCell(TD: HTMLTableCellElement, row: number, column: number, value: string) {
  resetRenderedCellState(TD)
  TD.classList.add('sheet-grid-header-cell')
  if (row < normalizedHeaderGroups.value.length) {
    TD.classList.add('sheet-grid-group-header-cell')
  } else if (row === columnHeaderLevel.value) {
    TD.classList.add('sheet-grid-field-header-cell')
  } else {
    TD.classList.add('sheet-grid-note-header-cell')
  }
  applyFreezePaneBoundaryClasses(TD, row, column)
  TD.dataset.sheetHeaderLevel = String(row)
  TD.dataset.sheetHeaderColumn = String(column)
  setRenderedCellText(TD, value)
}

function handleAfterGetColHeader(hotColumn: number, th: HTMLTableHeaderCellElement, headerLevel: number) {
  th.classList.remove(
    'sheet-col-marker',
    'sheet-row-marker-col-header',
    'sheet-column-marker-header-selected',
    'sheet-freeze-column-boundary',
  )
  th.classList.add('sheet-col-marker')
  if (hotColumn < 0) {
    th.dataset.sheetHeaderColumn = ''
    return
  }
  if (isRowMarkerHotColumn(hotColumn)) {
    th.classList.add('sheet-row-marker-col-header')
    th.dataset.sheetHeaderColumn = ''
    return
  }
  const column = toSheetColumnIndex(hotColumn)
  th.dataset.sheetHeaderColumn = String(column)
  th.classList.toggle('sheet-column-marker-header-selected', isColumnMarkerSelected(column))
  th.classList.toggle('sheet-freeze-column-boundary', isFreezeColumnBoundary(column))
  if (column < 0) {
    return
  }
}

function handleAfterGetRowHeader(row: number, th: HTMLTableHeaderCellElement) {
  th.classList.toggle('sheet-freeze-row-boundary', isFreezeRowBoundary(row))
}

function getColumnMarkerLabel(index: number) {
  return sheetViewSettings.value.column_marker_style === 'numbers'
    ? String(index + 1)
    : getExcelColumnLabel(index)
}

function areSheetViewSettingsEqual(left: SheetViewSettings, right: SheetViewSettings) {
  const normalizedLeft = normalizeSheetViewSettings(left)
  const normalizedRight = normalizeSheetViewSettings(right)
  return (
    normalizedLeft.show_row_numbers === normalizedRight.show_row_numbers
    && normalizedLeft.row_marker_numbering === normalizedRight.row_marker_numbering
    && normalizedLeft.row_marker_origin === normalizedRight.row_marker_origin
    && normalizedLeft.show_column_markers === normalizedRight.show_column_markers
    && normalizedLeft.column_marker_style === normalizedRight.column_marker_style
    && normalizedLeft.column_note_display === normalizedRight.column_note_display
    && normalizedLeft.height_mode === normalizedRight.height_mode
    && normalizedLeft.mobile_default_view === normalizedRight.mobile_default_view
    && normalizedLeft.frozen_row_count === normalizedRight.frozen_row_count
    && normalizedLeft.frozen_column_count === normalizedRight.frozen_column_count
    && normalizedLeft.pagination.enabled === normalizedRight.pagination.enabled
    && normalizedLeft.pagination.page_size === normalizedRight.pagination.page_size
  )
}

function createColumnFilterEnabledDraft(
  headers = columnHeaders.value,
  sourceConfigs: Record<string, SheetColumnConfig> = columnConfigs.value,
) {
  return Object.fromEntries(headers.map((header) => [
    header,
    normalizeColumnConfig(sourceConfigs[header]).filter_enabled,
  ]))
}

function setSheetSettingsAllColumnFilters(enabled: boolean) {
  sheetSettingsColumnFilterDraft.value = Object.fromEntries(
    columnHeaders.value.map((header) => [header, enabled]),
  )
}

function buildColumnConfigsWithFilterDraft(
  sourceConfigs: Record<string, SheetColumnConfig>,
  headers: string[],
  filterDraft: Record<string, boolean>,
) {
  const normalizedConfigs = normalizeColumnConfigs(sourceConfigs, headers)
  const nextConfigs: Record<string, SheetColumnConfig> = { ...normalizedConfigs }
  for (const header of headers) {
    const currentConfig = normalizeColumnConfig(normalizedConfigs[header])
    currentConfig.filter_enabled = filterDraft[header] === true
    const preservedConfig = pickPreservedColumnConfig(normalizedConfigs[header])
    const storedConfig = createStoredColumnConfig(currentConfig, preservedConfig)
    if (storedConfig) {
      nextConfigs[header] = storedConfig
    } else {
      delete nextConfigs[header]
    }
  }
  return normalizeColumnConfigs(nextConfigs, headers)
}

function createDefinedNameDraftRow(
  item?: Partial<NoteSheetDefinedNameItem>,
  fallbackScopeKey: DefinedNameScopeKey = getCurrentDefinedNameWorksheetScopeKey(),
): DefinedNameDraftRow {
  return {
    key: `${Date.now()}-${Math.random().toString(36).slice(2)}`,
    scopeKey: item?.scope === 'workbook' ? 'workbook' : fallbackScopeKey,
    name: normalizeCellValue(item?.name).trim(),
    formula: normalizeDefinedNameFormula(item?.formula),
    comment: normalizeCellValue(item?.comment).trim(),
  }
}

function refreshDefinedNameDraftRows() {
  definedNameDraftWorksheetScopes.value = [...definedNameWorksheetScopes.value]
  const worksheetRows = definedNameDraftWorksheetScopes.value.flatMap((scope) => (
    normalizeDefinedNameItems(scope.names, 'worksheet')
      .map((item) => createDefinedNameDraftRow(item, getDefinedNameWorksheetScopeKey(scope.sheet_id)))
  ))
  definedNameDraftRows.value = [
    ...normalizeDefinedNameItems(workbookDefinedNames.value, 'workbook')
      .map((item) => createDefinedNameDraftRow(item, 'workbook')),
    ...worksheetRows,
  ]
}

function captureDefinedNamesTarget() {
  const { sheetId, workbookId } = props
  const account = userStore.getGeneration()
  const request = definedNamesRequestVersion
  return {
    sheetId,
    workbookId,
    isActive: () => request === definedNamesRequestVersion && definedNamesDialogVisible.value
      && props.sheetId === sheetId && props.workbookId === workbookId
      && account === userStore.getGeneration() && canEditConfig.value,
  }
}

async function openDefinedNamesDialog() {
  if (props.sheetId == null || definedNamesLoading.value || definedNamesSaving.value || !ensureCanEditConfig()) return
  definedNamesRequestVersion += 1
  definedNamesDialogVisible.value = true
  const target = captureDefinedNamesTarget()
  definedNamesError.value = ''
  definedNamesLoadFailed.value = false
  definedNamesLoading.value = true
  try {
    const response = target.workbookId != null
      ? await fetchWorkbookDefinedNames(target.workbookId)
      : await fetchSheetDefinedNames(props.sheetId)
    if (!target.isActive()) return
    syncDefinedNamesFromResponse(response)
    refreshDefinedNameDraftRows()
  } catch (error) {
    if (!target.isActive()) return
    definedNamesLoadFailed.value = true
    definedNamesError.value = getSheetActionErrorMessage(error, '名称管理器加载失败')
  } finally {
    if (target.isActive()) definedNamesLoading.value = false
  }
}

function closeDefinedNamesDialog() {
  definedNamesRequestVersion += 1
  definedNamesDialogVisible.value = false
  definedNamesLoading.value = false
  definedNamesSaving.value = false
}

function addDefinedNameDraftRow() {
  const scopeKey = props.workbookId == null ? getCurrentDefinedNameWorksheetScopeKey() : 'workbook'
  const scope = scopeKey === 'workbook' ? 'workbook' : 'worksheet'
  definedNameDraftRows.value = [...definedNameDraftRows.value, createDefinedNameDraftRow({ scope }, scopeKey)]
}

function updateDefinedNameDraftRow(key: string, update: Partial<Omit<DefinedNameDraftRow, 'key'>>) {
  const row = definedNameDraftRows.value.find(item => item.key === key)
  if (row) Object.assign(row, update)
}

function removeDefinedNameDraftRow(key: string) {
  definedNameDraftRows.value = definedNameDraftRows.value.filter(row => row.key !== key)
}

async function applyDefinedNamesDialog() {
  if (definedNamesLoading.value || definedNamesSaving.value || definedNamesLoadFailed.value) return
  const target = captureDefinedNamesTarget()
  if (target.sheetId == null || !target.isActive()) return

  const validated = validateDefinedNameDraftRows(
    definedNameDraftRows.value, definedNameDraftWorksheetScopes.value.map(scope => scope.sheet_id), normalizeDefinedNameFormula,
  )
  if ('error' in validated) {
    definedNamesError.value = validated.error ?? ''
    return
  }
  const { workbookNames, worksheetNamesBySheetId } = validated
  if (workbookNames.length && target.workbookId == null) {
    definedNamesError.value = '工作簿名称需要在工作簿内使用'
    return
  }
  definedNamesSaving.value = true
  definedNamesError.value = ''
  const savedSerialBeforeFlush = savedChangeSerial
  const sheetVersionBeforeFlush = Number(sheetVersion.value || 1)
  const activeScopeVersion = definedNameDraftWorksheetScopes.value.find(scope => scope.sheet_id === target.sheetId)
    ?.sheet_version ?? sheetVersionBeforeFlush
  try {
    await flush()
    if (!target.isActive()) return
    const savedPage = savedChangeSerial > savedSerialBeforeFlush ? {
      id: target.sheetId, before: sheetVersionBeforeFlush, after: Number(sheetVersion.value || 1),
    } : undefined
    const response = target.workbookId != null
      ? await updateWorkbookDefinedNames(target.workbookId, serializeDefinedNameItems(workbookNames), {
        worksheets: serializeDefinedNameWorksheetScopes(worksheetNamesBySheetId, savedPage),
      })
      : await updateSheetDefinedNames(
        target.sheetId, serializeDefinedNameItems(worksheetNamesBySheetId.get(target.sheetId) ?? []),
        { baseVersion: savedPage?.before === activeScopeVersion ? savedPage.after : activeScopeVersion },
      )
    if (!target.isActive()) return
    syncDefinedNamesFromResponse(response)
    refreshFormulaDisplayState()
    renderCurrentHotWithReason('defined-names-save')
    closeDefinedNamesDialog()
    ElMessage.success('名称管理器已保存')
  } catch (error) {
    if (!target.isActive()) return
    if (getNoteSheetApiErrorStatus(error) === 409) {
      sheetRemoteConflictActive = true
      persistDraftDocument(buildCurrentDocument())
      definedNamesError.value = '工作表数据已由其他页面或系统任务更新，已保留本地草稿，请刷新后合并'
    } else {
      definedNamesError.value = getSheetActionErrorMessage(error, '名称管理器保存失败')
    }
  } finally {
    if (target.isActive()) definedNamesSaving.value = false
  }
}

function openSheetSettings() {
  if (props.sheetId == null) {
    return
  }
  if (!ensureCanEditConfig()) {
    return
  }

  sheetSettingsInitialValue.value = {
    ...sheetViewSettings.value,
    pagination: { ...sheetViewSettings.value.pagination },
  }
  sheetSettingsColumnFilterDraft.value = createColumnFilterEnabledDraft()
}

function closeSheetSettings() {
  sheetSettingsInitialValue.value = null
}

async function applySheetSettings(draft: SheetViewSettings) {
  if (!ensureCanEditConfig()) {
    closeSheetSettings()
    return
  }

  const nextSettings = normalizeSheetViewSettings(draft, columnHeaders.value.length)
  const nextColumnConfigs = buildColumnConfigsWithFilterDraft(
    columnConfigs.value,
    columnHeaders.value,
    sheetSettingsColumnFilterDraft.value,
  )
  const currentColumnConfigs = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
  const columnFiltersChanged = JSON.stringify(nextColumnConfigs) !== JSON.stringify(currentColumnConfigs)
  closeSheetSettings()

  if (areSheetViewSettingsEqual(sheetViewSettings.value, nextSettings) && !columnFiltersChanged) {
    return
  }

  const previousSettings = {
    ...sheetViewSettings.value,
    pagination: { ...sheetViewSettings.value.pagination },
  }
  const previousColumnConfigs = columnConfigs.value
  const previousRows = rows.value
  const previousCellMeta = cellMeta.value
  const previousColumnEntityIds = columnEntityIds.value
  const previousHeaderRowEntityIds = headerRowEntityIds.value
  const previousDataRowEntityIds = dataRowEntityIds.value
  const previousEntityCells = entityCells.value
  const previousMergedCells = mergedCells.value
  const previousSheetHeaderPrefixRows = sheetHeaderPrefixRows.value
  const undoEntry = createLocalUndoEntry()

  const paginationChanged = (
    sheetViewSettings.value.pagination.enabled !== nextSettings.pagination.enabled
    || sheetViewSettings.value.pagination.page_size !== nextSettings.pagination.page_size
  )
  const previousHeaderRowCount = sheetHeaderRowCount.value
  const willHaveColumnNoteEntityRow = shouldHaveColumnNoteEntityRowForSettings(nextSettings)
  const nextHeaderRowCount = getSheetHeaderRowCountForSettings(nextSettings)
  const nextRows = remapRowsFormulaReferencesForHeaderRowCountChange(
    rows.value,
    previousHeaderRowCount,
    nextHeaderRowCount,
  )

  if (nextRows !== rows.value) {
    rows.value = nextRows
  }
  remapDocumentAnchorsForHeaderRowCountChange(previousHeaderRowCount, nextHeaderRowCount)
  if (willHaveColumnNoteEntityRow && !hasMaterializedColumnNoteRow.value) {
    materializeColumnNotePrefixRow()
  }
  sheetViewSettings.value = nextSettings
  if (columnFiltersChanged) {
    columnConfigs.value = nextColumnConfigs
  }
  refreshGridStructure()
  await refreshComputedRowHeights()
  await updateSheetViewportHeight()

  if (paginationChanged) {
    try {
      const saved = await saveDocumentSnapshot(buildCurrentDocument())
      if (saved) {
        sheetTitle.value = saved.title || sheetTitle.value
        sheetVersion.value = Number(saved.version || 1)
        emitSheetSync(saved)
        clearDraftStorage()
      }
    } catch (error) {
      console.warn('Failed to save sheet settings', error)
      sheetViewSettings.value = previousSettings
      columnConfigs.value = previousColumnConfigs
      rows.value = previousRows
      cellMeta.value = previousCellMeta
      columnEntityIds.value = previousColumnEntityIds
      headerRowEntityIds.value = previousHeaderRowEntityIds
      dataRowEntityIds.value = previousDataRowEntityIds
      entityCells.value = previousEntityCells
      mergedCells.value = previousMergedCells
      sheetHeaderPrefixRows.value = previousSheetHeaderPrefixRows
      refreshGridStructure()
      await refreshComputedRowHeights()
      await updateSheetViewportHeight()
      ElMessage.error('设置表格保存失败')
      return
    }
    currentPage.value = 1
    pageSize.value = nextSettings.pagination.page_size
    await restoreInitialDocument({ reason: 'pagination-settings-change' })
    pushLocalUndoEntry(undoEntry)
    void updateSheetViewportHeight()
    return
  }

  pushLocalUndoEntry(undoEntry)
  scheduleRemoteSave()
}

function loadSheetDocument(document: SheetDocument, sourceDocument?: unknown) {
  const traceDetail = {
    sourceDocument: sourceDocument != null,
    sourceRows: document.rows.length,
    sourceGridRows: document.grid_rows?.length ?? 0,
    sourceColumns: document.columns.length,
    sourceMergedCells: document.merged_cells?.length ?? 0,
  }
  const trace = startSheetPerfTrace('sheet.loadDocument', {
    detail: traceDetail,
  })
  clearEditingColumnState()
  clearFormulaBarSelection()
  clearColumnMarkerSelection()
  clearRowMarkerSelectionAnchor()
  clearSheetHeaderSelection()
  hasContextMenuFallbackSelection.value = false
  closeColumnNotePopover()
  closeColumnFilterPopover()
  columnSettingsDialogVisible.value = false
  columnSettingsColumnIndex.value = null
  columnSettingsSelectionBounds.value = null
  closeCellLinkDialog()
  closeCellStyleDialog()
  cancelRichTextContentEditor()
  const normalizedHeaders = normalizeHeaders(document.columns)
  loadedDocumentDataRowCount.value = document.rows.length
  const initialRows = document.rows.length
    ? document.rows.map((row) => normalizeRow(row, normalizedHeaders))
    : [createEmptyRow(normalizedHeaders.length)]
  trace?.mark('normalize-rows')

  suppressNextFormulaDisplayStructureWatcher = true
  columnHeaders.value = normalizedHeaders
  headerGroups.value = normalizeHeaderGroups(document.header_groups, normalizedHeaders.length)
  columnConfigs.value = normalizeColumnConfigs(document.column_configs, normalizedHeaders)
  sheetDefinedNames.value = normalizeDefinedNameItems(document.defined_names, 'worksheet')
  const documentHeaderRowFallback = normalizeHeaderGroups(document.header_groups, normalizedHeaders.length).length + 1
  const dataStartRow = normalizeNonNegativeInt(document.data_start_row, documentHeaderRowFallback)
  const fieldRowIndex = normalizeNonNegativeInt(document.field_row_index, Math.max(0, dataStartRow - 1))
  sheetHeaderPrefixRows.value = Array.isArray(document.grid_rows)
    ? document.grid_rows
      .slice(0, dataStartRow)
      .map((row) => normalizeRow(row, normalizedHeaders))
    : []
  columnConfigs.value = mergeGridNoteRowIntoColumnConfigs(
    columnConfigs.value,
    Array.isArray(document.grid_rows) ? document.grid_rows.map((row) => normalizeRow(row, normalizedHeaders)) : [],
    normalizedHeaders,
    fieldRowIndex,
    dataStartRow,
    { overwrite: true },
  )
  syncColumnNotesFromHeaderPrefixRows()
  trace?.mark('normalize-headers')
  const normalizedMergedCells = normalizeMergedCells(
    document.merged_cells,
    Math.max(document.grid_rows?.length ?? 0, sheetHeaderRowCount.value + initialRows.length, getMergedCellsSourceRowCount(document.merged_cells)),
    normalizedHeaders.length,
  )
  mergedCells.value = normalizedMergedCells
  const repairedRows = repairCoveredMergedCellValuesInDataRows(
    initialRows,
    normalizedMergedCells,
    normalizedHeaders,
    dataStartRow,
  )
  const normalizedRows = repairedRows.length ? repairedRows : [createEmptyRow(normalizedHeaders.length)]
  trace?.mark('normalize-merge-cells')
  const cachedCellMeta = normalizedDocumentCellMetaCache.get(document)
  cellMeta.value = cachedCellMeta
    ?? finalizeNormalizedSheetCellMeta(
      mergeSourceDocumentInlineLinksIntoCellMeta(
        normalizeCellMetaMap(document.cell_meta, normalizedHeaders.length),
        sourceDocument ?? document,
        dataStartRow,
        normalizedHeaders,
      ),
      Array.isArray(document.grid_rows)
        ? document.grid_rows.map((row) => normalizeRow(row, normalizedHeaders))
        : [
          normalizedHeaders,
          ...document.rows.map((row) => normalizeRow(row, normalizedHeaders)),
        ],
      normalizedHeaders,
      dataStartRow,
    )
  trace?.mark('cell-meta')
  sheetViewSettings.value = normalizeSheetViewSettings(
    document.view_settings,
    normalizedHeaders.length,
    getDefaultSheetHeightMode(),
  )
  pageSize.value = sheetViewSettings.value.pagination.page_size
  const cachedFormulaDisplayState = normalizedDocumentFormulaDisplayCache.get(document)
  const formulaDisplayCacheReusable = shouldReuseCachedFormulaDisplayState(
    cachedFormulaDisplayState,
    normalizedHeaders,
    normalizedRows,
  )
  const formulaDisplayForWidths = formulaDisplayCacheReusable
    ? cachedFormulaDisplayState
    ?? buildFormulaDisplayStateForRows(normalizedHeaders, normalizedRows, columnConfigs.value, { perfSource: 'loadSheetDocument-cache-miss' })
    : buildFormulaDisplayStateForRows(normalizedHeaders, normalizedRows, columnConfigs.value, { perfSource: 'loadSheetDocument' })
  columnWidths.value = document.column_widths?.length
    ? document.column_widths.slice(0, normalizedHeaders.length)
    : normalizedHeaders.map((_, index) => getAutoColumnWidth(
      index,
      normalizedHeaders,
      normalizedRows,
      columnConfigs.value,
      formulaDisplayForWidths,
  ))
  trace?.mark('column-widths')
  rows.value = normalizedRows
  initializeSheetEntitiesFromDocument(
    document,
    normalizedHeaders,
    sheetHeaderRowCount.value,
    columnHeaderLevel.value,
    normalizedRows,
    cellMeta.value,
  )
  formulaDisplayState.value = formulaDisplayForWidths
  trace?.mark('entities-formulas')
  trace?.mark(getHotInstance() ? 'hot-deferred-to-vue' : 'hot-not-mounted')
  trace?.finish({
    detail: {
      ...traceDetail,
      rows: rows.value.length,
      columns: columnHeaders.value.length,
      gridRows: sheetHotGridRows.value.length,
      gridColumns: sheetHotGridRows.value[0]?.length ?? 0,
      mergedCells: mergedCells.value.length,
      hotApplied: false,
      hotDeferredToVue: !!getHotInstance(),
      formulaDisplayCacheHit: formulaDisplayCacheReusable,
      cellMetaCacheHit: !!cachedCellMeta,
    },
  })
}

function clearSaveTimer() {
  if (saveTimer) {
    clearTimeout(saveTimer)
    saveTimer = null
  }
}

function clearSheetFilterReloadTimer() {
  if (sheetFilterReloadTimer) {
    clearTimeout(sheetFilterReloadTimer)
    sheetFilterReloadTimer = null
  }
}

function resetSheetFilterReloadState() {
  clearSheetFilterReloadTimer()
  pendingSheetFilterReloadKey = ''
  activeSheetFilterReloadKey = ''
  completedSheetFilterReloadKey = ''
  failedSheetFilterReloadKey = ''
}


function addPendingDeletedPageRowIndexes(indexes: number[]) {
  if (!indexes.length) {
    return
  }
  pendingDeletedPageRowIndexes.value = normalizePaginationDeletedRowIndexes([
    ...pendingDeletedPageRowIndexes.value,
    ...indexes,
  ]) ?? []
}

function removePendingDeletedPageRowIndexes(indexes: number[]) {
  if (!indexes.length || !pendingDeletedPageRowIndexes.value.length) {
    return
  }
  const removed = new Set(indexes)
  pendingDeletedPageRowIndexes.value = pendingDeletedPageRowIndexes.value.filter((index) => !removed.has(index))
}

function applyPaginationState(pagination?: NoteSheetPaginationState | null) {
  if (!pagination) {
    currentPage.value = 1
    pageCount.value = 1
    totalRowCount.value = trimTrailingBlankRows(rows.value.map((row) => normalizeRow(row, columnHeaders.value))).length
    unfilteredTotalRowCount.value = totalRowCount.value
    pageRowOffset.value = 0
    pageLoadedRowCount.value = totalRowCount.value
    pageRowIndexes.value = null
    return
  }

  currentPage.value = normalizePositivePageNumber(pagination.page, currentPage.value)
  pageSize.value = normalizePositivePageNumber(pagination.page_size, pageSize.value)
  pageCount.value = normalizePositivePageNumber(pagination.page_count, 1)
  totalRowCount.value = normalizeNonNegativeInt(pagination.total_rows)
  unfilteredTotalRowCount.value = Math.max(
    totalRowCount.value,
    normalizeNonNegativeInt(pagination.unfiltered_total_rows),
  )
  pageRowOffset.value = normalizeNonNegativeInt(pagination.row_offset)
  pageLoadedRowCount.value = normalizeNonNegativeInt(pagination.loaded_row_count)
  pageRowIndexes.value = normalizePaginationRowIndexes(pagination.row_indexes)
}

function shouldUsePagedPatchForSave() {
  return pageRowIndexes.value !== null || pageLoadedRowCount.value < totalRowCount.value
}

function buildUpdatePagePatch() {
  if (!shouldUsePagedPatchForSave()) {
    return undefined
  }

  const rowIndexes = pageRowIndexes.value !== null && pageRowIndexes.value.length === rows.value.length
    ? [...pageRowIndexes.value]
    : undefined
  const deletedRowIndexes = pendingDeletedPageRowIndexes.value.length
    ? [...pendingDeletedPageRowIndexes.value]
    : undefined

  return {
    page: currentPage.value,
    page_size: pageSize.value,
    row_offset: pageRowOffset.value,
    loaded_row_count: pageLoadedRowCount.value,
    row_indexes: rowIndexes,
    deleted_row_indexes: deletedRowIndexes,
  }
}

async function saveDocumentSnapshot(document: SheetDocument, pagePatch = buildUpdatePagePatch()) {
  if (props.sheetId == null || !canPersistSheet.value) {
    return null
  }

  return updateNoteSheet(props.sheetId, {
    ...(canEditConfig.value ? { title: sheetTitle.value.trim() || '未命名表格' } : {}),
    document_json: document,
    base_version: Number(sheetVersion.value || 1),
    page_patch: pagePatch,
  }, {
    workbookId: props.workbookId,
  })
}

function emitSheetSync(detail: NoteSheetDetail) {
  const workbookItems = detail.workbook_items ?? []
  sheetWorkbookItems.value = workbookItems
  emit('sheetSync', {
    id: detail.id,
    title: detail.title || '未命名表格',
    version: Number(detail.version || 1),
    updatedAt: Number(detail.updated_at || 0),
    parentWorkbookId: Number.isInteger(detail.parent_workbook_id) ? Number(detail.parent_workbook_id) : null,
    workbookItems,
  })
}

function buildClientPagedSheetDetail(detail: NoteSheetDetail): NoteSheetDetail {
  if (detail.pagination) {
    return detail
  }

  const fullDocument = normalizeSheetDocument(detail.document_json, {}, getDefaultSheetHeightMode())
  const settings = normalizeSheetViewSettings(fullDocument.view_settings, fullDocument.columns.length)
  if (!settings.pagination.enabled) {
    return detail
  }

  const pageSize = settings.pagination.page_size
  const allRows = fullDocument.rows.map((row) => normalizeRow(row, fullDocument.columns))
  const pageCount = Math.max(1, allRows.length ? Math.ceil(allRows.length / pageSize) : 1)
  const page = Math.min(Math.max(currentPage.value || 1, 1), pageCount)
  const rowOffset = Math.min((page - 1) * pageSize, allRows.length)
  const pageRows = allRows.slice(rowOffset, rowOffset + pageSize)
  const dataStartRow = normalizeNonNegativeInt(fullDocument.data_start_row, 0)
  const headerRows = Array.isArray(fullDocument.grid_rows)
    ? fullDocument.grid_rows.slice(0, dataStartRow).map((row) => normalizeRow(row, fullDocument.columns))
    : []
  const pageDocument: SheetDocument = {
    ...fullDocument,
    rows: pageRows,
    grid_rows: [...headerRows, ...pageRows],
  }

  return {
    ...detail,
    document_json: pageDocument as unknown as Record<string, unknown>,
    pagination: {
      page,
      page_size: pageSize,
      total_rows: allRows.length,
      page_count: pageCount,
      row_offset: rowOffset,
      loaded_row_count: pageRows.length,
    },
  }
}

function applyRemoteSheetDetail(
  detail: NoteSheetDetail,
  options?: { applyInitialWorkspaceView?: boolean },
) {
  const effectiveDetail = buildClientPagedSheetDetail(detail)
  const effectiveDocument = normalizeSheetDocument(effectiveDetail.document_json, {}, getDefaultSheetHeightMode())
  suppressPersistence = true
  try {
    remoteAccessCapabilities.value = effectiveDetail.access?.capabilities ?? null
    sheetTitle.value = effectiveDetail.title || '未命名表格'
    sheetVersion.value = Number(effectiveDetail.version || 1)
    sheetRemoteConflictActive = false
    applyPaginationState(effectiveDetail.pagination)
    pendingDeletedPageRowIndexes.value = []
    emitSheetSync(effectiveDetail)
    beginSheetCoreRenderPhase()
    loadSheetDocument(
      effectiveDocument,
      effectiveDetail.document_json,
    )
    markSheetContentReadyForHotMount()
    loadedSheetContentIdentity = getSheetContentIdentity(effectiveDetail.id, props.workbookId ?? null)
    cacheRemoteSheetDetail(effectiveDetail, {
      workbookId: props.workbookId ?? null,
      document: effectiveDocument,
      sourceDocument: effectiveDetail.document_json,
    })
    scheduleSheetRenderEnhancement()
    suppressReadOnlyActionWarningsForSheetRender()
    restoreStudentLookupSelectionFromLocalStorage()
    restoreSheetWorkspaceViewFromLocalStorage({
      applyInitialWorkspaceView: options?.applyInitialWorkspaceView === true,
    })
    void prepareSheetHotViewportBeforeMount('remote-detail')
    changeSerial = 0
    lastQueuedSerial = 0
    savedChangeSerial = 0
    resetLocalUndoHistory()
    invalidateColumnFilterGlobalOptionsCache()
    clearDraftStorage()
    void refreshAttendanceCourseScriptStatuses()
  } finally {
    suppressPersistence = false
  }
}

function applyInlineSheetDocument() {
  sheetLoadSettled.value = true
  if (!props.inlineDocument) {
    suppressPersistence = true
    resetWorkspaceState()
    markSheetContentNotReady()
    suppressPersistence = false
    return
  }

  suppressPersistence = true
  try {
    remoteAccessCapabilities.value = INLINE_READONLY_ACCESS_CAPABILITIES
    workbookDefinedNames.value = []
    definedNameWorksheetScopes.value = []
    sheetTitle.value = props.inlineTitle || '未命名表格'
    sheetVersion.value = 0
    beginSheetCoreRenderPhase()
    loadSheetDocument(
      normalizeSheetDocument(props.inlineDocument, {}, getDefaultSheetHeightMode()),
      props.inlineDocument,
    )
    applyPaginationState(null)
    pendingDeletedPageRowIndexes.value = []
    markSheetContentReadyForHotMount()
    loadedSheetContentIdentity = ''
    resetHotInitialGridRowsLoaded()
    scheduleSheetRenderEnhancement()
    suppressReadOnlyActionWarningsForSheetRender()
    restoreStudentLookupSelectionFromLocalStorage()
    restoreSheetWorkspaceViewFromLocalStorage()
    void prepareSheetHotViewportBeforeMount('inline-document')
    changeSerial = 0
    lastQueuedSerial = 0
    savedChangeSerial = 0
    resetLocalUndoHistory()
    invalidateColumnFilterGlobalOptionsCache()
    clearSaveTimer()
    void refreshAttendanceCourseScriptStatuses()
  } finally {
    suppressPersistence = false
  }
}

function findHeaderIndex(headers: string[], target: string) {
  return headers.findIndex((header) => normalizeCellValue(header).trim() === target)
}

function applyRegistrationRunSheetColumns(detail: NoteSheetDetail, headersToSync: string[]) {
  const remoteDocument = normalizeSheetDocument(detail.document_json, {}, getDefaultSheetHeightMode())
  const remoteColumns = normalizeHeaders(remoteDocument.columns)
  const columnPairs = headersToSync
    .map((header) => ({
      current: findHeaderIndex(columnHeaders.value, header),
      remote: findHeaderIndex(remoteColumns, header),
    }))
    .filter((pair) => pair.current >= 0 && pair.remote >= 0)

  if (!columnPairs.length) {
    applyRemoteSheetDetail(detail)
    return
  }

  const remoteRows = remoteDocument.rows.map((row) => normalizeRow(row, remoteColumns))
  const currentRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
  const currentBaseOffset = effectivePaginationEnabled.value ? pageRowOffset.value : 0
  const remoteBaseOffset = detail.pagination?.row_offset ?? 0
  const remoteIsPaged = !!detail.pagination
  let changed = false

  for (let rowIndex = 0; rowIndex < currentRows.length; rowIndex += 1) {
    const remoteRowIndex = remoteIsPaged
      ? rowIndex + currentBaseOffset - remoteBaseOffset
      : rowIndex + currentBaseOffset
    const remoteRow = remoteRows[remoteRowIndex]
    if (!remoteRow) {
      continue
    }

    for (const pair of columnPairs) {
      const nextValue = remoteRow[pair.remote] ?? ''
      if (currentRows[rowIndex][pair.current] !== nextValue) {
        currentRows[rowIndex][pair.current] = nextValue
        changed = true
      }
    }
  }

  suppressPersistence = true
  try {
    remoteAccessCapabilities.value = detail.access?.capabilities ?? remoteAccessCapabilities.value
    sheetTitle.value = detail.title || sheetTitle.value
    sheetVersion.value = Number(detail.version || sheetVersion.value || 1)
    invalidateColumnFilterGlobalOptionsCache()
    emitSheetSync(detail)
    if (changed) {
      rows.value = currentRows
      refreshFormulaDisplayState()
      refreshGridStructure()
      void refreshComputedRowHeights()
    }
    sheetContentReady.value = true
  } finally {
    suppressPersistence = false
  }
}

function applyRegistrationActionRunSheetDetail(status: NoteSheetRegistrationMatchRunResponse) {
  if (!status.sheet) {
    return
  }
  if (status.action === SHEET_CELL_ACTION_REGISTRATION_USER_MATCH) {
    applyRegistrationRunSheetColumns(status.sheet, REGISTRATION_USER_MATCH_HEADERS)
    return
  }
  if (status.action === SHEET_CELL_ACTION_REGISTRATION_ORDER_MATCH) {
    applyRegistrationRunSheetColumns(status.sheet, REGISTRATION_ORDER_MATCH_HEADERS)
    return
  }
  if (status.action === SHEET_CELL_ACTION_REGISTRATION_COMPOSITE_UPDATE) {
    applyRegistrationRunSheetColumns(status.sheet, [
      ...REGISTRATION_ORDER_MATCH_HEADERS,
      ...REGISTRATION_USER_MATCH_HEADERS,
    ])
    return
  }
  applyRemoteSheetDetail(status.sheet)
}

function applyClockinLinkDetectionRunSheetDetail(status: NoteSheetClockinLinkDetectionRunResponse) {
  if (status.sheet) {
    applyRemoteSheetDetail(status.sheet)
  }
}

async function flushRemoteSave() {
  const pendingCellPatches = cellPatchQueue
  await pendingCellPatches.catch(() => undefined)
  if (pendingCellPatches !== cellPatchQueue) {
    await flushRemoteSave()
    return
  }
  if (saveInFlight) {
    await saveInFlightPromise
    return
  }
  if (suppressPersistence || props.sheetId == null) {
    return
  }
  if (!canPersistSheet.value) {
    clearSaveTimer()
    clearDraftStorage()
    return
  }

  clearSaveTimer()
  saveInFlight = true
  const serial = lastQueuedSerial
  const run = (async () => {
    const document = buildCurrentDocument()
    const pagePatch = buildUpdatePagePatch()
    const savedDeletedRowIndexes = pagePatch?.deleted_row_indexes ? [...pagePatch.deleted_row_indexes] : []
    const savedRowIndexes = pageRowIndexes.value ? [...pageRowIndexes.value] : null
    const shouldRestoreSavedRowIndexes = (
      savedRowIndexes !== null
      && buildActiveSheetQueryFilters().active
      && savedRowIndexes.length === rows.value.length
    )
    const savedFilteredPageState = shouldRestoreSavedRowIndexes
      ? {
        pageCount: pageCount.value,
        totalRowCount: totalRowCount.value,
        unfilteredTotalRowCount: unfilteredTotalRowCount.value,
        pageRowOffset: pageRowOffset.value,
        pageLoadedRowCount: pageLoadedRowCount.value,
      }
      : null

    try {
      const saved = await saveDocumentSnapshot(document, pagePatch)
      if (!saved) {
        return
      }
      removePendingDeletedPageRowIndexes(savedDeletedRowIndexes)
      sheetTitle.value = saved.title || sheetTitle.value
      sheetVersion.value = Number(saved.version || 1)
      applyPaginationState(saved.pagination)
      if (shouldRestoreSavedRowIndexes && saved.pagination && !Array.isArray(saved.pagination.row_indexes)) {
        pageRowIndexes.value = savedRowIndexes
        if (savedFilteredPageState) {
          pageCount.value = savedFilteredPageState.pageCount
          totalRowCount.value = savedFilteredPageState.totalRowCount
          unfilteredTotalRowCount.value = savedFilteredPageState.unfilteredTotalRowCount
          pageRowOffset.value = savedFilteredPageState.pageRowOffset
          pageLoadedRowCount.value = savedFilteredPageState.pageLoadedRowCount
        }
      }
      emitSheetSync(saved)
      cacheRemoteSheetDetail(saved, {
        workbookId: props.workbookId ?? null,
      })
      savedChangeSerial = Math.max(savedChangeSerial, serial)
      sheetRemoteConflictActive = false

      if (serial === changeSerial) {
        clearDraftStorage()
      } else {
        persistDraftDocument(buildCurrentDocument())
      }
    } catch (error) {
      if (getNoteSheetApiErrorStatus(error) === 409) {
        sheetRemoteConflictActive = true
        persistDraftDocument(document)
        invalidateSheetDocumentCache(props.sheetId, props.workbookId ?? null)
        ElMessage.warning('工作表数据已由其他页面或系统任务更新，已保留本地草稿，请刷新后合并')
        return
      }
      console.warn('Failed to save note sheet', error)
      persistDraftDocument(document)
    } finally {
      saveInFlight = false
      if (!sheetRemoteConflictActive && lastQueuedSerial > serial) {
        void flushRemoteSave()
      }
    }
  })()
  saveInFlightPromise = run
  try {
    await run
  } finally {
    if (saveInFlightPromise === run) {
      saveInFlightPromise = null
    }
  }
}

function scheduleRemoteSave(delayMs = REMOTE_SAVE_DEBOUNCE_MS) {
  if (suppressPersistence || props.sheetId == null) {
    return
  }
  if (!canPersistSheet.value) {
    clearSaveTimer()
    clearDraftStorage()
    return
  }

  persistDraftDocument(buildCurrentDocument())
  changeSerial += 1
  lastQueuedSerial = changeSerial
  invalidateColumnFilterGlobalOptionsCache()
  if (sheetRemoteConflictActive) {
    clearSaveTimer()
    return
  }
  clearSaveTimer()
  saveTimer = setTimeout(() => {
    void flushRemoteSave()
  }, Math.max(0, delayMs))
}

function normalizeSortText(value: unknown) {
  return normalizeCellValue(value).trim()
}

function parseSortNumber(value: unknown) {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value
  }
  const text = normalizeSortText(value)
  if (!text) {
    return null
  }
  const numeric = Number(text.replace(/,/g, ''))
  return Number.isFinite(numeric) ? numeric : null
}

function compareLocalSortValues(left: unknown, right: unknown) {
  const leftText = normalizeSortText(left)
  const rightText = normalizeSortText(right)
  if (!leftText && !rightText) {
    return 0
  }
  if (!leftText) {
    return 1
  }
  if (!rightText) {
    return -1
  }

  const leftNumber = parseSortNumber(left)
  const rightNumber = parseSortNumber(right)
  if (leftNumber != null && rightNumber != null) {
    return leftNumber - rightNumber
  }

  return leftText.localeCompare(rightText, 'zh-Hans-CN', {
    numeric: true,
    sensitivity: 'base',
  })
}

function sortColumnLocally(columnIndex: number, direction: SortDirection) {
  const undoEntry = createLocalUndoEntry()
  const decoratedRows = rows.value.map((row, rowIndex) => ({
    row: normalizeRow(row, columnHeaders.value),
    rowIndex,
    value: getCellSemanticValue(rowIndex, columnIndex, row[columnIndex]),
  }))
  const directionFactor = direction === 'asc' ? 1 : -1
  decoratedRows.sort((left, right) => {
    const compared = compareLocalSortValues(left.value, right.value)
    return compared === 0
      ? left.rowIndex - right.rowIndex
      : compared * directionFactor
  })

  const rowIndexMap = new Map<number, number>()
  decoratedRows.forEach((item, nextIndex) => {
    rowIndexMap.set(item.rowIndex, nextIndex)
  })
  rows.value = decoratedRows.map((item) => item.row)
  dataRowEntityIds.value = decoratedRows.map((item) => dataRowEntityIds.value[item.rowIndex] ?? createSheetEntityId('row_sort'))
  remapVisiblePageCellMetaRows(rowIndexMap)

  const hot = getHotInstance()
  if (hot) {
    loadCurrentHotGridRows(hot)
    renderHotWithReason(hot, 'sort-rows')
  }
  syncRowsFromGrid()
  refreshFormulaDisplayState()
  syncFormulaBarDraftFromSelectedCell()
  void refreshComputedRowHeights()
  pushLocalUndoEntry(undoEntry)
}

async function sortColumn(columnIndex: number, direction: SortDirection) {
  if (props.sheetId == null) {
    return
  }

  if (!canEditData.value) {
    if (!canUseLocalView.value) {
      warnReadOnlyAction()
      return
    }
    sortColumnLocally(columnIndex, direction)
    return
  }

  const undoEntry = createLocalUndoEntry()
  workspaceLoading.value = true
  try {
    await flushRemoteSave()
    const detail = await sortNoteSheet(props.sheetId, {
      base_version: Number(sheetVersion.value || 1),
      column_index: columnIndex,
      direction,
    }, {
      workbookId: props.workbookId,
    })
    applyRemoteSheetDetail(detail)
    pushLocalUndoEntry(undoEntry)
    void updateSheetViewportHeight()
  } catch (error) {
    console.warn('Failed to sort note sheet', error)
    if (getNoteSheetApiErrorStatus(error) === 409) {
      sheetRemoteConflictActive = true
      ElMessage.warning('工作表数据已由其他页面或系统任务更新，已保留本地草稿，请刷新后合并')
    } else {
      ElMessage.error('排序失败')
    }
  } finally {
    workspaceLoading.value = false
  }
}

async function handleSelectedColumnSort(direction: SortDirection) {
  const columnIndex = getSingleSelectedColumnIndex()
  if (columnIndex == null) {
    return
  }

  await sortColumn(columnIndex, direction)
}

function getRegistrationUserIdColumnIndex() {
  return columnHeaders.value.findIndex((header) => normalizeCellValue(header).trim() === '用户ID')
}

function isLikelyRegistrationSheetForUserIdDetection() {
  const headers = new Set(columnHeaders.value.map((header) => normalizeCellValue(header).trim()).filter(Boolean))
  return (
    headers.has('用户ID')
    && headers.has('参考信息')
    && headers.has('姓名')
    && (headers.has('手机号') || headers.has('错误手机号'))
  )
}

function getSelectedRegistrationUserIdDetectionCell() {
  if (!isLikelyRegistrationSheetForUserIdDetection()) {
    return null
  }
  const cell = getSingleSelectedDataCell()
  const userIdColumnIndex = getRegistrationUserIdColumnIndex()
  if (!cell || userIdColumnIndex < 0 || cell.column !== userIdColumnIndex) {
    return null
  }
  return cell
}

function canDetectRegistrationUserIdFromSelection() {
  return !!getSelectedRegistrationUserIdDetectionCell()
}

async function handleDetectRegistrationUserIdFromSelection() {
  if (props.sheetId == null || workspaceLoading.value) {
    return
  }
  if (!ensureCanRunSheetActions()) {
    return
  }
  if (!ensureCanEditData()) {
    return
  }
  const cell = getSelectedRegistrationUserIdDetectionCell()
  if (!cell) {
    return
  }

  workspaceLoading.value = true
  try {
    const scrollPosition = captureSheetScrollPosition()
    await flushRemoteSave()
    const result = await detectNoteSheetRegistrationUserId(props.sheetId, {
      row_index: cell.documentRow,
      base_version: Number(sheetVersion.value || 1),
    }, {
      workbookId: props.workbookId,
    })
    applyRemoteSheetDetail(result.sheet)
    await updateSheetViewportHeight()
    restoreSheetScrollPosition(scrollPosition)
    if (result.applied) {
      ElMessage.success(result.message || '已检测并更新用户ID')
    } else if (result.status === 'review') {
      ElMessage.warning(result.message || '已写入参考信息，请人工确认')
    } else {
      ElMessage.info(result.message || '未自动更新用户ID')
    }
  } catch (error) {
    console.warn('Failed to detect registration user id', error)
    if (getNoteSheetApiErrorStatus(error) === 409) {
      sheetRemoteConflictActive = true
      ElMessage.warning('工作表数据已由其他页面或系统任务更新，已保留本地草稿，请刷新后合并')
    } else {
      ElMessage.error('检测用户ID失败')
    }
  } finally {
    workspaceLoading.value = false
  }
}

function getAttendanceCourseTypeColumnIndex() {
  return findColumnIndexByBinding(ATTENDANCE_FIELD_BINDINGS.courseType)
}

function getAttendanceOnlineSheetColumnIndex() {
  return findColumnIndexByBinding(ATTENDANCE_FIELD_BINDINGS.onlineSheet)
}

function getAttendanceLinkCountColumnIndex(fieldKey: AttendanceLinkCountFieldKey) {
  const binding = fieldKey === 'lesson_links'
    ? ATTENDANCE_FIELD_BINDINGS.lessonLinks
    : ATTENDANCE_FIELD_BINDINGS.clockinLinks
  return columnHeaders.value.findIndex((header) => normalizeCellValue(header).trim() === binding.header)
}

function isLikelyAttendanceVideoRevisionColumn(columnIndex: number) {
  const header = normalizeCellValue(columnHeaders.value[columnIndex] ?? '').trim()
  if (!header || ATTENDANCE_NON_VIDEO_HEADERS.has(header)) {
    return false
  }
  if (/^[A-Z]{1,3}$/.test(header)) {
    return false
  }
  if (/打卡|返款|订单|金额|完成视频数|评分|禅客|姓名|昵称|学号|分组|用户ID/.test(header)) {
    return false
  }
  if (/^\d{1,2}:\d{2}\s*[~～-]\s*\d{1,2}:\d{2}/.test(header)) {
    return true
  }
  if (/第\s*0*\d+\s*课|答疑|讲座/.test(header)) {
    return true
  }
  const currentRefundIndex = columnHeaders.value.findIndex((name) => normalizeCellValue(name).trim() === '当前应返款')
  return (
    currentRefundIndex >= 0
    && columnIndex > currentRefundIndex
    && /[\u4e00-\u9fff]/.test(header)
  )
}

function isLikelyTimedAttendanceVideoColumn(columnIndex: number) {
  const header = normalizeCellValue(columnHeaders.value[columnIndex] ?? '').trim()
  return (
    /^\d{1,2}:\d{2}\s*[~～-]\s*\d{1,2}:\d{2}/.test(header)
    || /第\s*0*\d+\s*课/.test(header)
  )
}

function getAttendanceVideoRevisionKindForColumn(columnIndex: number): 'timed' | 'challenge' | 'legacy' {
  const values = rows.value
    .slice(0, 80)
    .map((row) => normalizeCellValue(row?.[columnIndex] ?? '').trim())
    .filter(Boolean)
  if (values.some((value) => /^\d+\s*遍\s*\/\s*\d+(?:\.\d+)?%/.test(value))) {
    return 'challenge'
  }
  if (values.some((value) => value === '准时完成' || /^延\s*\d+\s*周完成$/.test(value))) {
    return 'legacy'
  }
  return isLikelyTimedAttendanceVideoColumn(columnIndex) ? 'timed' : 'legacy'
}

function getSelectedAttendanceVideoRevisionCells(): AttendanceVideoRevisionCell[] {
  const cells = getSelectedDataCells()
  if (!cells.length) {
    return []
  }
  if (cells.some((cell) => !isLikelyAttendanceVideoRevisionColumn(cell.column))) {
    return []
  }
  return cells.map((cell) => ({
    row_index: cell.documentRow,
    column_index: cell.column,
  }))
}

function getAttendanceVideoRevisionLabelsFromSelection() {
  const cells = getSelectedAttendanceVideoRevisionCells()
  if (!cells.length) {
    return []
  }
  const selectedKinds = new Set(cells.map((cell) => getAttendanceVideoRevisionKindForColumn(cell.column_index)))
  const allowed = new Set<string>()
  if (selectedKinds.has('timed')) {
    ATTENDANCE_TIMED_VIDEO_REVISION_LABELS.forEach((label) => allowed.add(label))
  }
  if (selectedKinds.has('challenge')) {
    ATTENDANCE_CHALLENGE_VIDEO_REVISION_LABELS.forEach((label) => allowed.add(label))
  }
  if (selectedKinds.has('legacy')) {
    ATTENDANCE_LEGACY_VIDEO_REVISION_LABELS.forEach((label) => allowed.add(label))
  }
  return ATTENDANCE_VIDEO_REVISION_LABELS.filter((label) => allowed.has(label))
}

function canRunAttendanceVideoRevisionLabelFromSelection(label: string) {
  return getAttendanceVideoRevisionLabelsFromSelection().includes(label as typeof ATTENDANCE_VIDEO_REVISION_LABELS[number])
}

function canRunAttendanceVideoRevisionFromSelection() {
  return getAttendanceVideoRevisionLabelsFromSelection().length > 0
}

function isAttendanceVideoRevisionRunning() {
  return sheetCellActionRunning.value === SHEET_CELL_ACTION_ATTENDANCE_VIDEO_REVISION
}

async function handleAttendanceVideoRevisionFromSelection(revisionLabel: string) {
  if (props.sheetId == null || sheetCellActionRunning.value) {
    return
  }
  if (!ensureCanRunSheetActions()) {
    return
  }
  if (!ensureCanEditData()) {
    return
  }
  const cells = getSelectedAttendanceVideoRevisionCells()
  if (!cells.length) {
    return
  }

  const cellText = cells.length === 1 ? '当前视频数据' : `${cells.length} 个视频数据单元格`
  try {
    await ElMessageBox.confirm(
      `将把${cellText}强制修订为“${revisionLabel}”，并立即重算考勤表。`,
      '确认修订',
      {
        confirmButtonText: '确认修订',
        cancelButtonText: '取消',
        type: 'warning',
      },
    )
  } catch {
    return
  }

  sheetCellActionRunning.value = SHEET_CELL_ACTION_ATTENDANCE_VIDEO_REVISION
  try {
    const scrollPosition = captureSheetScrollPosition()
    commitPendingSheetGridEdit()
    await flushRemoteSave()
    const result = await applyAttendanceVideoRevision(props.sheetId, {
      base_version: Number(sheetVersion.value || 1),
      revision_label: revisionLabel,
      cells,
    }, {
      workbookId: props.workbookId,
    })
    applyRemoteSheetDetail(result.sheet)
    await updateSheetViewportHeight()
    restoreSheetScrollPosition(scrollPosition)
    ElMessage.success(`已修订 ${result.updated_count || cells.length} 个视频数据`)
  } catch (error) {
    console.warn('Failed to revise attendance video progress', error)
    if (getNoteSheetApiErrorStatus(error) === 409) {
      sheetRemoteConflictActive = true
      ElMessage.warning('工作表数据已由其他页面或系统任务更新，已保留本地草稿，请刷新后合并')
    } else {
      ElMessage.error(getSheetActionErrorMessage(error, '修订失败'))
    }
  } finally {
    sheetCellActionRunning.value = null
  }
}

async function refreshAttendanceCourseScriptStatuses() {
  if (
    props.sheetId == null
    || !isAttendanceSummarySheetPluginEnabled()
    || !canRunSheetActions.value
  ) {
    attendanceCourseScriptStatuses.value = {}
    return
  }

  try {
    const result = await fetchAttendanceCourseScriptStatuses(props.sheetId, {
      workbookId: props.workbookId,
    })
    const nextStatuses: Record<number, AttendanceCourseScriptStatusItem> = {}
    result.statuses.forEach((item) => {
      nextStatuses[item.row_index] = item
    })
    attendanceCourseScriptStatuses.value = nextStatuses
  } catch (error) {
    console.warn('Failed to fetch attendance course script statuses', error)
    attendanceCourseScriptStatuses.value = {}
  }
}

function getSelectedAttendanceCompletionCell() {
  if (!isAttendanceSummarySheetPluginEnabled()) {
    return null
  }
  const cell = getSingleSelectedDataCell()
  const completedColumnIndex = attendanceCompletedColumnIndex.value
  if (!cell || completedColumnIndex < 0 || cell.column !== completedColumnIndex) {
    return null
  }
  return cell
}

function canSetAttendanceCompletedFromSelection() {
  return !!getSelectedAttendanceCompletionCell()
}

async function handleSetAttendanceCompletedFromSelection() {
  if (props.sheetId == null || workspaceLoading.value) {
    return
  }
  if (!ensureCanRunSheetActions()) {
    return
  }

  const selectedCompletionCell = getSelectedAttendanceCompletionCell()
  if (!selectedCompletionCell) {
    return
  }

  workspaceLoading.value = true
  try {
    const scrollPosition = captureSheetScrollPosition()
    await flushRemoteSave()
    const result = await setAttendanceRowCompleted(props.sheetId, {
      base_version: Number(sheetVersion.value || 1),
      row_index: selectedCompletionCell.documentRow,
    }, {
      workbookId: props.workbookId,
    })
    applyRemoteSheetDetail(result.sheet)
    await updateSheetViewportHeight()
    restoreSheetScrollPosition(scrollPosition)
    ElMessage.success('已设置完结')
  } catch (error) {
    console.warn('Failed to set attendance row completed', error)
    if (getNoteSheetApiErrorStatus(error) === 409) {
      sheetRemoteConflictActive = true
      ElMessage.warning('工作表数据已由其他页面或系统任务更新，已保留本地草稿，请刷新后合并')
    } else {
      ElMessage.error('设置完结失败')
    }
  } finally {
    workspaceLoading.value = false
  }
}

function getSelectedAttendanceCourseTypeCell() {
  if (!isAttendanceSummarySheetPluginEnabled()) {
    return null
  }
  const cell = getSingleSelectedDataCell()
  const courseTypeColumnIndex = getAttendanceCourseTypeColumnIndex()
  if (!cell || courseTypeColumnIndex < 0 || cell.column !== courseTypeColumnIndex) {
    return null
  }

  const courseType = normalizeCellValue(rows.value[cell.row]?.[cell.column] ?? '').trim()
  if (!courseType) {
    return null
  }
  return { ...cell, courseType }
}

function canGenerateAttendanceCourseTemplateFromSelection() {
  return !!getSelectedAttendanceCourseTypeCell()
}

function getSelectedAttendanceOnlineSheetCell() {
  if (!isAttendanceSummarySheetPluginEnabled()) {
    return null
  }
  const cell = getSingleSelectedDataCell()
  const onlineSheetColumnIndex = getAttendanceOnlineSheetColumnIndex()
  if (!cell || onlineSheetColumnIndex < 0 || cell.column !== onlineSheetColumnIndex) {
    return null
  }

  const link = getCellLinkAt(sheetHeaderRowCount.value + cell.documentRow, cell.column)
  if (!link?.url) {
    return null
  }
  return { ...cell, link }
}

function canGenerateAttendanceCourseScriptFromSelection() {
  const selectedOnlineSheetCell = getSelectedAttendanceOnlineSheetCell()
  if (!selectedOnlineSheetCell) {
    return false
  }

  const status = attendanceCourseScriptStatuses.value[selectedOnlineSheetCell.documentRow]
  return !status || (!status.exists && status.can_generate !== false)
}

function canOrganizeAttendanceCourseScriptsFromColumn() {
  if (!isAttendanceSummarySheetPluginEnabled()) {
    return false
  }
  const onlineSheetColumnIndex = getAttendanceOnlineSheetColumnIndex()
  const selectedColumnIndex = getSingleSelectedColumnIndex()
  return onlineSheetColumnIndex >= 0 && selectedColumnIndex === onlineSheetColumnIndex
}

function canUpdateAttendanceLinkCountsFromColumn(fieldKey: AttendanceLinkCountFieldKey) {
  if (!isAttendanceSummarySheetPluginEnabled()) {
    return false
  }
  const linkCountColumnIndex = getAttendanceLinkCountColumnIndex(fieldKey)
  const selectedColumnIndex = getSingleSelectedColumnIndex()
  return linkCountColumnIndex >= 0 && selectedColumnIndex === linkCountColumnIndex
}

function getSelectedAttendanceLinkCountCell(fieldKey: AttendanceLinkCountFieldKey) {
  if (!isAttendanceSummarySheetPluginEnabled()) {
    return null
  }
  const linkCountColumnIndex = getAttendanceLinkCountColumnIndex(fieldKey)
  const cell = getSingleSelectedDataCell()
  if (!cell || linkCountColumnIndex < 0 || cell.column !== linkCountColumnIndex) {
    return null
  }
  return cell
}

function canUpdateAttendanceLinkCountsFromSelection(fieldKey: AttendanceLinkCountFieldKey) {
  return canUpdateAttendanceLinkCountsFromColumn(fieldKey) || !!getSelectedAttendanceLinkCountCell(fieldKey)
}

async function handleGenerateAttendanceCourseTemplateFromSelection() {
  if (props.sheetId == null || workspaceLoading.value) {
    return
  }
  if (!ensureCanRunSheetActions()) {
    return
  }

  const selectedCourseTypeCell = getSelectedAttendanceCourseTypeCell()
  if (!selectedCourseTypeCell) {
    return
  }

  workspaceLoading.value = true
  try {
    await flushRemoteSave()
    const result = await generateAttendanceCourseTemplate(props.sheetId, {
      base_version: Number(sheetVersion.value || 1),
      row_index: selectedCourseTypeCell.documentRow,
    }, {
      workbookId: props.workbookId,
    })
    applyRemoteSheetDetail(result.sheet)
    void updateSheetViewportHeight()

    if (result.generated.length > 0) {
      ElMessage.success(`已生成：${result.generated.map((item) => item.course_name || item.course_type).join('、')}`)
    } else if (result.skipped.every((item) => item.reason === '目标课程已存在')) {
      ElMessage.info('目标课程模板已存在，未重复生成')
    } else {
      const reasonText = result.skipped.map((item) => `${item.course_type}${item.reason ? `：${item.reason}` : ''}`).join('；')
      ElMessage.warning(reasonText || '没有生成新的课程模板')
    }
  } catch (error) {
    console.warn('Failed to generate attendance course template', error)
    if (getNoteSheetApiErrorStatus(error) === 409) {
      sheetRemoteConflictActive = true
      ElMessage.warning('工作表数据已由其他页面或系统任务更新，已保留本地草稿，请刷新后合并')
    } else {
      ElMessage.error('生成新课模板失败')
    }
  } finally {
    workspaceLoading.value = false
  }
}

async function handleGenerateAttendanceCourseScriptFromSelection() {
  if (props.sheetId == null || workspaceLoading.value) {
    return
  }
  if (!ensureCanRunSheetActions()) {
    return
  }

  const selectedOnlineSheetCell = getSelectedAttendanceOnlineSheetCell()
  if (!selectedOnlineSheetCell) {
    return
  }

  workspaceLoading.value = true
  try {
    await flushRemoteSave()
    const result = await generateAttendanceCourseScript(props.sheetId, {
      row_index: selectedOnlineSheetCell.documentRow,
    }, {
      workbookId: props.workbookId,
    })
    attendanceCourseScriptStatuses.value = {
      ...attendanceCourseScriptStatuses.value,
      [result.status.row_index]: result.status,
    }
    const targetName = result.status.target_filename || 'py脚本'
    const sourceName = result.source_filename ? `，模板：${result.source_filename}` : ''
    ElMessage.success(`已生成：${targetName}${sourceName}`)
  } catch (error) {
    console.warn('Failed to generate attendance course script', error)
    ElMessage.error('生成py脚本失败')
    void refreshAttendanceCourseScriptStatuses()
  } finally {
    workspaceLoading.value = false
  }
}

async function handleOrganizeAttendanceCourseScriptsFromColumn() {
  if (props.sheetId == null || workspaceLoading.value) {
    return
  }
  if (!ensureCanRunSheetActions()) {
    return
  }
  if (!canOrganizeAttendanceCourseScriptsFromColumn()) {
    return
  }

  workspaceLoading.value = true
  try {
    await flushRemoteSave()
    const result = await organizeAttendanceCourseScripts(props.sheetId, {
      workbookId: props.workbookId,
    })
    void refreshAttendanceCourseScriptStatuses()

    const movedCount = result.moved.length
    if (movedCount > 0) {
      ElMessage.success(`已整理 ${movedCount} 个py脚本`)
    } else {
      ElMessage.info('py脚本位置已是最新')
    }
  } catch (error) {
    console.warn('Failed to organize attendance course scripts', error)
    ElMessage.error('整理py脚本失败')
  } finally {
    workspaceLoading.value = false
  }
}

async function handleUpdateAttendanceLinkCountsFromSelection(fieldKey: AttendanceLinkCountFieldKey) {
  if (props.sheetId == null || workspaceLoading.value) {
    return
  }
  if (!ensureCanRunSheetActions()) {
    return
  }
  const selectedCell = getSelectedAttendanceLinkCountCell(fieldKey)
  if (!canUpdateAttendanceLinkCountsFromColumn(fieldKey) && !selectedCell) {
    return
  }

  workspaceLoading.value = true
  try {
    await flushRemoteSave()
    const result = await updateAttendanceLinkCounts(props.sheetId, {
      base_version: Number(sheetVersion.value || 1),
      field_key: fieldKey,
      row_index: selectedCell?.documentRow,
    }, {
      workbookId: props.workbookId,
    })
    applyRemoteSheetDetail(result.sheet)
    void updateSheetViewportHeight()

    const updatedCount = result.updated.length
    if (updatedCount > 0) {
      ElMessage.success(`已更新 ${updatedCount} 行`)
    } else {
      const reasonText = result.skipped.map((item) => item.reason).filter(Boolean).join('；')
      ElMessage.info(reasonText || '没有可更新的数据')
    }
  } catch (error) {
    console.warn('Failed to update attendance link counts', error)
    if (getNoteSheetApiErrorStatus(error) === 409) {
      sheetRemoteConflictActive = true
      ElMessage.warning('工作表数据已由其他页面或系统任务更新，已保留本地草稿，请刷新后合并')
    } else {
      ElMessage.error('更新数据失败')
    }
  } finally {
    workspaceLoading.value = false
  }
}

function resolveFetchPaginationPreference(localDraft: SheetDraftPayload | null) {
  void localDraft

  if (sheetVersion.value > 0) {
    return {
      paginate: sheetViewSettings.value.pagination.enabled,
      pageSize: sheetViewSettings.value.pagination.page_size,
    }
  }

  return null
}

function getActiveColumnFiltersForQuery() {
  const filters: Record<string, ColumnFilterState> = {}
  activeColumnFilterEntries.value.forEach((entry) => {
    filters[entry.header] = getColumnFilterState(entry.header)
  })
  return filters
}

function getActiveExternalRowFilterProgramsForQuery() {
  return [
    ...normalizedBaseExternalRowFilterPrograms.value,
    normalizedExternalRowFilterProgram.value,
  ]
    .filter((program) => isExternalRowFilterProgramActive(program))
    .map((program) => ({
      default: program.default,
      rules: program.rules.map((rule) => ({
        action: rule.action,
        matcher: {
          kind: rule.matcher.kind,
          field: rule.matcher.field,
          op: rule.matcher.op,
          value: rule.matcher.value,
          values: rule.matcher.values,
        },
      })),
    }))
}

function buildActiveSheetQueryFilters() {
  const columnFiltersForQuery = getActiveColumnFiltersForQuery()
  const rowFilterPrograms = getActiveExternalRowFilterProgramsForQuery()
  return {
    columnFilters: columnFiltersForQuery,
    rowFilterPrograms,
    active: Object.keys(columnFiltersForQuery).length > 0 || rowFilterPrograms.length > 0,
  }
}

function buildSheetFilterReloadKey(filters = buildActiveSheetQueryFilters()) {
  return JSON.stringify({
    sheetId: props.sheetId,
    workbookId: props.workbookId ?? null,
    pageSize: pageSize.value,
    filters,
  })
}

function isCurrentSheetFilterPaginationReady(filters = buildActiveSheetQueryFilters()) {
  return filters.active ? pageRowIndexes.value !== null : pageRowIndexes.value === null
}

function cloneJsonValue<T>(value: T): T {
  if (value === undefined) {
    return value
  }
  return JSON.parse(JSON.stringify(value)) as T
}

function getSheetContentIdentity(sheetId: number | null | undefined, workbookId: number | null | undefined) {
  return sheetId == null ? '' : `${workbookId ?? 'sheet'}:${sheetId}`
}

function buildSheetDocumentCacheQueryKey(options: {
  sheetId: number
  workbookId: number | null
  page?: number
  pageSize?: number
  paginate?: boolean
  includeWorkbookContext?: boolean
}) {
  return JSON.stringify({
    sheetId: options.sheetId,
    workbookId: options.workbookId,
    page: options.paginate ? (options.page ?? currentPage.value) : null,
    pageSize: options.paginate ? (options.pageSize ?? pageSize.value) : null,
    paginate: options.paginate === true,
    includeWorkbookContext: options.includeWorkbookContext === true,
    filters: buildActiveSheetQueryFilters(),
  })
}

function getSheetDocumentCacheEntry(queryKey: string, sheetId: number, workbookId: number | null) {
  const entry = sheetDocumentCache.get(queryKey)
  if (!entry || entry.sheetId !== sheetId || entry.workbookId !== workbookId) {
    return null
  }
  return entry
}

function getLatestSheetDocumentCacheEntry(sheetId: number, workbookId: number | null) {
  let latest: SheetDocumentCacheEntry | null = null
  for (const entry of sheetDocumentCache.values()) {
    if (entry.sheetId !== sheetId || entry.workbookId !== workbookId) {
      continue
    }
    if (!latest || entry.cachedAt > latest.cachedAt) {
      latest = entry
    }
  }
  return latest
}

function resolveFetchPaginationPreferenceFromCacheEntry(entry: SheetDocumentCacheEntry) {
  const settings = normalizeSheetViewSettings(entry.document.view_settings, entry.document.columns.length)
  return {
    paginate: settings.pagination.enabled,
    page: entry.pagination?.page,
    pageSize: settings.pagination.page_size,
  }
}

function invalidateSheetDocumentCache(sheetId?: number | null, workbookId?: number | null) {
  if (sheetId == null) {
    sheetDocumentCache.clear()
    return
  }
  for (const [key, entry] of sheetDocumentCache.entries()) {
    if (entry.sheetId === sheetId && (workbookId === undefined || entry.workbookId === workbookId)) {
      sheetDocumentCache.delete(key)
    }
  }
}

function cacheRemoteSheetDetail(
  detail: NoteSheetDetail,
  options: {
    queryKey?: string
    workbookId?: number | null
    document?: SheetDocument
    sourceDocument?: unknown
  } = {},
) {
  const sheetId = Number(detail.id)
  if (!Number.isInteger(sheetId)) {
    return
  }
  const workbookId = options.workbookId ?? props.workbookId ?? null
  const queryKey = options.queryKey ?? buildSheetDocumentCacheQueryKey({
    sheetId,
    workbookId,
    page: detail.pagination?.page,
    pageSize: detail.pagination?.page_size,
    paginate: !!detail.pagination,
    includeWorkbookContext: workbookId == null,
  })
  const normalizedDocument = options.document
    ? cloneSheetDocumentSnapshot(options.document)
    : normalizeSheetDocument(detail.document_json, {}, getDefaultSheetHeightMode())
  sheetDocumentCache.set(queryKey, {
    workbookId,
    sheetId,
    queryKey,
    version: Number(detail.version || 1),
    updatedAt: Number(detail.updated_at || 0),
    cachedAt: Date.now(),
    title: detail.title || '未命名表格',
    document: cloneSheetDocumentSnapshot(normalizedDocument),
    sourceDocument: cloneJsonValue(options.sourceDocument ?? detail.document_json ?? normalizedDocument),
    pagination: detail.pagination ? cloneJsonValue(detail.pagination) : null,
    accessCapabilities: detail.access?.capabilities ? cloneJsonValue(detail.access.capabilities) : null,
    parentWorkbookId: Number.isInteger(detail.parent_workbook_id) ? Number(detail.parent_workbook_id) : null,
    workbookItems: cloneJsonValue(detail.workbook_items ?? []),
  })
}

function scheduleRemoteSheetDetailCacheAfterSheetLoad(
  detail: NoteSheetDetail,
  options: {
    queryKey?: string
    workbookId?: number | null
    document?: SheetDocument
    sourceDocument?: unknown
  },
  isCurrent?: () => boolean,
) {
  const runCache = () => {
    if (isCurrent && !isCurrent()) {
      return
    }
    const cacheTrace = startSheetPerfTrace('sheet.cacheRemoteDetail', {
      detail: {
        sheetId: Number(detail.id),
        workbookId: options.workbookId ?? props.workbookId ?? null,
      },
    })
    try {
      cacheRemoteSheetDetail(detail, options)
      cacheTrace?.finish({
        detail: {
          stale: false,
        },
      })
    } catch (error) {
      cacheTrace?.finish({
        detail: {
          stale: !!isCurrent && !isCurrent(),
          error: error instanceof Error ? error.message : String(error),
        },
      })
      console.warn('Failed to cache sheet detail after load:', error)
    }
  }

  if (typeof window === 'undefined') {
    runCache()
    return
  }
  window.requestAnimationFrame(() => {
    window.requestAnimationFrame(() => {
      window.setTimeout(runCache, 0)
    })
  })
}

function applySheetDocumentCacheEntry(entry: SheetDocumentCacheEntry) {
  suppressPersistence = true
  try {
    remoteAccessCapabilities.value = entry.accessCapabilities ?? null
    sheetTitle.value = entry.title || '未命名表格'
    sheetVersion.value = Number(entry.version || 1)
    applyPaginationState(entry.pagination)
    pendingDeletedPageRowIndexes.value = []
    sheetWorkbookItems.value = cloneJsonValue(entry.workbookItems)
    beginSheetCoreRenderPhase()
    loadSheetDocument(
      cloneSheetDocumentSnapshot(entry.document),
      cloneJsonValue(entry.sourceDocument),
    )
    markSheetContentReadyForHotMount()
    sheetLoadSettled.value = false
    loadedSheetContentIdentity = getSheetContentIdentity(entry.sheetId, entry.workbookId)
    void prepareSheetHotViewportBeforeMount('cache-entry')
    scheduleSheetRenderEnhancement()
    resetLocalUndoHistory()
    invalidateColumnFilterGlobalOptionsCache()
  } finally {
    suppressPersistence = false
  }
}

async function fetchNoteSheetForCurrentView(
  options?: {
    page?: number
    pageSize?: number
    paginate?: boolean
    workbookId?: number | null
    includeWorkbookContext?: boolean
  },
) {
  if (props.sheetId == null) {
    return null
  }

  const activeFilters = buildActiveSheetQueryFilters()
  if (activeFilters.active) {
    return queryNoteSheet(props.sheetId, {
      page: options?.page ?? currentPage.value,
      page_size: options?.pageSize ?? pageSize.value,
      paginate: options?.paginate,
      column_filters: activeFilters.columnFilters,
      row_filter_programs: activeFilters.rowFilterPrograms,
    }, {
      workbookId: options.workbookId,
      includeWorkbookContext: options.includeWorkbookContext,
    })
  }

  let legacyAccessError: unknown = null
  if (props.independentAttendance) {
    const { fetchIndependentAttendanceSheetDocumentById } = await loadAttendanceApi()
    return fetchIndependentAttendanceSheetDocumentById(props.sheetId, {
      workbookId: options?.workbookId ?? props.workbookId,
    })
  }
  try {
    const detail = await fetchNoteSheet(props.sheetId, options)
    if (detail) {
      return detail
    }
  } catch (error) {
    if (getNoteSheetApiErrorStatus(error) !== 403) {
      throw error
    }
    // Independent attendance ids can collide with another global CodeYun
    // resource id.  In that case the legacy sheet shell rejects the request
    // before it can report 404, so probe the attendance-owned read model.
    legacyAccessError = error
  }

  const { fetchIndependentAttendanceSheetDocumentById } = await loadAttendanceApi()
  const independentDetail = await fetchIndependentAttendanceSheetDocumentById(props.sheetId, {
    workbookId: options?.workbookId ?? props.workbookId,
  })
  if (independentDetail) {
    return independentDetail
  }
  if (legacyAccessError) {
    throw legacyAccessError
  }
  return null
}

function getUsableInitialSheetDetail(detail: NoteSheetDetail | null | undefined) {
  return detail && props.sheetId != null && detail.id === props.sheetId ? detail : null
}

function getUsableDefinedNamesContext(
  detail: NoteSheetDetail,
  requestSheetId: number,
  definedNamesWorkbookId: number | null,
) {
  const context = detail.defined_names_context
  if (!context || context.sheet_id !== requestSheetId) {
    return null
  }
  const contextWorkbookId = Number(context.workbook_id)
  if (
    definedNamesWorkbookId != null
    && Number.isInteger(contextWorkbookId)
    && contextWorkbookId !== definedNamesWorkbookId
  ) {
    return null
  }
  return context
}

function isCurrentRestoreInitialDocumentRequest(seq: number, sheetId: number, workbookId: number | null) {
  return (
    seq === restoreInitialDocumentSeq
    && props.sheetId === sheetId
    && (props.workbookId ?? null) === workbookId
  )
}

async function syncDefinedNamesForRestoreRequest(
  requestSeq: number,
  requestSheetId: number,
  requestWorkbookId: number | null,
  definedNamesWorkbookId: number | null,
) {
  try {
    const response = await fetchSheetDefinedNames(requestSheetId, { workbookId: definedNamesWorkbookId })
    if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
      return false
    }
    return syncDefinedNamesFromResponse(response)
  } catch (error) {
    if (getNoteSheetApiErrorStatus(error) !== 404) {
      console.warn('Failed to load note sheet defined names:', error)
    }
    if (isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
      const formulaContextChanged = workbookDefinedNames.value.length > 0
        || sheetDefinedNames.value.length > 0
      workbookDefinedNames.value = []
      sheetDefinedNames.value = []
      definedNameWorksheetScopes.value = []
      return formulaContextChanged
    }
  }
  return false
}

function scheduleDefinedNamesSyncAfterSheetLoad(
  requestSeq: number,
  requestSheetId: number,
  requestWorkbookId: number | null,
  definedNamesWorkbookId: number | null,
) {
  void syncDefinedNamesForRestoreRequest(
    requestSeq,
    requestSheetId,
    requestWorkbookId,
    definedNamesWorkbookId,
  ).then((formulaContextChanged) => {
    if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
      return
    }
    if (!formulaContextChanged) {
      return
    }
    refreshFormulaDisplayState()
    syncFormulaBarDraftFromSelectedCell(true)
    refreshAdaptiveFormulaColumnWidths()
    renderCurrentHotWithReason('deferred-defined-names-sync')
  })
}

function sheetDocumentHasFormulaExpressions(document: SheetDocument) {
  const headers = normalizeHeaders(document.columns)
  const rowGroups = [
    document.grid_rows,
    document.rows,
  ].filter((rows): rows is SheetStoredRow[] => Array.isArray(rows))

  return rowGroups.some((rows) => (
    rows.some((row) => sheetDocumentRowHasFormulaExpression(row, headers))
  ))
}

function sheetDocumentRowHasFormulaExpression(row: unknown, headers: string[]) {
  if (Array.isArray(row)) {
    return row.slice(0, headers.length).some((cell) => isFormulaExpression(normalizeCellValue(cell)))
  }
  if (row && typeof row === 'object') {
    const source = row as Record<string, unknown>
    return headers.some((header) => isFormulaExpression(normalizeCellValue(source[header])))
  }
  return false
}

function sheetDocumentSourceHasFormulaExpressions(source: unknown) {
  if (!source || typeof source !== 'object') {
    return false
  }
  const record = source as Record<string, unknown>
  const headers = normalizeHeaders(record.columns)
  const rowGroups = [
    record.grid_rows,
    record.rows,
  ].filter((rows): rows is unknown[] => Array.isArray(rows))

  return rowGroups.some((rows) => (
    rows.some((row) => sheetDocumentRowHasFormulaExpression(row, headers))
  ))
}

function scheduleFilteredPaginationReload() {
  if (props.sheetId == null || !paginationEnabled.value) {
    return
  }

  const filters = buildActiveSheetQueryFilters()
  if (!filters.active && pageRowIndexes.value === null) {
    return
  }
  const reloadKey = buildSheetFilterReloadKey(filters)
  if (
    reloadKey === pendingSheetFilterReloadKey
    || reloadKey === activeSheetFilterReloadKey
    || reloadKey === failedSheetFilterReloadKey
    || reloadKey === completedSheetFilterReloadKey
  ) {
    return
  }

  pendingSheetFilterReloadKey = reloadKey
  clearSheetFilterReloadTimer()
  sheetFilterReloadTimer = setTimeout(runScheduledSheetFilterReload, 80)
}

function runScheduledSheetFilterReload() {
  sheetFilterReloadTimer = null
  if (!pendingSheetFilterReloadKey) {
    return
  }
  if (!sheetContentReady.value || workspaceLoading.value) {
    sheetFilterReloadTimer = setTimeout(runScheduledSheetFilterReload, 80)
    return
  }

  const reloadKey = pendingSheetFilterReloadKey
  pendingSheetFilterReloadKey = ''
  const filters = buildActiveSheetQueryFilters()
  recordSheetPerfEvent('sheet.filterReload', {
    detail: {
      stage: 'run',
      reloadKey,
      completed: reloadKey === completedSheetFilterReloadKey,
      active: filters.active,
      columnFilterKeys: Object.keys(filters.columnFilters),
      rowFilterProgramCount: filters.rowFilterPrograms.length,
      sheetContentReady: sheetContentReady.value,
      workspaceLoading: workspaceLoading.value,
      pageRowIndexesReady: pageRowIndexes.value !== null,
    },
  })
  if (reloadKey === completedSheetFilterReloadKey) {
    return
  }
  if (!filters.active && pageRowIndexes.value === null) {
    return
  }
  activeSheetFilterReloadKey = reloadKey
  currentPage.value = 1
  void restoreInitialDocument({ preserveContent: true, reason: 'filtered-pagination-reload' }).then(() => {
    completedSheetFilterReloadKey = reloadKey
    if (failedSheetFilterReloadKey === reloadKey) {
      failedSheetFilterReloadKey = ''
    }
  }).catch((error) => {
    failedSheetFilterReloadKey = reloadKey
    console.warn('Failed to reload filtered sheet page', error)
  }).finally(() => {
    activeSheetFilterReloadKey = ''
    if (pendingSheetFilterReloadKey) {
      clearSheetFilterReloadTimer()
      sheetFilterReloadTimer = setTimeout(runScheduledSheetFilterReload, 80)
    }
    void updateSheetViewportHeight()
  })
}

async function restoreInitialDocument(options?: RestoreInitialDocumentOptions) {
  if (props.sheetId == null) {
    return
  }

  const requestSeq = ++restoreInitialDocumentSeq
  const requestSheetId = props.sheetId
  const requestWorkbookId = props.workbookId ?? null
  const includeWorkbookContext = requestWorkbookId == null
  const requestContentIdentity = getSheetContentIdentity(requestSheetId, requestWorkbookId)
  const restoreReason = options?.reason ?? 'direct'
  const alreadyRenderingRequestedSheet = loadedSheetContentIdentity === requestContentIdentity
  let localDraft = readDraftPayload()
  const initialCacheQueryKey = buildSheetDocumentCacheQueryKey({
    sheetId: requestSheetId,
    workbookId: requestWorkbookId,
    page: currentPage.value,
    pageSize: pageSize.value,
    paginate: paginationEnabled.value,
    includeWorkbookContext,
  })
  const cachedEntry = !localDraft && !alreadyRenderingRequestedSheet
    ? (
      getSheetDocumentCacheEntry(initialCacheQueryKey, requestSheetId, requestWorkbookId)
      ?? getLatestSheetDocumentCacheEntry(requestSheetId, requestWorkbookId)
    )
    : null
  const shouldPreserveContent = (
    options?.preserveContent === true
    && sheetContentReady.value
    && alreadyRenderingRequestedSheet
  )
  const shouldClearOnError = options?.clearOnError === true
  const initialDetail = getUsableInitialSheetDetail(options?.initialDetail ?? props.initialDetail)
  const traceDetail = {
    reason: restoreReason,
    requestSheetId,
    requestWorkbookId,
    preserveContent: shouldPreserveContent,
    cachedPlaceholder: !!cachedEntry,
    hasInitialDetail: !!initialDetail,
  }
  const trace = startSheetPerfTrace('sheet.load', {
    detail: traceDetail,
  })
  markBootPerf('note-sheet-workspace.restore.start', traceDetail)
  workspaceLoading.value = true
  const preCacheActiveFilters = buildActiveSheetQueryFilters()
  const shouldUseInitialDetail = !!initialDetail && sheetVersion.value <= 0 && !localDraft && !preCacheActiveFilters.active
  const earlyCachedFetchPreference = cachedEntry && !preCacheActiveFilters.active && !shouldUseInitialDetail
    ? resolveFetchPaginationPreferenceFromCacheEntry(cachedEntry)
    : null
  const earlyRemotePromise: Promise<NoteSheetDetail | null> | null = earlyCachedFetchPreference
    ? markBootPerfAsync(
        'note-sheet-workspace.fetchSheet',
        () => fetchNoteSheet(requestSheetId, {
          page: earlyCachedFetchPreference.paginate ? (earlyCachedFetchPreference.page ?? currentPage.value) : undefined,
          pageSize: earlyCachedFetchPreference.paginate ? earlyCachedFetchPreference.pageSize : undefined,
          paginate: earlyCachedFetchPreference.paginate,
          workbookId: requestWorkbookId,
          includeWorkbookContext,
        }),
      )
    : null
  if (earlyRemotePromise) {
    trace?.mark('fetch-started-before-cache')
  }
  if (!shouldPreserveContent) {
    if (cachedEntry) {
      applySheetDocumentCacheEntry(cachedEntry)
    } else {
      markSheetContentNotReady()
      loadedSheetContentIdentity = ''
      resetHotInitialGridRowsLoaded()
      sheetLoadSettled.value = false
    }
  }
  sheetLoadErrorText.value = ''
  suppressPersistence = true
  try {
    trace?.mark('draft')
    const activeFilters = earlyRemotePromise ? preCacheActiveFilters : buildActiveSheetQueryFilters()
    const paginationPreference = shouldUseInitialDetail ? null : resolveFetchPaginationPreference(localDraft)
    let remote: NoteSheetDetail | null = shouldUseInitialDetail
      ? initialDetail
      : await (earlyRemotePromise ?? markBootPerfAsync(
          'note-sheet-workspace.fetchSheet',
          () => fetchNoteSheetForCurrentView(paginationPreference
            ? {
              page: paginationPreference.paginate ? currentPage.value : undefined,
              pageSize: paginationPreference.paginate ? paginationPreference.pageSize : undefined,
              paginate: paginationPreference.paginate,
              workbookId: requestWorkbookId,
              includeWorkbookContext,
            }
            : {
              workbookId: requestWorkbookId,
              includeWorkbookContext,
            }),
        ))
    trace?.mark(shouldUseInitialDetail ? 'initial-detail' : 'fetch')
    markBootPerf(shouldUseInitialDetail ? 'note-sheet-workspace.initialDetail.ready' : 'note-sheet-workspace.fetchSheet.ready', {
      hasRemote: !!remote,
      sheetId: remote?.id ?? null,
    })
    if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
      return
    }
    if (!remote) {
      if (!shouldPreserveContent || shouldClearOnError) {
        markSheetContentNotReady()
        loadedSheetContentIdentity = ''
        resetHotInitialGridRowsLoaded()
      }
      emit('missing', requestSheetId)
      return
    }

    remoteAccessCapabilities.value = remote.access?.capabilities ?? null
    if (!canPersistSheet.value) {
      localDraft = null
      clearDraftStorage()
    }

    const sourceHasFormulaExpressions = sheetDocumentSourceHasFormulaExpressions(remote.document_json)
    trace?.mark('formula-source-scan')
    if (sourceHasFormulaExpressions && !formulaEngineClass.value) {
      markBootPerf('note-sheet-workspace.formulaEngine.preload.start')
      const formulaEnginePreloadResult = await waitForInitialFormulaEnginePreload(loadFormulaEngineClass())
      trace?.mark(`formula-engine-preload-${formulaEnginePreloadResult}`)
      markBootPerf('note-sheet-workspace.formulaEngine.preload.end', {
        result: formulaEnginePreloadResult,
      })
      if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
        return
      }
    }

    applyPaginationState(remote.pagination)
    markBootPerf('note-sheet-workspace.normalize.start')
    let remoteDocument = normalizeSheetDocument(remote.document_json, {}, getDefaultSheetHeightMode())
    trace?.mark('normalize')
    markBootPerf('note-sheet-workspace.normalize.end', {
      columns: remoteDocument.columns.length,
      gridRows: remoteDocument.grid_rows?.length ?? null,
      rows: remoteDocument.rows.length,
    })
    const remoteSettings = normalizeSheetViewSettings(remoteDocument.view_settings, remoteDocument.columns.length)
    if (
      paginationPreference
      && paginationPreference.paginate !== remoteSettings.pagination.enabled
    ) {
      remote = await fetchNoteSheetForCurrentView(remoteSettings.pagination.enabled
        ? {
          page: currentPage.value,
          pageSize: remoteSettings.pagination.page_size,
          paginate: true,
          workbookId: requestWorkbookId,
          includeWorkbookContext,
        }
        : {
          paginate: false,
          workbookId: requestWorkbookId,
          includeWorkbookContext,
        })
      trace?.mark('refetch-pagination-mode')
      if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
        return
      }
      if (!remote) {
        if (!shouldPreserveContent || shouldClearOnError) {
          markSheetContentNotReady()
          loadedSheetContentIdentity = ''
          resetHotInitialGridRowsLoaded()
        }
        emit('missing', requestSheetId)
        return
      }
      remoteAccessCapabilities.value = remote.access?.capabilities ?? null
      applyPaginationState(remote.pagination)
      remoteDocument = normalizeSheetDocument(remote.document_json, {}, getDefaultSheetHeightMode())
    }

    if (remote.pagination && pageRowIndexes.value === null && buildActiveSheetQueryFilters().active) {
      remote = await fetchNoteSheetForCurrentView({
        page: currentPage.value,
        pageSize: remote.pagination.page_size,
        paginate: true,
        workbookId: requestWorkbookId,
        includeWorkbookContext,
      })
      trace?.mark('refetch-filtered-page')
      if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
        return
      }
      if (!remote) {
        if (!shouldPreserveContent || shouldClearOnError) {
          markSheetContentNotReady()
          loadedSheetContentIdentity = ''
          resetHotInitialGridRowsLoaded()
        }
        emit('missing', requestSheetId)
        return
      }
      remoteAccessCapabilities.value = remote.access?.capabilities ?? null
      applyPaginationState(remote.pagination)
      remoteDocument = normalizeSheetDocument(remote.document_json, {}, getDefaultSheetHeightMode())
    }

    sheetTitle.value = remote.title || '未命名表格'
    sheetVersion.value = Number(remote.version || 1)
    emitSheetSync(remote)

    let activeDocument = remoteDocument
    let activeSourceDocument: unknown = remote.document_json
    let shouldSyncLocalDraft = false
    if (
      canPersistSheet.value
      && localDraft?.document
      && isSheetDraftForPage(localDraft.pageState ?? null, buildCurrentPagePatchState())
      && isDraftDocumentRowCountCompatibleWithPage(localDraft.document, localDraft.pageState)
    ) {
      const remoteUpdatedAt = normalizeTimestampMs(remote.updated_at)
      const remoteSheetVersion = Number(remote.version || 1)
      const localDraftSheetVersion = Number(localDraft.sheetVersion)
      const localDraftVersionStillCurrent = (
        Number.isFinite(localDraftSheetVersion)
        && localDraftSheetVersion === remoteSheetVersion
      )
      const localDraftIsNewer = localDraft.updatedAt > remoteUpdatedAt
      const localDraftIsMeaningful = hasMeaningfulSheetDocumentContent(localDraft.document)
      const remoteDocumentIsMeaningful = hasMeaningfulSheetDocumentContent(remoteDocument)
      const localDraftHeaderPrefixCompatible = isRemoteHeaderPrefixCompatibleWithLocalDraft(
        localDraft.document,
        remoteDocument,
      )
      const localDraftPreservesRemoteLinks = isDraftPreservingRemoteCellLinks(
        localDraft.document,
        remoteDocument,
      )
      if (
        localDraftVersionStillCurrent
        && localDraftIsNewer
        && localDraftHeaderPrefixCompatible
        && localDraftPreservesRemoteLinks
        && (localDraftIsMeaningful || !remoteDocumentIsMeaningful)
      ) {
        activeDocument = mergeRemoteHeaderPrefixIntoLocalDraft(localDraft.document, remoteDocument)
        activeSourceDocument = localDraft.document
        sheetTitle.value = localDraft.title || sheetTitle.value
        if (localDraft.pageState) {
          pageRowOffset.value = localDraft.pageState.rowOffset
          pageLoadedRowCount.value = localDraft.pageState.loadedRowCount
          pageRowIndexes.value = localDraft.pageState.rowIndexes ?? null
          pendingDeletedPageRowIndexes.value = localDraft.pageState.deletedRowIndexes ?? []
        }
        shouldSyncLocalDraft = true
      } else if (!localDraftVersionStillCurrent && localDraftIsMeaningful) {
        const choice = await ElMessageBox.confirm(
          '服务器版本已变化，本地仍有未保存的备注或排版。恢复草稿后会暂停自动保存，供你核对；选择服务器版本将丢弃这份草稿。',
          '发现未保存的草稿',
          {
            confirmButtonText: '恢复草稿供核对',
            cancelButtonText: '丢弃草稿，使用服务器版本',
            distinguishCancelAndClose: true,
            closeOnClickModal: false,
            type: 'warning',
          },
        ).then(() => 'draft').catch((action: unknown) => action === 'cancel' ? 'remote' : 'draft')
        if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
          return
        }
        if (choice === 'draft') {
          activeDocument = localDraft.document
          activeSourceDocument = localDraft.document
          sheetTitle.value = localDraft.title || sheetTitle.value
          sheetRemoteConflictActive = true
          if (localDraft.pageState) {
            pageRowOffset.value = localDraft.pageState.rowOffset
            pageLoadedRowCount.value = localDraft.pageState.loadedRowCount
            pageRowIndexes.value = localDraft.pageState.rowIndexes ?? null
            pendingDeletedPageRowIndexes.value = localDraft.pageState.deletedRowIndexes ?? []
          }
        } else {
          clearDraftStorage()
          pendingDeletedPageRowIndexes.value = []
        }
      } else {
        clearDraftStorage()
        pendingDeletedPageRowIndexes.value = []
      }
    } else {
      pendingDeletedPageRowIndexes.value = []
    }

    const definedNamesWorkbookId = Number.isInteger(remote.parent_workbook_id)
      ? Number(remote.parent_workbook_id)
      : requestWorkbookId
    const embeddedDefinedNamesContext = getUsableDefinedNamesContext(remote, requestSheetId, definedNamesWorkbookId)
    if (embeddedDefinedNamesContext) {
      const formulaContextChanged = syncDefinedNamesFromResponse(embeddedDefinedNamesContext)
      if (formulaContextChanged) {
        // remoteDocument was normalized before the embedded workbook names were
        // installed. Discard that early formula result (often #NAME?) so
        // loadSheetDocument evaluates header formulas with the current names.
        normalizedDocumentFormulaDisplayCache.delete(remoteDocument)
      }
      trace?.mark('defined-names-embedded')
    } else {
      scheduleDefinedNamesSyncAfterSheetLoad(requestSeq, requestSheetId, requestWorkbookId, definedNamesWorkbookId)
      trace?.mark('defined-names-deferred')
    }
    if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
      return
    }
    if (sheetDocumentHasFormulaExpressions(activeDocument) && !formulaEngineClass.value) {
      markBootPerf('note-sheet-workspace.formulaEngine.preload.start')
      const formulaEnginePreloadResult = await waitForInitialFormulaEnginePreload(loadFormulaEngineClass())
      trace?.mark(`formula-engine-preload-${formulaEnginePreloadResult}`)
      markBootPerf('note-sheet-workspace.formulaEngine.preload.end', {
        result: formulaEnginePreloadResult,
      })
      if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
        return
      }
    }
    beginSheetCoreRenderPhase()
    markBootPerf('note-sheet-workspace.loadSheetDocument.start')
    loadSheetDocument(activeDocument, activeSourceDocument)
    trace?.mark('load-document')
    markBootPerf('note-sheet-workspace.loadSheetDocument.end', {
      rows: rows.value.length,
      columns: columnHeaders.value.length,
    })
    markSheetContentReadyForHotMount()
    loadedSheetContentIdentity = requestContentIdentity
    trace?.mark('content-ready-state')
    markBootPerf('note-sheet-workspace.contentReady')
    scheduleRemoteSheetDetailCacheAfterSheetLoad(remote, {
      workbookId: requestWorkbookId,
      document: remoteDocument,
      sourceDocument: remote.document_json,
    }, () => isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId))
    trace?.mark('cache-remote-detail-deferred')
    const completedFilters = buildActiveSheetQueryFilters()
    if (completedFilters.active) {
      const completedFilterReloadKey = buildSheetFilterReloadKey(completedFilters)
      completedSheetFilterReloadKey = completedFilterReloadKey
      if (failedSheetFilterReloadKey === completedFilterReloadKey) {
        failedSheetFilterReloadKey = ''
      }
      trace?.mark('filter-reload-key-completed')
    }
    sheetLoadErrorText.value = ''
    suppressReadOnlyActionWarningsForSheetRender()
    restoreStudentLookupSelectionFromLocalStorage()
    restoreSheetWorkspaceViewFromLocalStorage({
      applyInitialWorkspaceView: options?.applyInitialWorkspaceView === true,
    })
    trace?.mark('restore-local-ui-state')
    changeSerial = 0
    lastQueuedSerial = 0
    savedChangeSerial = 0
    resetLocalUndoHistory()
    invalidateColumnFilterGlobalOptionsCache()
    trace?.mark('reset-runtime-state')
    markBootPerf('note-sheet-workspace.before-nextTick')
    const viewportPrepareResult = await prepareSheetHotViewportBeforeMount('before-hot-mount')
    trace?.mark(`viewport-before-hot-mount-${viewportPrepareResult}`)
    markBootPerf('note-sheet-workspace.after-nextTick')
    if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
      return
    }
    const initialHotLoadDataResult = await waitForHotInitialGridRowsLoaded('restore-initial-document')
    trace?.mark(`initial-hot-load-data-${initialHotLoadDataResult}`)
    markBootPerf('note-sheet-workspace.initialHotLoadData.result', {
      result: initialHotLoadDataResult,
    })
    if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
      return
    }
    scheduleSheetRenderEnhancement(() => isCurrentRestoreInitialDocumentRequest(
      requestSeq,
      requestSheetId,
      requestWorkbookId,
    ))
    suppressPersistence = false

    if (shouldSyncLocalDraft) {
      scheduleRemoteSave(0)
    }
    scheduleInitialSheetActionStatusRefresh()
  } catch (error) {
    const status = getNoteSheetApiErrorStatus(error)
    const message = status === 401 || status === 403
      ? '没有权限访问该工作表'
      : '工作表加载失败'
    if (!isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)) {
      return
    }
    if (!shouldPreserveContent || shouldClearOnError) {
      markSheetContentNotReady()
      loadedSheetContentIdentity = ''
      resetHotInitialGridRowsLoaded()
    }
    sheetLoadErrorText.value = message
    console.warn('Failed to load note sheet document:', error)
    emit('loadError', {
      sheetId: requestSheetId,
      status,
      message,
    })
  } finally {
    const isCurrentRequest = isCurrentRestoreInitialDocumentRequest(requestSeq, requestSheetId, requestWorkbookId)
    if (isCurrentRequest) {
      suppressPersistence = false
    }
    if (isCurrentRequest && (!shouldPreserveContent || shouldClearOnError)) {
      sheetLoadSettled.value = true
    }
    if (isCurrentRequest && !sheetContentReady.value) {
      finishSheetRenderEnhancement()
    }
    if (isCurrentRequest) {
      workspaceLoading.value = false
    }
    markBootPerf('note-sheet-workspace.restore.finally', {
      current: isCurrentRequest,
      contentReady: sheetContentReady.value,
      rows: rows.value.length,
      columns: columnHeaders.value.length,
      workspaceLoading: workspaceLoading.value,
    })
    trace?.finish({
      detail: {
        ...traceDetail,
        stale: !isCurrentRequest,
        rowCount: rows.value.length,
        columnCount: columnHeaders.value.length,
        currentPage: currentPage.value,
        pageSize: pageSize.value,
        pageRowOffset: pageRowOffset.value,
        totalRowCount: totalRowCount.value,
        filteredPage: pageRowIndexes.value !== null,
      },
    })
  }
}

async function handlePageChange(nextPage: number) {
  if (!effectivePaginationEnabled.value || sheetPageChanging.value) {
    return
  }

  const normalizedPage = normalizePositivePageNumber(nextPage, currentPage.value)
  if (normalizedPage === currentPage.value || props.sheetId == null || workspaceLoading.value) {
    return
  }

  const { sheetId, workbookId } = props
  const account = userStore.getGeneration()
  const isCurrent = () => sheetPageChanging.value && props.sheetId === sheetId && props.workbookId === workbookId
    && userStore.getGeneration() === account && canReadSheet.value
  sheetPageChanging.value = true
  try {
    await flush()
    if (!isCurrent()) return
    currentPage.value = normalizedPage
    await restoreInitialDocument({ reason: 'page-change' })
    if (isCurrent()) void updateSheetViewportHeight()
  } catch (error) {
    if (isCurrent()) ElMessage.warning(getSheetActionErrorMessage(error, '切换工作表分页失败'))
  } finally {
    sheetPageChanging.value = false
  }
}

function normalizeSheetGridChanges(changes: unknown): SheetGridChangeRecord[] {
  if (!Array.isArray(changes)) {
    return []
  }

  return changes
    .map((change) => {
      if (!Array.isArray(change) || change.length < 4) {
        return null
      }
      const rowIndex = Number(change[0])
      const hotColumnIndex = Number(change[1])
      const columnIndex = toSheetColumnIndex(hotColumnIndex)
      if (
        !Number.isInteger(rowIndex)
        || !Number.isInteger(hotColumnIndex)
        || rowIndex < 0
        || columnIndex < 0
      ) {
        return null
      }
      return {
        rowIndex,
        hotColumnIndex,
        columnIndex,
        previousValue: change[2],
        nextValue: change[3],
      } satisfies SheetGridChangeRecord
    })
    .filter((record): record is SheetGridChangeRecord => !!record)
}

function hasEffectiveSheetGridChanges(changes: unknown) {
  return normalizeSheetGridChanges(changes).some((record) => (
    normalizeCellValue(record.previousValue) !== normalizeCellValue(record.nextValue)
  ))
}

function isImmediateCellPatchSource(source?: string) {
  return (
    source == null
    || source === 'edit'
    || source === 'CopyPaste.cut'
    || source === 'CopyPaste.paste'
    || source === 'Autofill.fill'
    || source === 'formula-bar'
    || source === 'row-detail'
    || source === 'UndoRedo.undo'
    || source === 'UndoRedo.redo'
  )
}

function buildImmediateCellPatchOperations(records: SheetGridChangeRecord[], source?: string) {
  if (!isImmediateCellPatchSource(source)) {
    return null
  }

  const operations: NoteSheetPatchOperation[] = []
  for (const record of records) {
    if (normalizeCellValue(record.previousValue) === normalizeCellValue(record.nextValue)) {
      continue
    }
    if (isSheetHeaderGridRow(record.rowIndex)) {
      return null
    }
    if (!canEditDataColumn(record.columnIndex)) {
      return null
    }
    const dataRow = getDataRowIndex(record.rowIndex)
    if (dataRow < 0) {
      return null
    }
    const merge = findMergedCellAtGridCell(record.rowIndex, record.columnIndex)
    if (merge && (merge.rowspan > 1 || merge.colspan > 1)) {
      return null
    }
    const documentDataRow = getDocumentRowIndex(dataRow)
    const documentRow = sheetHeaderRowCount.value + documentDataRow
    const rowId = ensureDocumentRowEntityId(documentRow)
    const columnId = getColumnEntityId(record.columnIndex)
    operations.push({
      op: 'set-cell-value',
      row_index: documentDataRow,
      column_index: record.columnIndex,
      ...(rowId ? { row_id: rowId } : {}),
      ...(columnId ? { column_id: columnId } : {}),
      expected_value: normalizeCellInputValueForColumn(record.previousValue, record.columnIndex),
      value: normalizeCellInputValueForColumn(record.nextValue, record.columnIndex),
    })
  }

  return operations.length ? operations : []
}

function rebaseCellValuePatchOperations(
  document: SheetDocument,
  operations: NoteSheetPatchOperation[],
) {
  const columnIds = Array.isArray(document.column_ids) ? document.column_ids : []
  const rowIds = Array.isArray(document.row_ids) ? document.row_ids : []
  const rebased: NoteSheetPatchOperation[] = []
  const conflicts: Array<{
    rowIndex: number
    columnIndex: number
    serverValue: unknown
    localValue: unknown
  }> = []

  for (const operation of operations) {
    if (operation.op !== 'set-cell-value') {
      return null
    }
    const rowIdentityIndex = operation.row_id ? rowIds.indexOf(operation.row_id) : -1
    const columnIdentityIndex = operation.column_id ? columnIds.indexOf(operation.column_id) : -1
    const rowIndex = rowIdentityIndex >= 0 ? rowIdentityIndex : operation.row_index
    const columnIndex = columnIdentityIndex >= 0 ? columnIdentityIndex : operation.column_index
    if (
      rowIndex < 0
      || columnIndex < 0
      || rowIndex >= document.rows.length
      || columnIndex >= document.columns.length
    ) {
      return null
    }
    const serverValue = document.rows[rowIndex]?.[columnIndex] ?? null
    rebased.push({
      ...operation,
      row_index: rowIndex,
      column_index: columnIndex,
      expected_value: serverValue,
    })
    conflicts.push({
      rowIndex,
      columnIndex,
      serverValue,
      localValue: operation.value,
    })
  }

  return { operations: rebased, conflicts }
}

function buildCellPatchConflictMessage(
  document: SheetDocument,
  conflicts: Array<{
    rowIndex: number
    columnIndex: number
    serverValue: unknown
    localValue: unknown
  }>,
) {
  const rows = conflicts.slice(0, 5).map((conflict) => {
    const columnLabel = document.columns[conflict.columnIndex] || `第 ${conflict.columnIndex + 1} 列`
    const visibleRowNumber = conflict.rowIndex + Math.max(Number(document.data_start_row || 0), 0) + 1
    const serverText = normalizeCellValue(conflict.serverValue) || '空'
    const localText = normalizeCellValue(conflict.localValue) || '空'
    return `第 ${visibleRowNumber} 行「${columnLabel}」：服务器“${serverText}”，本地“${localText}”`
  })
  if (conflicts.length > rows.length) {
    rows.push(`另有 ${conflicts.length - rows.length} 个冲突单元格`)
  }
  return `服务器和当前页面修改了相同单元格。\n\n${rows.join('\n')}`
}

async function resolveCellValuePatchConflict(
  sheetId: number,
  workbookId: number | null | undefined,
  operations: NoteSheetPatchOperation[],
  serial: number,
) {
  const remote = await fetchNoteSheetForCurrentView({
    page: currentPage.value,
    pageSize: pageSize.value,
    paginate: paginationEnabled.value,
    workbookId,
    includeWorkbookContext: workbookId == null,
  })
  if (!remote) {
    return false
  }
  const remoteDocument = normalizeSheetDocument(remote.document_json, {}, getDefaultSheetHeightMode())
  const rebased = rebaseCellValuePatchOperations(remoteDocument, operations)
  if (!rebased) {
    return false
  }

  try {
    await ElMessageBox.confirm(
      buildCellPatchConflictMessage(remoteDocument, rebased.conflicts),
      '合并同时发生的单元格编辑',
      {
        confirmButtonText: '保留我的修改',
        cancelButtonText: '使用服务器值',
        type: 'warning',
      },
    )
  } catch {
    clearSaveTimer()
    applyRemoteSheetDetail(remote)
    sheetRemoteConflictActive = false
    ElMessage.info('已使用服务器值')
    return true
  }

  const retryResult = await patchNoteSheet(
    sheetId,
    {
      base_version: Number(remote.version || 1),
      ops: rebased.operations,
      mutation_id: createSaveMutationId(),
      client_instance_id: getSaveClientInstanceId(),
    },
    { workbookId },
  )
  sheetVersion.value = Number(retryResult.version || remote.version || sheetVersion.value || 1)
  savedChangeSerial = Math.max(savedChangeSerial, serial)
  sheetRemoteConflictActive = false
  if (serial === changeSerial) {
    clearDraftStorage()
  } else {
    persistDraftDocument(buildCurrentDocument())
  }
  ElMessage.success('已保留并保存我的修改')
  return true
}

function queueImmediateSheetPatchSave(operations: NoteSheetPatchOperation[], failureMessage = '表格保存失败，已保留本地草稿') {
  if (props.sheetId == null || !operations.length) {
    return
  }
  const sheetId = props.sheetId
  const workbookId = props.workbookId
  persistDraftDocument(buildCurrentDocument())
  changeSerial += 1
  lastQueuedSerial = changeSerial
  const serial = changeSerial
  invalidateColumnFilterGlobalOptionsCache()
  if (sheetRemoteConflictActive) {
    ElMessage.warning('工作表数据已由其他页面或系统任务更新，已保留本地草稿，请刷新后合并')
    return
  }
  if (saveTimer != null) {
    documentSaveAfterCellPatches = true
    clearSaveTimer()
  }
  const pendingCellPatches = cellPatchQueue.catch(() => undefined)
  const pendingDocumentSave = saveInFlightPromise?.catch(() => undefined) ?? Promise.resolve()
  const patchRun = Promise.all([pendingCellPatches, pendingDocumentSave])
    .then(async () => {
      cellPatchInFlight = true
      const result = await patchNoteSheet(
        sheetId,
        {
          base_version: Number(sheetVersion.value || 1),
          ops: operations,
          mutation_id: createSaveMutationId(),
          client_instance_id: getSaveClientInstanceId(),
        },
        {
          workbookId,
        },
      )
      sheetVersion.value = Number(result.version || sheetVersion.value || 1)
      savedChangeSerial = Math.max(savedChangeSerial, serial)
      sheetRemoteConflictActive = false
      if (serial === changeSerial) {
        clearDraftStorage()
      } else {
        persistDraftDocument(buildCurrentDocument())
      }
    })
    .catch(async (error) => {
      console.warn('Failed to patch note sheet', JSON.stringify({
        status: getNoteSheetApiErrorStatus(error),
        detail: error?.response?.data?.detail,
        operations: operations.map((operation) => ({
          op: operation.op,
          row_index: operation.row_index,
          column_index: operation.column_index,
          has_row_id: !!operation.row_id,
          has_column_id: !!operation.column_id,
        })),
      }), error)
      persistDraftDocument(buildCurrentDocument())
      if (getNoteSheetApiErrorStatus(error) === 409) {
        try {
          if (await resolveCellValuePatchConflict(sheetId, workbookId, operations, serial)) {
            return
          }
        } catch (retryError) {
          console.warn('Failed to resolve note sheet cell conflict', retryError)
        }
        sheetRemoteConflictActive = true
        ElMessage.warning('当前修改位置已被其他页面或系统任务更新，已保留本地草稿，请刷新后合并')
      } else {
        ElMessage.error(failureMessage)
      }
    })
    .finally(() => {
      cellPatchInFlight = false
      if (cellPatchQueue === patchRun && documentSaveAfterCellPatches && !sheetRemoteConflictActive) {
        documentSaveAfterCellPatches = false
        scheduleRemoteSave(0)
      }
    })
  cellPatchQueue = patchRun
}

function queueImmediateCellPatchSave(operations: NoteSheetPatchOperation[]) {
  queueImmediateSheetPatchSave(operations, '单元格保存失败，已保留本地草稿')
}

function queueImmediateColumnConfigPatchSave(operations: NoteSheetPatchOperation[]) {
  queueImmediateSheetPatchSave(operations, '字段设置保存失败，已保留本地草稿')
}

function queueImmediateMergePatchSave(operations: NoteSheetPatchOperation[]) {
  queueImmediateSheetPatchSave(operations, '合并单元格保存失败，已保留本地草稿')
}

function buildCellMetaPatchOperations(results: Array<SheetCellMetaPatchResult | null | undefined>) {
  const operations: NoteSheetPatchOperation[] = []
  results.forEach((result) => {
    if (!result) {
      return
    }
    const dataRowIndex = result.documentRow - sheetHeaderRowCount.value
    if (dataRowIndex < 0) {
      return
    }
    const rowId = ensureDocumentRowEntityId(result.documentRow)
    const columnId = getColumnEntityId(result.column)
    operations.push({
      op: 'set-cell-meta',
      row_index: dataRowIndex,
      column_index: result.column,
      ...(rowId ? { row_id: rowId } : {}),
      ...(columnId ? { column_id: columnId } : {}),
      expected_meta: result.expectedMeta ? { ...result.expectedMeta } : {},
      meta: result.meta ? { ...result.meta } : {},
    })
  })
  return operations
}

function queueImmediateCellMetaPatchSave(results: Array<SheetCellMetaPatchResult | null | undefined>) {
  const hasMetaChanges = results.some((result) => !!result)
  const operations = buildCellMetaPatchOperations(results)
  if (!operations.length) {
    if (hasMetaChanges) {
      scheduleRemoteSave(0)
    }
    return
  }
  queueImmediateSheetPatchSave(operations, '单元格格式保存失败，已保留本地草稿')
}

function buildDataCellValuePatchOperation(
  documentRow: number,
  columnIndex: number,
  value: unknown,
  expectedValue?: unknown,
) {
  const dataRowIndex = documentRow - sheetHeaderRowCount.value
  if (dataRowIndex < 0 || !canEditDataColumn(columnIndex)) {
    return null
  }
  const rowId = ensureDocumentRowEntityId(documentRow)
  const columnId = getColumnEntityId(columnIndex)
  return {
    op: 'set-cell-value',
    row_index: dataRowIndex,
    column_index: columnIndex,
    ...(rowId ? { row_id: rowId } : {}),
    ...(columnId ? { column_id: columnId } : {}),
    expected_value: expectedValue,
    value,
  } satisfies NoteSheetPatchOperation
}

function queueImmediateDataCellValueAndMetaPatchSave(
  documentRow: number,
  columnIndex: number,
  value: unknown,
  metaResult: SheetCellMetaPatchResult | null | undefined,
  valueChanged: boolean,
  failureMessage = '单元格保存失败，已保留本地草稿',
  expectedValue?: unknown,
) {
  const operations: NoteSheetPatchOperation[] = []
  if (valueChanged) {
    const valueOperation = buildDataCellValuePatchOperation(documentRow, columnIndex, value, expectedValue)
    if (!valueOperation) {
      scheduleRemoteSave(0)
      return
    }
    operations.push(valueOperation)
  }
  operations.push(...buildCellMetaPatchOperations([metaResult]))
  if (operations.length) {
    queueImmediateSheetPatchSave(operations, failureMessage)
  } else if (metaResult) {
    scheduleRemoteSave(0)
  }
}

function buildColumnConfigPatchOperation(columnIndex: number): NoteSheetPatchOperation | null {
  const header = columnHeaders.value[columnIndex]
  if (!header) {
    return null
  }
  return {
    op: 'set-column-config',
    column_index: columnIndex,
    config: normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)[header] ?? {},
  }
}

function clearSelectedEditableDataCellsFromKeyboard(event: KeyboardEvent) {
  if (event.key !== 'Delete' && event.key !== 'Backspace') {
    return false
  }
  if (event.ctrlKey || event.metaKey || event.altKey || getActiveOpenedEditor()) {
    return false
  }

  const cells = getSelectedDataCells()
  if (!cells.length || cells.some((cell) => !canEditDataColumn(cell.column))) {
    return false
  }

  const operations: NoteSheetPatchOperation[] = []
  const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
  let changed = false
  for (const cell of cells) {
    const currentValue = normalizeCellValue(nextRows[cell.row]?.[cell.column] ?? '')
    if (!currentValue) {
      continue
    }
    if (!nextRows[cell.row]) {
      nextRows[cell.row] = createEmptyRow(columnHeaders.value.length)
    }
    nextRows[cell.row][cell.column] = ''
    const documentRowIndex = getDocumentRowIndex(cell.row)
    const documentGridRow = sheetHeaderRowCount.value + documentRowIndex
    const rowId = ensureDocumentRowEntityId(documentGridRow)
    const columnId = getColumnEntityId(cell.column)
    operations.push({
      op: 'set-cell-value',
      row_index: documentRowIndex,
      column_index: cell.column,
      ...(rowId ? { row_id: rowId } : {}),
      ...(columnId ? { column_id: columnId } : {}),
      expected_value: normalizeCellInputValueForColumn(currentValue, cell.column),
      value: '',
    })
    changed = true
  }

  if (!changed) {
    event.preventDefault()
    event.stopImmediatePropagation()
    return true
  }

  pushLocalUndoSnapshot()
  suppressNextRemoteSaveWatcher = true
  rows.value = nextRows
  refreshFormulaDisplayState()
  syncFormulaBarDraftFromSelectedCell(true)
  const hot = getHotInstance()
  loadCurrentHotGridRows(hot)
  renderHotWithReason(hot, 'cell-clear')
  queueImmediateCellPatchSave(operations)
  event.preventDefault()
  event.stopImmediatePropagation()
  return true
}

function clearCoveredMergedCellValuesInRows(nextRows: SheetRow[], merge: SheetMergedCell) {
  for (let documentRow = merge.row; documentRow < merge.row + merge.rowspan; documentRow += 1) {
    const gridRow = getCurrentGridRowIndexFromDocumentRow(documentRow)
    const dataRow = getDataRowIndex(gridRow)
    if (dataRow < 0 || dataRow >= nextRows.length) {
      continue
    }
    if (!nextRows[dataRow]) {
      nextRows[dataRow] = createEmptyRow(columnHeaders.value.length)
    }
    for (let column = merge.col; column < merge.col + merge.colspan; column += 1) {
      if (documentRow === merge.row && column === merge.col) {
        continue
      }
      if (column >= 0 && column < columnHeaders.value.length) {
        nextRows[dataRow][column] = ''
      }
    }
  }
}

function syncCoveredMergedCellChangesToAnchors(changes: unknown) {
  const records = normalizeSheetGridChanges(changes)
  if (!records.length) {
    return false
  }

  let changed = false
  const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
  records.forEach((record) => {
    const merge = findMergedCellAtGridCell(record.rowIndex, record.columnIndex)
    if (!merge || (merge.rowspan <= 1 && merge.colspan <= 1)) {
      return
    }

    const anchor = getMergeAnchorForGridCell(record.rowIndex, record.columnIndex)
    const nextValue = normalizeCellValue(record.nextValue)
    if (isSheetHeaderGridRow(anchor.row)) {
      changed = applySheetHeaderGridChange(anchor.row, anchor.column, nextValue) || changed
      return
    }

    const targetDataRow = getDataRowIndex(anchor.row)
    if (targetDataRow < 0 || anchor.column < 0 || anchor.column >= columnHeaders.value.length) {
      return
    }

    if (!nextRows[targetDataRow]) {
      nextRows[targetDataRow] = createEmptyRow(columnHeaders.value.length)
    }
    nextRows[targetDataRow][anchor.column] = normalizeCellInputValueForColumn(nextValue, anchor.column)
    clearCoveredMergedCellValuesInRows(nextRows, merge)

    const sourceDataRow = getDataRowIndex(record.rowIndex)
    if (
      sourceDataRow >= 0
      && sourceDataRow < nextRows.length
      && record.columnIndex >= 0
      && record.columnIndex < columnHeaders.value.length
      && (sourceDataRow !== targetDataRow || record.columnIndex !== anchor.column)
    ) {
      nextRows[sourceDataRow][record.columnIndex] = ''
    }
    changed = true
  })

  if (changed) {
    rows.value = nextRows
  }
  return changed
}

function clearRichTextForGridChanges(changes: unknown, source?: string) {
  if (
    source === 'loadData'
    || source === 'external-update'
    || source === 'MergeCells'
    || source === 'rich-text-dialog'
    || source === 'rich-text-inline'
  ) {
    return []
  }

  const records = normalizeSheetGridChanges(changes)
  const metaPatchResults: SheetCellMetaPatchResult[] = []
  records.forEach((record) => {
    const previousValue = normalizeCellValue(record.previousValue)
    const nextValue = normalizeCellValue(record.nextValue)
    if (previousValue === nextValue && !isFormulaExpression(nextValue)) {
      return
    }
    if (isFormulaExpression(nextValue)) {
      const result = clearCellRichTextFormat(getDocumentGridRowIndex(record.rowIndex), record.columnIndex)
      if (result) {
        metaPatchResults.push(result)
      }
    } else {
      const result = clearCellRichText(getDocumentGridRowIndex(record.rowIndex), record.columnIndex)
      if (result) {
        metaPatchResults.push(result)
      }
    }
  })
  return metaPatchResults
}

function handleAfterChange(_changes: unknown, source?: string) {
  if (source === 'loadData' || source === 'external-update' || source === 'MergeCells') {
    return
  }
  const changeRecords = normalizeSheetGridChanges(_changes)
  const hasEffectiveChanges = changeRecords.some((record) => (
    normalizeCellValue(record.previousValue) !== normalizeCellValue(record.nextValue)
  ))
  const immediateCellPatchOperations = buildImmediateCellPatchOperations(changeRecords, source)
  finishFormulaReferenceRange()
  clearFormulaReferencePreviewRange()
  const metaPatchResults = [
    ...clearRichTextForGridChanges(_changes, source),
    ...clearLinksForCutGridChanges(changeRecords, source),
    ...consumePendingClipboardLinkMetaPatchResults(),
  ]
  syncRowsFromGrid()
  const mergedAnchorSynced = syncCoveredMergedCellChangesToAnchors(_changes)
  const registrationDefaultsUpdated = handleRegistrationSubmittedAtUserChanges(_changes, source)
  refreshFormulaDisplayState()
  syncFormulaBarDraftFromSelectedCell()
  if (mergedAnchorSynced || registrationDefaultsUpdated) {
    refreshGridStructure()
  } else {
    renderCurrentHotWithReason('cell-change')
  }
  if (hasEffectiveChanges || metaPatchResults.length) {
    if (immediateCellPatchOperations && !mergedAnchorSynced && !registrationDefaultsUpdated) {
      suppressNextRemoteSaveWatcher = true
      queueImmediateCellPatchSave([
        ...immediateCellPatchOperations,
        ...buildCellMetaPatchOperations(metaPatchResults),
      ])
    } else if (source === 'rich-text-inline' || source === 'rich-text-dialog') {
      // Rich text commit paths explicitly save value + meta as one patch.
    } else {
      scheduleRemoteSave(0)
    }
  }
}

function readCopyPasteRangeNumber(record: Record<string, unknown>, keys: string[]) {
  for (const key of keys) {
    const value = Number(record[key])
    if (Number.isInteger(value)) {
      return value
    }
  }
  return null
}

function normalizeCopyPasteRange(coord: unknown): SheetCopyPasteRange | null {
  if (!coord || typeof coord !== 'object') {
    return null
  }

  const record = coord as Record<string, unknown>
  const startRow = readCopyPasteRangeNumber(record, ['startRow', 'fromRow', 'row'])
  const endRow = readCopyPasteRangeNumber(record, ['endRow', 'toRow', 'row'])
  const startColumn = readCopyPasteRangeNumber(record, ['startCol', 'startColumn', 'fromCol', 'fromColumn', 'col', 'column'])
  const endColumn = readCopyPasteRangeNumber(record, ['endCol', 'endColumn', 'toCol', 'toColumn', 'col', 'column'])
  if (startRow == null || endRow == null || startColumn == null || endColumn == null) {
    return null
  }

  return {
    startRow: Math.min(startRow, endRow),
    endRow: Math.max(startRow, endRow),
    startColumn: Math.min(startColumn, endColumn),
    endColumn: Math.max(startColumn, endColumn),
  }
}

function isMatrix(value: unknown): value is unknown[][] {
  return Array.isArray(value) && value.every((row) => Array.isArray(row))
}

function stringifyCopyPasteMatrix(matrix: unknown[][]) {
  return matrix.map((row) => row.map((cell) => normalizeCellValue(cell)))
}

function areCopyPasteMatricesEqual(left: string[][], right: unknown[][]) {
  if (left.length !== right.length) {
    return false
  }
  return left.every((leftRow, rowIndex) => {
    const rightRow = right[rowIndex]
    return Array.isArray(rightRow)
      && leftRow.length === rightRow.length
      && leftRow.every((leftCell, columnIndex) => leftCell === normalizeCellValue(rightRow[columnIndex]))
  })
}

function cloneClipboardCellMeta(gridRow: number, columnIndex: number): SheetCellMeta | null {
  const documentRow = getDocumentGridRowIndex(gridRow)
  const sourceMeta = getCellMetaAt(documentRow, columnIndex)
  const resolvedHeaderStyle = gridRow >= 0 && gridRow < sheetHeaderRowCount.value
    ? nestedHeaderStyleRows.value[gridRow]?.[columnIndex] ?? null
    : null
  const style = sourceMeta?.style ?? resolvedHeaderStyle
  return normalizeCellMetaEntry({
    ...(sourceMeta?.cell_type ? { cell_type: sourceMeta.cell_type } : {}),
    ...(sourceMeta?.link ? { link: { ...sourceMeta.link } } : {}),
    ...(style ? { style: { ...style } } : {}),
    ...(sourceMeta?.rich_text
      ? {
          rich_text: {
            spans: sourceMeta.rich_text.spans?.map((span) => ({
              ...span,
              style: { ...span.style },
            })),
          },
        }
      : {}),
  })
}

function consumePendingClipboardLinkMetaPatchResults() {
  const results = pendingClipboardLinkMetaPatchResults
  pendingClipboardLinkMetaPatchResults = []
  return results
}

function clearLinksForCutGridChanges(records: SheetGridChangeRecord[], source?: string) {
  if (source !== 'CopyPaste.cut') {
    return []
  }

  const results: SheetCellMetaPatchResult[] = []
  records.forEach((record) => {
    if (normalizeCellValue(record.nextValue)) {
      return
    }
    const documentRow = getDocumentGridRowIndex(record.rowIndex)
    if (!getCellLinkAt(documentRow, record.columnIndex)) {
      return
    }
    const result = updateCellMetaEntry(documentRow, record.columnIndex, (entry) => {
      const nextEntry = { ...entry }
      delete nextEntry.link
      return nextEntry
    })
    if (result) {
      results.push(result)
    }
  })
  return results
}

function applyClipboardCellMetaToPasteTarget(clipboard: SheetInternalClipboard, targetStartGridRow: number, targetStartColumn: number, data: unknown[][]) {
  const results: SheetCellMetaPatchResult[] = []
  data.forEach((row, rowOffset) => {
    if (!Array.isArray(row)) {
      return
    }
    row.forEach((_, columnOffset) => {
      const sourceMeta = clipboard.cellMetaData[rowOffset]?.[columnOffset] ?? null
      const targetGridRow = targetStartGridRow + rowOffset
      const targetColumn = targetStartColumn + columnOffset
      if (targetColumn < 0 || targetColumn >= columnHeaders.value.length) {
        return
      }
      const targetDocumentRow = getDocumentGridRowIndex(targetGridRow)
      const result = updateCellMetaEntry(targetDocumentRow, targetColumn, (entry) => {
        const nextEntry = { ...entry }
        delete nextEntry.cell_type
        delete nextEntry.link
        delete nextEntry.style
        delete nextEntry.rich_text
        if (sourceMeta?.cell_type) {
          nextEntry.cell_type = sourceMeta.cell_type
        }
        if (sourceMeta?.link) {
          nextEntry.link = { ...sourceMeta.link }
        }
        if (sourceMeta?.style) {
          nextEntry.style = { ...sourceMeta.style }
        }
        if (sourceMeta?.rich_text) {
          nextEntry.rich_text = {
            spans: sourceMeta.rich_text.spans?.map((span) => ({
              ...span,
              style: { ...span.style },
            })),
          }
        }
        return nextEntry
      })
      if (result) {
        results.push(result)
      }
    })
  })
  return results
}

function prepareSheetClipboard(data: unknown[][], coords: unknown[], mode: SheetClipboardMode) {
  const rejectCut = () => {
    sheetInternalClipboard = null
    return mode === 'cut' ? false : undefined
  }

  if (!isMatrix(data) || data.length <= 0 || !Array.isArray(coords) || coords.length <= 0) {
    return rejectCut()
  }

  const range = normalizeCopyPasteRange(coords[0])
  if (!range) {
    return rejectCut()
  }
  const sheetColumnRange = getSheetColumnRangeFromHotRange(range.startColumn, range.endColumn)
  if (!sheetColumnRange) {
    return rejectCut()
  }
  const documentRange = {
    startRow: getDocumentGridRowIndex(range.startRow),
    endRow: getDocumentGridRowIndex(range.endRow),
    startColumn: sheetColumnRange.start,
    endColumn: sheetColumnRange.end,
  }
  const visibleData = data.map((row, rowOffset) => (
    row.map((_, columnOffset) => {
      const gridRow = range.startRow + rowOffset
      const hotColumn = range.startColumn + columnOffset
      if (isRowMarkerHotColumn(hotColumn)) {
        return getSheetRowHeaderLabel(gridRow)
      }
      const column = toSheetColumnIndex(hotColumn)
      if (column < 0) {
        return ''
      }
      const anchor = getMergeAnchorForGridCell(gridRow, column)
      return anchor.row === gridRow && anchor.column === column
        ? getCellDisplayText(getDataRowIndex(anchor.row), anchor.column, getGridCellRawValue(anchor.row, anchor.column))
        : ''
    })
  ))

  if (hotRangeIncludesRowMarker(range.startColumn, range.endColumn) || rangePartiallyIntersectsMergedCells(documentRange)) {
    if (mode === 'cut') {
      sheetInternalClipboard = null
      return false
    }
    visibleData.forEach((row, rowIndex) => {
      row.forEach((cell, columnIndex) => {
        if (Array.isArray(data[rowIndex])) {
          data[rowIndex][columnIndex] = cell
        }
      })
    })
    return
  }

  if (mode === 'cut' && range.startRow < sheetHeaderRowCount.value) {
    sheetInternalClipboard = null
    return false
  }

  const rawData = data.map((row, rowOffset) => (
    row.map((_, columnOffset) => {
      const sourceRow = range.startRow + rowOffset
      const sourceColumn = sheetColumnRange.start + columnOffset
      return getGridCellRawValue(sourceRow, sourceColumn)
    })
  ))
  const displayData = visibleData.map((row) => [...row])
  const cellMetaData = rawData.map((row, rowOffset) => (
    row.map((_, columnOffset) => (
      cloneClipboardCellMeta(
        range.startRow + rowOffset,
        sheetColumnRange.start + columnOffset,
      )
    ))
  ))

  sheetInternalClipboard = {
    sheetId: props.sheetId,
    mode,
    sourceStartGridRow: range.startRow,
    sourceStartColumn: sheetColumnRange.start,
    rawData,
    displayData,
    cellMetaData,
    createdAt: Date.now(),
  }

  displayData.forEach((row, rowIndex) => {
    if (!Array.isArray(data[rowIndex])) {
      return
    }
    row.forEach((cell, columnIndex) => {
      data[rowIndex][columnIndex] = cell
    })
  })
  return true
}

function getInternalClipboardForPaste(data: unknown[][]) {
  if (!sheetInternalClipboard || sheetInternalClipboard.sheetId !== props.sheetId) {
    return null
  }
  if (Date.now() - sheetInternalClipboard.createdAt > 5 * 60 * 1000) {
    sheetInternalClipboard = null
    return null
  }
  if (
    !areCopyPasteMatricesEqual(sheetInternalClipboard.displayData, data)
    && !areCopyPasteMatricesEqual(sheetInternalClipboard.rawData, data)
  ) {
    return null
  }
  return sheetInternalClipboard
}

function handleBeforeCut(data: unknown[][], coords: unknown[]) {
  if (!canEditData.value && !canEditPartialData.value) {
    warnReadOnlyAction()
    return false
  }
  return prepareSheetClipboard(data, coords, 'cut')
}

function getGridRowCountForExpansionGuard() {
  const hot = getHotInstance()
  return Math.max(rows.value.length, (hot?.countSourceRows() ?? sheetHeaderRowCount.value) - sheetHeaderRowCount.value)
}

function isPagedRowExpansionAllowed(requiredEndRow: number) {
  if (!effectivePaginationEnabled.value) {
    return true
  }
  if (!Number.isInteger(requiredEndRow) || requiredEndRow < 0) {
    return true
  }

  const currentRowCount = getGridRowCountForExpansionGuard()
  if (requiredEndRow < currentRowCount) {
    return true
  }

  return currentPage.value >= pageCount.value
}

function ensurePagedRowExpansionAllowed(requiredEndRow: number, message = PAGED_ROW_EXPANSION_MESSAGE) {
  if (isPagedRowExpansionAllowed(requiredEndRow)) {
    return true
  }

  ElMessage.error(message)
  return false
}

function getPasteRequiredEndRow(data: unknown[][], targetRange: SheetCopyPasteRange) {
  const pastedRowCount = data.length
  const selectionRowCount = targetRange.endRow - targetRange.startRow + 1
  const targetRowCount = Math.max(pastedRowCount, selectionRowCount)
  return targetRange.startRow + targetRowCount - 1
}

function getPasteRequiredEndColumn(data: unknown[][], targetRange: SheetCopyPasteRange) {
  const pastedColumnCount = Math.max(0, ...data.map((row) => row.length))
  const selectionColumnCount = targetRange.endColumn - targetRange.startColumn + 1
  const targetColumnCount = Math.max(pastedColumnCount, selectionColumnCount)
  return targetRange.startColumn + targetColumnCount - 1
}

function shouldGuardBulkRowExpansionSource(source?: string) {
  return source === 'CopyPaste.paste' || source === 'Autofill.fill'
}

function getChangesRequiredEndRow(changes: unknown[]) {
  let endRow = -1
  for (const change of changes) {
    if (!Array.isArray(change) || change.length < 4) {
      continue
    }

    const rowIndex = Number(change[0])
    if (Number.isInteger(rowIndex)) {
      const dataRowIndex = getDataRowIndex(rowIndex)
      if (dataRowIndex >= 0) {
        endRow = Math.max(endRow, dataRowIndex)
      }
    }
  }
  return endRow
}

function areChangedColumnsEditable(changes: unknown[]) {
  if (canEditData.value) {
    return true
  }
  for (const change of changes) {
    if (!Array.isArray(change) || change.length < 4) {
      continue
    }

    const hotColumnIndex = Number(change[1])
    const columnIndex = toSheetColumnIndex(hotColumnIndex)
    if (!Number.isInteger(hotColumnIndex) || columnIndex < 0) {
      continue
    }
    if (!editableDataColumnSet.value.has(columnIndex)) {
      return false
    }
  }
  return true
}

function handleBeforePaste(data: unknown[][], coords: unknown[]) {
  pendingClipboardLinkMetaPatchResults = []
  if (!isMatrix(data) || !Array.isArray(coords) || coords.length <= 0) {
    return
  }

  const clipboard = getInternalClipboardForPaste(data)
  const targetRange = normalizeCopyPasteRange(coords[0])
  if (!targetRange) {
    return
  }
  const targetColumnRange = getSheetColumnRangeFromHotRange(targetRange.startColumn, targetRange.endColumn)
  if (!targetColumnRange || hotRangeIncludesRowMarker(targetRange.startColumn, targetRange.endColumn)) {
    warnReadOnlyAction()
    return false
  }
  const targetSheetRange = {
    ...targetRange,
    startColumn: targetColumnRange.start,
    endColumn: targetColumnRange.end,
  }
  const requiredEndGridRow = getPasteRequiredEndRow(data, targetRange)
  const startsInHeader = targetRange.startRow < sheetHeaderRowCount.value
  const endsInHeader = requiredEndGridRow < sheetHeaderRowCount.value
  if (startsInHeader) {
    if (!endsInHeader) {
      ElMessage.warning('粘贴范围不能同时跨越表头和数据区')
      return false
    }
    if (!canEditData.value && !canEditPartialData.value && !canEditConfig.value) {
      warnReadOnlyAction()
      return false
    }
    const targetDocumentRange = {
      startRow: getDocumentGridRowIndex(targetRange.startRow),
      endRow: getDocumentGridRowIndex(requiredEndGridRow),
      startColumn: targetSheetRange.startColumn,
      endColumn: getPasteRequiredEndColumn(data, targetSheetRange),
    }
    if (rangePartiallyIntersectsMergedCells(targetDocumentRange)) {
      ElMessage.warning('粘贴范围不能只覆盖合并单元格的一部分')
      return false
    }
    if (clipboard) {
      pendingClipboardLinkMetaPatchResults = applyClipboardCellMetaToPasteTarget(
        clipboard,
        targetRange.startRow,
        targetSheetRange.startColumn,
        data,
      )
      clipboard.rawData.forEach((row, rowOffset) => {
        if (!Array.isArray(data[rowOffset])) {
          return
        }
        row.forEach((rawValue, columnOffset) => {
          data[rowOffset][columnOffset] = rawValue
        })
      })
    }
    return
  }
  if (!canEditData.value && !canEditPartialData.value) {
    warnReadOnlyAction()
    return false
  }
  const targetDocumentRange = {
    startRow: getDocumentGridRowIndex(targetRange.startRow),
    endRow: getDocumentGridRowIndex(targetRange.endRow),
    startColumn: targetSheetRange.startColumn,
    endColumn: getPasteRequiredEndColumn(data, targetSheetRange),
  }
  if (rangePartiallyIntersectsMergedCells(targetDocumentRange)) {
    ElMessage.warning('粘贴范围不能只覆盖合并单元格的一部分')
    return false
  }
  const targetDataStartRow = getDataRowIndex(targetRange.startRow)
  const targetDataRange = {
    ...targetSheetRange,
    startRow: targetDataStartRow,
    endRow: getDataRowIndex(targetRange.endRow),
  }
  if (!isColumnRangeEditable(targetSheetRange.startColumn, getPasteRequiredEndColumn(data, targetSheetRange))) {
    warnReadOnlyColumnAction()
    return false
  }
  if (!canEditData.value && getPasteRequiredEndRow(data, targetDataRange) >= getGridRowCountForExpansionGuard()) {
    warnReadOnlyAction()
    return false
  }
  if (!ensurePagedRowExpansionAllowed(getPasteRequiredEndRow(data, targetDataRange))) {
    return false
  }
  if (!clipboard) {
    return
  }
  pendingClipboardLinkMetaPatchResults = applyClipboardCellMetaToPasteTarget(
    clipboard,
    targetRange.startRow,
    targetSheetRange.startColumn,
    data,
  )

  clipboard.rawData.forEach((row, rowOffset) => {
    if (!Array.isArray(data[rowOffset])) {
      return
    }
    row.forEach((rawValue, columnOffset) => {
      const sourceGridRow = clipboard.sourceStartGridRow + rowOffset
      const sourceColumn = clipboard.sourceStartColumn + columnOffset
      const sourceRow = getDataRowIndex(sourceGridRow)
      const targetRow = targetDataStartRow + rowOffset
      const targetColumn = targetSheetRange.startColumn + columnOffset
      data[rowOffset][columnOffset] = isFormulaExpression(rawValue) && sourceRow >= 0 && targetRow >= 0
        ? shiftFormulaCellReferences(rawValue, targetRow - sourceRow, targetColumn - sourceColumn)
        : rawValue
    })
  })
}

function shouldTrimWhitespaceForColumn(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  if (!header) {
    return true
  }
  return normalizeColumnConfig(columnConfigs.value[header]).trim_whitespace
}

function getColumnValueType(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  if (!header) {
    return 'text'
  }
  return normalizeColumnConfig(columnConfigs.value[header]).value_type
}

function normalizeCellInputValueForColumn(value: string, columnIndex: number) {
  const valueType = getColumnValueType(columnIndex)
  const trimmedValue = shouldTrimWhitespaceForColumn(columnIndex) ? value.trim() : value
  if (isFormulaExpression(trimmedValue)) {
    return normalizeFormulaInputExpression(trimmedValue)
  }
  if (valueType === 'multi_text') {
    return normalizeMultiTextValue(trimmedValue)
  }
  if (valueType === 'date') {
    return normalizeDateInputValue(trimmedValue)
  }
  if (valueType === 'percent') {
    return normalizePercentInputValue(trimmedValue)
  }
  return trimmedValue
}

function getHeaderColumnIndex(header: string) {
  return columnHeaders.value.findIndex((column) => normalizeCellValue(column).trim() === header)
}

function isRegistrationSubmittedAtDefaultEnabled() {
  const headers = new Set(columnHeaders.value.map((column) => normalizeCellValue(column).trim()))
  return (
    headers.has(STUDENT_LOOKUP_SUBMITTED_AT_HEADER)
    && headers.has(STUDENT_LOOKUP_REAL_NAME_HEADER)
    && (headers.has('微信昵称') || headers.has(STUDENT_LOOKUP_NICKNAME_HEADER))
    && (headers.has('手机号') || headers.has('微信支付订单号'))
  )
}

function padDateTimePart(value: number) {
  return String(value).padStart(2, '0')
}

function formatLocalDateTimeForRegistrationInput(value: Date) {
  return `${value.getFullYear()}/${padDateTimePart(value.getMonth() + 1)}/${padDateTimePart(value.getDate())} ${padDateTimePart(value.getHours())}:${padDateTimePart(value.getMinutes())}`
}

function formatLocalDateForRegistrationMeta(value: Date) {
  return `${value.getFullYear()}-${padDateTimePart(value.getMonth() + 1)}-${padDateTimePart(value.getDate())}`
}

function formatLocalDateTimeForRegistrationMeta(value: Date) {
  return `${formatLocalDateForRegistrationMeta(value)} ${padDateTimePart(value.getHours())}:${padDateTimePart(value.getMinutes())}:${padDateTimePart(value.getSeconds())}`
}

function createLocalDateFromFormulaParts(parts: FormulaDateParts) {
  return new Date(
    parts.year,
    parts.month - 1,
    parts.day,
    parts.hour ?? 0,
    parts.minute ?? 0,
    parts.second ?? 0,
  )
}

function addLocalMonths(value: Date, months: number) {
  const next = new Date(value)
  const targetMonth = next.getMonth() + months
  const originalDate = next.getDate()
  next.setDate(1)
  next.setMonth(targetMonth)
  const maxDate = new Date(next.getFullYear(), next.getMonth() + 1, 0).getDate()
  next.setDate(Math.min(originalDate, maxDate))
  return next
}

function getRegistrationCutoffDate(now = new Date()) {
  const cutoff = addLocalMonths(new Date(now.getFullYear(), now.getMonth(), now.getDate()), -2)
  cutoff.setHours(0, 0, 0, 0)
  return cutoff
}

function getRegistrationSubmittedAtDate(value: unknown) {
  const parts = parseDateDisplayValue(value)
  return parts ? createLocalDateFromFormulaParts(parts) : null
}

function createDefaultRegistrationSubmittedAtValue(now = new Date()) {
  return normalizeDateInputValue(formatLocalDateTimeForRegistrationInput(now))
}

function applyRegistrationTrackingValuesToRow(row: SheetRow, submittedAtValue: unknown, now = new Date()) {
  const groupColumn = getHeaderColumnIndex(REGISTRATION_TRACKING_GROUP_HEADER)
  const statusColumn = getHeaderColumnIndex(REGISTRATION_TRACKING_STATUS_HEADER)
  const deadlineColumn = getHeaderColumnIndex(REGISTRATION_TRACKING_DEADLINE_HEADER)
  const frozenAtColumn = getHeaderColumnIndex(REGISTRATION_TRACKING_FROZEN_AT_HEADER)
  if (groupColumn < 0 && statusColumn < 0 && deadlineColumn < 0 && frozenAtColumn < 0) {
    return false
  }

  let changed = false
  const setCell = (column: number, value: string) => {
    if (column < 0 || column >= row.length || normalizeCellValue(row[column]) === value) {
      return
    }
    row[column] = value
    changed = true
  }

  const submittedAt = getRegistrationSubmittedAtDate(submittedAtValue)
  if (!submittedAt) {
    setCell(groupColumn, '')
    setCell(statusColumn, '')
    setCell(deadlineColumn, '')
    setCell(frozenAtColumn, '')
    return changed
  }

  const submittedDate = new Date(submittedAt.getFullYear(), submittedAt.getMonth(), submittedAt.getDate())
  const active = submittedDate >= getRegistrationCutoffDate(now)
  setCell(groupColumn, active ? REGISTRATION_ACTIVE_GROUP : REGISTRATION_FROZEN_GROUP)
  setCell(statusColumn, active ? REGISTRATION_ACTIVE_STATUS : REGISTRATION_FROZEN_STATUS)
  setCell(deadlineColumn, formatLocalDateForRegistrationMeta(addLocalMonths(submittedDate, 2)))
  if (frozenAtColumn >= 0) {
    if (active) {
      setCell(frozenAtColumn, '')
    } else if (!normalizeCellValue(row[frozenAtColumn]).trim()) {
      setCell(frozenAtColumn, formatLocalDateTimeForRegistrationMeta(now))
    }
  }
  return changed
}

function isAutoRegistrationSubmittedAtStyle(style: SheetCellStyle | null | undefined) {
  return (
    normalizeCssColor(style?.text_color) === REGISTRATION_AUTO_SUBMITTED_AT_TEXT_COLOR
    && !normalizeCssColor(style?.background_color)
    && !style?.font_family
    && !style?.font_size
    && !style?.text_align
    && !style?.vertical_align
  )
}

function markRegistrationSubmittedAtAsAuto(nextMeta: SheetCellMetaMap, documentRow: number, columnIndex: number) {
  const key = createCellMetaKey(documentRow, columnIndex)
  const entry = { ...(nextMeta[key] ?? {}) }
  entry.style = {
    ...(entry.style ?? {}),
    text_color: REGISTRATION_AUTO_SUBMITTED_AT_TEXT_COLOR,
  }
  const normalized = normalizeCellMetaEntry(entry)
  if (normalized) {
    nextMeta[key] = normalized
  }
  updateEntityCellEntry(documentRow, columnIndex, (entry) => replaceEntityCellMeta(entry, normalized))
}

function clearAutoRegistrationSubmittedAtStyle(nextMeta: SheetCellMetaMap, documentRow: number, columnIndex: number) {
  const key = createCellMetaKey(documentRow, columnIndex)
  const entry = nextMeta[key]
  if (!entry || !isAutoRegistrationSubmittedAtStyle(entry.style)) {
    return false
  }

  const nextEntry: SheetCellMeta = { ...entry }
  delete nextEntry.style
  const normalized = normalizeCellMetaEntry(nextEntry)
  if (normalized) {
    nextMeta[key] = normalized
  } else {
    delete nextMeta[key]
  }
  updateEntityCellEntry(documentRow, columnIndex, (entityEntry) => replaceEntityCellMeta(entityEntry, normalized))
  return true
}

function applyDefaultRegistrationSubmittedAtRows(startDataIndex: number, amount: number, startDocumentDataIndex: number) {
  if (!isRegistrationSubmittedAtDefaultEnabled()) {
    return false
  }
  const submittedAtColumn = getHeaderColumnIndex(STUDENT_LOOKUP_SUBMITTED_AT_HEADER)
  if (submittedAtColumn < 0) {
    return false
  }

  const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
  const nextMeta = { ...cellMeta.value }
  const now = new Date()
  const defaultValue = createDefaultRegistrationSubmittedAtValue(now)
  let changed = false

  for (let offset = 0; offset < amount; offset += 1) {
    const rowIndex = startDataIndex + offset
    if (rowIndex < 0 || rowIndex >= nextRows.length) {
      continue
    }
    const row = nextRows[rowIndex]
    if (normalizeCellValue(row[submittedAtColumn]).trim()) {
      continue
    }
    row[submittedAtColumn] = defaultValue
    applyRegistrationTrackingValuesToRow(row, defaultValue, now)
    markRegistrationSubmittedAtAsAuto(
      nextMeta,
      sheetHeaderRowCount.value + startDocumentDataIndex + offset,
      submittedAtColumn,
    )
    changed = true
  }

  if (!changed) {
    return false
  }

  rows.value = nextRows
  cellMeta.value = normalizeCellMetaMap(nextMeta, columnHeaders.value.length)
  return true
}

function handleRegistrationSubmittedAtUserChanges(changes: unknown, source?: string) {
  if (!isRegistrationSubmittedAtDefaultEnabled()) {
    return false
  }
  const submittedAtColumn = getHeaderColumnIndex(STUDENT_LOOKUP_SUBMITTED_AT_HEADER)
  if (submittedAtColumn < 0) {
    return false
  }
  const records = normalizeSheetGridChanges(changes).filter((record) => (
    record.columnIndex === submittedAtColumn
    && getDataRowIndex(record.rowIndex) >= 0
  ))
  if (!records.length) {
    return false
  }

  const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
  const nextMeta = { ...cellMeta.value }
  const now = new Date()
  let changed = false

  records.forEach((record) => {
    const dataRow = getDataRowIndex(record.rowIndex)
    if (dataRow < 0 || dataRow >= nextRows.length) {
      return
    }
    const documentRow = sheetHeaderRowCount.value + getDocumentRowIndex(dataRow)
    if (source !== 'loadData' && source !== 'external-update') {
      changed = clearAutoRegistrationSubmittedAtStyle(nextMeta, documentRow, submittedAtColumn) || changed
    }
    changed = applyRegistrationTrackingValuesToRow(
      nextRows[dataRow],
      nextRows[dataRow][submittedAtColumn],
      now,
    ) || changed
  })

  if (!changed) {
    return false
  }

  rows.value = nextRows
  cellMeta.value = normalizeCellMetaMap(nextMeta, columnHeaders.value.length)
  return true
}

function handleBeforeChange(changes: unknown, source?: string) {
  if (
    !Array.isArray(changes)
    || source === 'loadData'
    || source === 'external-update'
    || source === 'MergeCells'
  ) {
    return
  }

  changes.forEach((change) => {
    if (!Array.isArray(change) || change.length < 4) {
      return
    }
    const rowIndex = Number(change[0])
    const hotColumnIndex = Number(change[1])
    const columnIndex = toSheetColumnIndex(hotColumnIndex)
    if (!Number.isInteger(rowIndex) || !Number.isInteger(hotColumnIndex) || rowIndex < 0 || columnIndex < 0) {
      if (Number.isInteger(rowIndex) && Number.isInteger(hotColumnIndex) && isRowMarkerHotColumn(hotColumnIndex)) {
        change[3] = change[2]
      }
      return
    }
    const anchor = getMergeAnchorForGridCell(rowIndex, columnIndex)
    if (anchor.row !== rowIndex || anchor.column !== columnIndex) {
      change[0] = anchor.row
      change[1] = toHotColumnIndex(anchor.column)
    }
  })

  const headerChanges = changes.filter((change) => (
    Array.isArray(change)
    && getDataRowIndex(Number(change[0])) < 0
  ))
  if (headerChanges.length > 0) {
    if (!canEditData.value && !canEditPartialData.value && !canEditConfig.value) {
      warnReadOnlyAction()
      return false
    }

    let changed = false
    if (hasEffectiveSheetGridChanges(headerChanges)) {
      pushLocalUndoSnapshot()
    }
    headerChanges.forEach((change) => {
      const rowIndex = Number(change[0])
      const hotColumnIndex = Number(change[1])
      const columnIndex = toSheetColumnIndex(hotColumnIndex)
      if (!Number.isInteger(rowIndex) || !Number.isInteger(hotColumnIndex) || columnIndex < 0) {
        return
      }
      changed = applySheetHeaderGridChange(rowIndex, columnIndex, change[3]) || changed
    })
    if (changed) {
      clearEditingColumnState()
      refreshGridStructure()
      void refreshComputedRowHeights()
    }
    return false
  }

  if (!canEditData.value && !canEditPartialData.value) {
    return false
  }

  if (!areChangedColumnsEditable(changes)) {
    warnReadOnlyColumnAction()
    return false
  }
  if (!canEditData.value && getChangesRequiredEndRow(changes) >= getGridRowCountForExpansionGuard()) {
    warnReadOnlyAction()
    return false
  }

  if (
    shouldGuardBulkRowExpansionSource(source)
    && !ensurePagedRowExpansionAllowed(
      getChangesRequiredEndRow(changes),
      source === 'Autofill.fill' ? PAGED_AUTO_ROW_INSERT_MESSAGE : PAGED_ROW_EXPANSION_MESSAGE,
    )
  ) {
    return false
  }

  for (const change of changes) {
    if (!Array.isArray(change) || change.length < 4) {
      continue
    }

    const hotColumnIndex = Number(change[1])
    const columnIndex = toSheetColumnIndex(hotColumnIndex)
    if (!Number.isInteger(hotColumnIndex) || columnIndex < 0) {
      continue
    }

    const nextValue = change[3]
    if (typeof nextValue === 'string') {
      change[3] = normalizeCellInputValueForColumn(nextValue, columnIndex)
    }
  }

  if (hasEffectiveSheetGridChanges(changes)) {
    pushLocalUndoSnapshot()
  }
}

function handleBeforeAutofill(
  selectionData: unknown[][],
  sourceRange: SheetAutofillRange,
  targetRange: SheetAutofillRange,
  direction: SheetAutofillDirection,
) {
  if (!canEditData.value && !canEditPartialData.value) {
    warnReadOnlyAction()
    return false
  }
  const targetBounds = normalizeAutofillRange(targetRange)
  const sourceBounds = normalizeAutofillRange(sourceRange)
  const sourceColumnRange = getSheetColumnRangeFromHotRange(sourceBounds.startColumn, sourceBounds.endColumn)
  const targetColumnRange = getSheetColumnRangeFromHotRange(targetBounds.startColumn, targetBounds.endColumn)
  if (
    !sourceColumnRange
    || !targetColumnRange
    || hotRangeIncludesRowMarker(sourceBounds.startColumn, sourceBounds.endColumn)
    || hotRangeIncludesRowMarker(targetBounds.startColumn, targetBounds.endColumn)
  ) {
    warnReadOnlyAction()
    return false
  }
  if (sourceBounds.startRow < sheetHeaderRowCount.value || targetBounds.startRow < sheetHeaderRowCount.value) {
    warnReadOnlyAction()
    return false
  }
  const targetDataEndRow = getDataRowIndex(targetBounds.endRow)
  if (!isColumnRangeEditable(targetColumnRange.start, targetColumnRange.end)) {
    warnReadOnlyColumnAction()
    return false
  }
  if (!canEditData.value && targetDataEndRow >= getGridRowCountForExpansionGuard()) {
    warnReadOnlyAction()
    return false
  }
  if (!ensurePagedRowExpansionAllowed(targetDataEndRow, PAGED_AUTO_ROW_INSERT_MESSAGE)) {
    return false
  }
  return buildFormulaAutofillData(
    shiftAutofillRange(sourceRange, -sheetHeaderRowCount.value, -rowMarkerColumnCount.value),
    shiftAutofillRange(targetRange, -sheetHeaderRowCount.value, -rowMarkerColumnCount.value),
    direction,
  ) ?? selectionData
}

function handleBeforeCreateRow(index = 0, amount = 1, source?: string) {
  if (!canEditData.value) {
    if (source !== 'auto') {
      warnReadOnlyAction()
    }
    return false
  }
  if (source !== 'auto') {
    return
  }

  const startRow = normalizeNonNegativeInt(getDataRowIndex(index), getGridRowCountForExpansionGuard())
  const rowAmount = Math.max(1, normalizePositivePageNumber(amount, 1))
  const requiredEndRow = Math.max(getGridRowCountForExpansionGuard(), startRow) + rowAmount - 1
  if (!ensurePagedRowExpansionAllowed(requiredEndRow, PAGED_AUTO_ROW_INSERT_MESSAGE)) {
    return false
  }
  pushLocalUndoSnapshot()
}

function handleAfterCreateRow(index = 0, amount = 1) {
  suppressNextRemoteSaveWatcher = true
  const dataIndex = Math.max(0, getDataRowIndex(index))
  const documentDataIndex = getDocumentRowIndex(dataIndex)
  const documentGridRow = sheetHeaderRowCount.value + documentDataIndex
  const insertionTemplate = pendingRowInsertionTemplate
  insertDocumentGridRows(documentGridRow, amount)
  insertDataEntityRows(dataIndex, amount)
  applyRowInsertionTemplateCellStyles(documentGridRow, amount, insertionTemplate)
  syncRowsFromGrid()
  remapFormulaReferencesInRows((rowIndex) => (rowIndex >= documentDataIndex ? rowIndex + amount : rowIndex))
  if (applyDefaultRegistrationSubmittedAtRows(dataIndex, amount, documentDataIndex)) {
    const hot = getHotInstance()
    loadCurrentHotGridRows(hot)
    renderHotWithReason(hot, 'insert-row-registration-defaults')
  }
  const insertedIds = dataRowEntityIds.value.slice(dataIndex, dataIndex + amount)
  const insertedRows = rows.value.slice(dataIndex, dataIndex + amount).map((row) => normalizeRow(row, columnHeaders.value))
  let afterRowId = dataIndex > 0 ? dataRowEntityIds.value[dataIndex - 1] ?? null : null
  const operations: NoteSheetPatchOperation[] = insertedIds.map((rowId, offset) => {
    const operation: NoteSheetPatchOperation = {
      op: 'insert-row',
      after_row_id: afterRowId,
      row_id: rowId,
      row: insertedRows[offset] ?? createEmptyRow(columnHeaders.value.length),
    }
    afterRowId = rowId
    return operation
  })
  queueImmediateSheetPatchSave(operations, '插入行保存失败，已保留本地草稿')
}

function handleAfterRemoveRow(index = 0, amount = 1) {
  suppressNextRemoteSaveWatcher = true
  const dataIndex = Math.max(0, getDataRowIndex(index))
  const removedRowIds = dataRowEntityIds.value.slice(dataIndex, dataIndex + amount)
  const documentDataIndex = getDocumentRowIndex(dataIndex)
  const removedPageRowIndexes = pageRowIndexes.value
    ? pageRowIndexes.value.slice(dataIndex, dataIndex + amount)
    : []
  removeDataEntityRows(dataIndex, amount)
  if (removedPageRowIndexes.length) {
    normalizePaginationDeletedRowIndexes(removedPageRowIndexes)?.slice().reverse().forEach((rowIndex) => {
      removeDocumentGridRows(sheetHeaderRowCount.value + rowIndex, 1)
    })
  } else {
    removeDocumentGridRows(sheetHeaderRowCount.value + documentDataIndex, amount)
  }
  syncRowsFromGrid()
  if (pageRowIndexes.value !== null) {
    const nextRowIndexes = [...pageRowIndexes.value]
    nextRowIndexes.splice(dataIndex, amount)
    pageRowIndexes.value = nextRowIndexes
    addPendingDeletedPageRowIndexes(removedPageRowIndexes)
    const removedCount = removedPageRowIndexes.length
    if (removedCount > 0) {
      pageLoadedRowCount.value = Math.max(0, pageLoadedRowCount.value - removedCount)
      totalRowCount.value = Math.max(0, totalRowCount.value - removedCount)
      unfilteredTotalRowCount.value = Math.max(totalRowCount.value, unfilteredTotalRowCount.value - removedCount)
      pageCount.value = Math.max(1, Math.ceil(totalRowCount.value / pageSize.value))
    }
  }
  const deletedDocumentRowIndexes = normalizePaginationDeletedRowIndexes(removedPageRowIndexes)
  if (deletedDocumentRowIndexes?.length) {
    const deletedRowIndexSet = new Set(deletedDocumentRowIndexes)
    remapFormulaReferencesInRows((rowIndex) => {
      if (deletedRowIndexSet.has(rowIndex)) {
        return null
      }
      const shift = deletedDocumentRowIndexes.filter((deletedRowIndex) => deletedRowIndex < rowIndex).length
      return rowIndex - shift
    })
  } else {
    const endIndex = documentDataIndex + amount
    remapFormulaReferencesInRows((rowIndex) => {
      if (rowIndex >= documentDataIndex && rowIndex < endIndex) {
        return null
      }
      return rowIndex >= endIndex ? rowIndex - amount : rowIndex
    })
  }
  queueImmediateSheetPatchSave(
    removedRowIds.map((rowId): NoteSheetPatchOperation => ({
      op: 'delete-row',
      row_id: rowId,
    })),
    '删除行保存失败，已保留本地草稿',
  )
}

function handleAfterCreateCol(hotIndex: number, amount: number) {
  suppressNextRemoteSaveWatcher = true
  const index = Math.max(0, toSheetColumnIndex(hotIndex))
  const insertionTemplate = pendingColumnInsertionTemplate
  const nextHeaders = [...columnHeaders.value]
  nextHeaders.splice(index, 0, ...createCustomColumnNames(amount, nextHeaders))
  columnHeaders.value = nextHeaders
  const nextWidths = [...columnWidths.value]
  nextWidths.splice(
    index,
    0,
    ...Array.from({ length: amount }, (_, offset) => (
      insertionTemplate?.targetIndex === index
        ? insertionTemplate.width
        : getAdaptiveColumnWidth(nextHeaders[index + offset] ?? createFallbackHeader(index + offset))
    )),
  )
  columnWidths.value = nextWidths
  columnConfigs.value = applyColumnInsertionTemplate(nextHeaders, index, amount, insertionTemplate)
  insertColumnEntityIds(index, amount)
  shiftCellMetaColumns(index, amount)
  applyColumnInsertionTemplateCellStyles(index, amount, insertionTemplate)
  insertMergedCellColumns(index, amount)
  refreshGridStructure()
  syncRowsFromGrid()
  remapFormulaReferencesInRows(undefined, (columnIndex) => (
    columnIndex >= index ? columnIndex + amount : columnIndex
  ))
  let afterColumnId = index > 0 ? columnEntityIds.value[index - 1] ?? null : null
  const normalizedConfigs = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
  const operations: NoteSheetPatchOperation[] = Array.from({ length: amount }, (_, offset) => {
    const columnIndex = index + offset
    const columnId = columnEntityIds.value[columnIndex]
    const header = columnHeaders.value[columnIndex] ?? createFallbackHeader(columnIndex)
    const operation: NoteSheetPatchOperation = {
      op: 'insert-column',
      after_column_id: afterColumnId,
      column_id: columnId,
      column: {
        header,
        width: normalizeColumnWidthValue(columnWidths.value[columnIndex] ?? getEffectiveColumnWidth(columnIndex)),
        config: normalizedConfigs[header] ?? {},
      },
    }
    afterColumnId = columnId
    return operation
  })
  queueImmediateSheetPatchSave(operations, '插入列保存失败，已保留本地草稿')
}

function handleBeforeRemoveCol(hotIndex: number, amount: number) {
  if (isRowMarkerHotColumn(hotIndex)) {
    return false
  }
  return columnHeaders.value.length - amount >= 1
}

function handleAfterRemoveCol(hotIndex: number, amount: number) {
  suppressNextRemoteSaveWatcher = true
  const index = Math.max(0, toSheetColumnIndex(hotIndex))
  const removedColumnIds = columnEntityIds.value.slice(index, index + amount)
  const nextHeaders = [...columnHeaders.value]
  nextHeaders.splice(index, amount)
  columnHeaders.value = nextHeaders.length ? nextHeaders : [createFallbackHeader(0)]
  const nextWidths = [...columnWidths.value]
  nextWidths.splice(index, amount)
  columnWidths.value = columnHeaders.value.length
    ? nextWidths.slice(0, columnHeaders.value.length)
    : [getAdaptiveColumnWidth(columnHeaders.value[0])]
  columnConfigs.value = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
  removeColumnEntityIds(index, amount)
  removeCellMetaColumns(index, amount)
  removeMergedCellColumns(index, amount)
  refreshGridStructure()
  syncRowsFromGrid()
  const endIndex = index + amount
  remapFormulaReferencesInRows(undefined, (columnIndex) => {
    if (columnIndex >= index && columnIndex < endIndex) {
      return null
    }
    return columnIndex >= endIndex ? columnIndex - amount : columnIndex
  })
  queueImmediateSheetPatchSave(
    removedColumnIds.map((columnId): NoteSheetPatchOperation => ({
      op: 'delete-column',
      column_id: columnId,
    })),
    '删除列保存失败，已保留本地草稿',
  )
}

function getSelectionColumnBounds() {
  const hot = getHotInstance()
  const selection = hot?.getSelectedLast()
  if (!selection) {
    return null
  }

  const startCol = Math.min(selection[1], selection[3])
  const endCol = Math.max(selection[1], selection[3])
  if (endCol < 0) {
    return null
  }

  return getSheetColumnRangeFromHotRange(startCol, endCol)
}

function getSelectionRowBounds() {
  const hot = getHotInstance()
  const selection = hot?.getSelectedLast()
  if (!selection) {
    return null
  }

  const startRow = Math.min(selection[0], selection[2])
  const endRow = Math.max(selection[0], selection[2])
  const startDataRow = Math.max(getDataRowIndex(startRow), 0)
  const endDataRow = getDataRowIndex(endRow)
  if (endDataRow < 0) {
    return null
  }

  return {
    start: startDataRow,
    end: endDataRow,
  }
}

function hasSingleColumnSelection() {
  const bounds = getSelectionColumnBounds()
  return !!bounds && bounds.start === bounds.end
}

function hasColumnHeaderSelection() {
  return isSelectedByColumnHeader() && !isSelectedByCorner() && !!getSelectionColumnBounds()
}

function getColumnSettingsContextBounds() {
  if (isSelectedByColumnHeader() && !isSelectedByCorner()) {
    return getSelectionColumnBounds()
  }

  const headerCellColumn = getSelectedColumnHeaderCellIndex()
  return headerCellColumn == null
    ? null
    : { start: headerCellColumn, end: headerCellColumn }
}

function hasColumnSettingsContextSelection() {
  return !!getColumnSettingsContextBounds()
}

function hasSingleColumnHeaderSelection() {
  return isSelectedByColumnHeader() && hasSingleColumnSelection()
}

function getSingleSelectedColumnIndex() {
  const bounds = getSelectionColumnBounds()
  if (!bounds || bounds.start !== bounds.end || !isSelectedByColumnHeader()) {
    return null
  }
  return bounds.start
}

function hasFreezePaneContextSelection() {
  return hasColumnHeaderSelection() || !!getSingleSelectedSheetCell() || !!selectedSheetHeaderCell.value
}

function getFreezePaneTarget() {
  const selectedColumn = getSingleSelectedColumnIndex() ?? getSelectedColumnHeaderCellIndex()
  if (selectedColumn != null) {
    return {
      rowCount: normalizeFrozenRowCount(sheetViewSettings.value.frozen_row_count),
      columnCount: selectedColumn + 1,
    }
  }

  const selectedCell = getSingleSelectedSheetCell()
  if (!selectedCell) {
    return null
  }

  return {
    rowCount: selectedCell.row,
    columnCount: selectedCell.column,
  }
}

function canFreezePaneAtSelection() {
  return canEditConfig.value && !!getFreezePaneTarget()
}

function canUnfreezePanesFromSelection() {
  return canEditConfig.value
    && (configuredFrozenColumns.value > 0 || configuredFrozenRows.value > sheetHeaderRowCount.value)
    && hasFreezePaneContextSelection()
}

function setFrozenPaneCounts(rowCount: number, columnCount: number) {
  if (!ensureCanEditConfig()) {
    return
  }

  const nextRowCount = normalizeFrozenRowCount(rowCount, sheetGridRows.value.length)
  const nextColumnCount = normalizeFrozenColumnCount(columnCount, columnHeaders.value.length)
  const currentRowCount = normalizeFrozenRowCount(sheetViewSettings.value.frozen_row_count)
  const currentColumnCount = configuredFrozenColumns.value
  if (
    nextRowCount === currentRowCount
    && nextColumnCount === currentColumnCount
    && sheetViewSettings.value.frozen_row_count === nextRowCount
    && sheetViewSettings.value.frozen_column_count === nextColumnCount
  ) {
    return
  }

  const undoEntry = createLocalUndoEntry()
  sheetViewSettings.value = normalizeSheetViewSettings({
    ...sheetViewSettings.value,
    frozen_row_count: nextRowCount,
    frozen_column_count: nextColumnCount,
  }, columnHeaders.value.length)
  refreshGridStructure()
  pushLocalUndoEntry(undoEntry)
  scheduleRemoteSave(0)

  if (nextRowCount > 0 || nextColumnCount > 0) {
    const rowLabel = nextRowCount > 0 ? `第 ${nextRowCount} 行` : '无行'
    const columnLabel = nextColumnCount > 0 ? `${getColumnMarkerLabel(nextColumnCount - 1)} 列` : '无列'
    ElMessage.success(`已冻结到 ${rowLabel}、${columnLabel}`)
  } else {
    ElMessage.success('已取消自定义冻结窗口')
  }
}

function freezePanesAtSelectedCell() {
  const target = getFreezePaneTarget()
  if (!target) {
    return
  }
  setFrozenPaneCounts(target.rowCount, target.columnCount)
}

function unfreezePanes() {
  setFrozenPaneCounts(0, 0)
}

function isFreezeColumnBoundary(columnIndex: number) {
  return fixedColumnsStart.value > 0 && columnIndex === fixedColumnsStart.value - 1
}

function isFreezeRowBoundary(rowIndex: number) {
  return fixedRowsTop.value > 0 && rowIndex === fixedRowsTop.value - 1
}

function applyFreezePaneBoundaryClasses(element: HTMLElement, rowIndex: number, columnIndex: number) {
  element.classList.toggle('sheet-freeze-column-boundary', isFreezeColumnBoundary(columnIndex))
  element.classList.toggle('sheet-freeze-row-boundary', isFreezeRowBoundary(rowIndex))
}

function areColumnMarkerBoundsEqual(
  left: { start: number; end: number } | null,
  right: { start: number; end: number } | null,
) {
  return left?.start === right?.start && left?.end === right?.end
}

function clearColumnMarkerSelection() {
  selectedColumnMarkerBounds.value = null
  columnMarkerSelectionAnchor = null
}

function clearSheetHeaderSelection() {
  if (!selectedSheetHeaderCell.value) {
    return
  }
  selectedSheetHeaderCell.value = null
}

function isSheetHeaderCellSelected(column: number, headerLevel: number) {
  return (
    selectedSheetHeaderCell.value?.column === column
    && selectedSheetHeaderCell.value.headerLevel === headerLevel
  )
}

function syncColumnMarkerSelection() {
  if (!isSelectedByColumnHeader() || isSelectedByCorner()) {
    if (selectedColumnMarkerBounds.value || columnMarkerSelectionAnchor != null) {
      clearColumnMarkerSelection()
    }
    return
  }

  const nextBounds = getSelectionColumnBounds()
  if (!areColumnMarkerBoundsEqual(selectedColumnMarkerBounds.value, nextBounds)) {
    selectedColumnMarkerBounds.value = nextBounds
  }
  if (
    nextBounds
    && (
      columnMarkerSelectionAnchor == null
      || columnMarkerSelectionAnchor < nextBounds.start
      || columnMarkerSelectionAnchor > nextBounds.end
    )
  ) {
    columnMarkerSelectionAnchor = nextBounds.start
  }
}

function isColumnMarkerSelected(columnIndex: number) {
  const bounds = selectedColumnMarkerBounds.value
  return !!bounds && columnIndex >= bounds.start && columnIndex <= bounds.end
}

function getDocumentRowIndex(rowIndex: number) {
  const rowIndexes = pageRowIndexes.value
  if (rowIndexes !== null && rowIndex >= 0 && rowIndex < rowIndexes.length) {
    return rowIndexes[rowIndex]
  }
  return (effectivePaginationEnabled.value ? pageRowOffset.value : 0) + rowIndex
}

function getDataRowIndex(gridRowIndex: number) {
  return gridRowIndex - sheetHeaderRowCount.value
}

function getGridRowIndex(dataRowIndex: number) {
  return dataRowIndex + sheetHeaderRowCount.value
}

function joinSheetCellClassNames(...classes: Array<string | null | undefined | false>) {
  return classes.filter(Boolean).join(' ') || undefined
}

function getCutRowClassName(row: number) {
  if (!cutRowBounds || isSheetHeaderGridRow(row)) {
    return undefined
  }
  const dataRow = getDataRowIndex(row)
  if (dataRow < cutRowBounds.start || dataRow > cutRowBounds.end) {
    return undefined
  }
  return joinSheetCellClassNames(
    'sheet-cut-row-cell',
    dataRow === cutRowBounds.start && 'sheet-cut-row-cell--start',
    dataRow === cutRowBounds.end && 'sheet-cut-row-cell--end',
  )
}

function getSheetCellDocumentRow(rowIndex: number) {
  return getDocumentGridRowIndex(rowIndex)
}

function isSheetHeaderGridRow(rowIndex: number) {
  return rowIndex >= 0 && rowIndex < sheetHeaderRowCount.value
}

function getSheetHeaderGridLevel(rowIndex: number) {
  if (rowIndex < 0 || rowIndex >= sheetHeaderRowCount.value) {
    return -1
  }
  return rowIndex
}

function getSheetRowHeaderLabel(gridRowIndex: number) {
  const rowIndex = getDataRowIndex(gridRowIndex)
  const numbering = sheetViewSettings.value.row_marker_numbering
  const documentDataRowIndex = rowIndex >= 0 ? getDocumentRowIndex(rowIndex) : rowIndex
  const pageOffset = effectivePaginationEnabled.value && numbering === 'global' ? pageRowOffset.value : 0

  if (sheetViewSettings.value.row_marker_origin === 'sheet_zero') {
    if (gridRowIndex < 0) {
      return ''
    }
    if (rowIndex < 0) {
      return String(gridRowIndex)
    }
    if (numbering === 'global' && pageRowIndexes.value !== null) {
      return String(sheetHeaderRowCount.value + documentDataRowIndex)
    }
    return String(pageOffset + sheetHeaderRowCount.value + rowIndex)
  }

  if (sheetViewSettings.value.row_marker_origin === 'sheet') {
    if (gridRowIndex < 0) {
      return ''
    }
    if (rowIndex < 0) {
      return String(gridRowIndex + 1)
    }
    if (numbering === 'global' && pageRowIndexes.value !== null) {
      return String(sheetHeaderRowCount.value + documentDataRowIndex + 1)
    }
    return String(pageOffset + sheetHeaderRowCount.value + rowIndex + 1)
  }

  if (rowIndex < 0) {
    return ''
  }
  if (numbering === 'global' && pageRowIndexes.value !== null) {
    return String(documentDataRowIndex + 1)
  }
  return String(pageOffset + rowIndex + 1)
}

function clearFormulaBarSelection() {
  clearScheduledFormulaBarDraftSync()
  finishFormulaReferenceRange()
  clearFormulaReferencePreviewRange()
  clearFormulaReferenceReplacementSpan()
  clearScheduledInlineEditorFormulaBarSync()
  clearFormulaReferencePointerDownReset()
  formulaReferencePointerDown = false
  formulaBarCell.value = null
  formulaBarDraft.value = ''
  formulaBarFocused.value = false
}

function getRawCellValue(rowIndex: number, columnIndex: number) {
  return normalizeCellValue(rows.value[rowIndex]?.[columnIndex] ?? '')
}

function createFormulaBarCellFromGridCell(gridRowIndex: number, columnIndex: number): FormulaBarCell | null {
  if (
    !Number.isInteger(gridRowIndex)
    || !Number.isInteger(columnIndex)
    || gridRowIndex < 0
    || columnIndex < 0
    || columnIndex >= columnHeaders.value.length
    || gridRowIndex >= sheetGridRows.value.length
  ) {
    return null
  }

  const anchor = getMergeAnchorForGridCell(gridRowIndex, columnIndex)
  if (anchor.row < 0 || anchor.column < 0 || anchor.column >= columnHeaders.value.length) {
    return null
  }
  return {
    gridRow: anchor.row,
    dataRow: getDataRowIndex(anchor.row),
    column: anchor.column,
    documentGridRow: anchor.documentRow,
  }
}

function getFormulaBarCellRawValue(cell: FormulaBarCell) {
  return cell.dataRow >= 0
    ? getRawCellValue(cell.dataRow, cell.column)
    : getGridCellRenderSourceValue(cell.gridRow, cell.column)
}

function getCellEditText(columnIndex: number, rawValue: unknown) {
  const normalizedValue = normalizeCellValue(rawValue)
  if (isFormulaExpression(normalizedValue)) {
    return normalizedValue
  }

  const columnConfig = normalizeColumnConfig(getColumnConfigByIndex(columnIndex))
  if (columnConfig.value_type === 'date') {
    return formatDateEditText(normalizedValue)
  }
  if (columnConfig.value_type === 'percent') {
    return formatPercentDisplayValue(normalizedValue, columnConfig.display_format)
  }
  return normalizedValue
}

function getFormulaBarCellEditText(cell: FormulaBarCell) {
  const rawValue = getFormulaBarCellRawValue(cell)
  return cell.dataRow >= 0 ? getCellEditText(cell.column, rawValue) : rawValue
}

function syncFormulaBarDraftFromSelectedCell(force = false) {
  const trace = startSheetPerfTrace('formulaBar.sync', {
    force,
    formulaBarFocused: formulaBarFocused.value,
  })
  const cell = formulaBarCell.value
  if (!cell) {
    formulaBarDraft.value = ''
    trace?.finish({ exit: 'empty' })
    return
  }
  if (formulaBarFocused.value && !force) {
    trace?.finish({
      exit: 'focused',
      address: getSheetPerfCellAddress(cell),
      valueLength: getSheetPerfCellValueLength(cell),
    })
    return
  }
  const editText = getFormulaBarCellEditText(cell)
  trace?.mark('readEditText')
  formulaBarDraft.value = editText
  trace?.mark('assignDraft')
  trace?.finish({
    exit: 'synced',
    address: getSheetPerfCellAddress(cell),
    dataRow: cell.dataRow,
    column: cell.column,
    documentGridRow: cell.documentGridRow,
    valueLength: normalizeCellValue(editText).length,
  })
}

function clearScheduledFormulaBarDraftSync() {
  if (formulaBarDraftSyncFrame == null) {
    return
  }
  window.cancelAnimationFrame(formulaBarDraftSyncFrame)
  formulaBarDraftSyncFrame = null
}

function scheduleFormulaBarDraftFromSelectedCell(force = false) {
  clearScheduledFormulaBarDraftSync()
  const scheduledAt = sheetPerfLoggingEnabled.value ? getSheetPerfNow() : 0
  formulaBarDraftSyncFrame = window.requestAnimationFrame(() => {
    const trace = startSheetPerfTrace('formulaBar.rafSync', {
      force,
      waitMs: scheduledAt ? roundSheetPerfMs(getSheetPerfNow() - scheduledAt) : undefined,
      formulaBarFocused: formulaBarFocused.value,
    })
    formulaBarDraftSyncFrame = null
    syncFormulaBarDraftFromSelectedCell(force)
    trace?.mark('sync')
    const cell = formulaBarCell.value
    trace?.finish({
      address: getSheetPerfCellAddress(cell),
      dataRow: cell?.dataRow,
      column: cell?.column,
      documentGridRow: cell?.documentGridRow,
      valueLength: getSheetPerfCellValueLength(cell),
    })
  })
}

function isSameFormulaBarCell(rowIndex: number, columnIndex: number) {
  const cell = formulaBarCell.value
  return !!cell && cell.gridRow === rowIndex && cell.column === columnIndex
}

function isFormulaReferencePickMode() {
  return !!formulaBarCell.value && formulaBarFocused.value && formulaBarDraft.value.startsWith('=')
}

function getSheetFormulaRowIndex(dataRowIndex: number) {
  return sheetHeaderRowCount.value + getDocumentRowIndex(dataRowIndex)
}

function getCellReferenceLabelForSheetRow(sheetRowIndex: number, columnIndex: number) {
  return `${getExcelColumnLabel(columnIndex)}${sheetRowIndex + 1}`
}

function getCellReferenceLabel(rowIndex: number, columnIndex: number) {
  return getCellReferenceLabelForSheetRow(getSheetFormulaRowIndex(rowIndex), columnIndex)
}

function getCellReferenceRangeLabel(startRow: number, startColumn: number, endRow: number, endColumn: number) {
  const topRow = Math.min(startRow, endRow)
  const bottomRow = Math.max(startRow, endRow)
  const leftColumn = Math.min(startColumn, endColumn)
  const rightColumn = Math.max(startColumn, endColumn)
  const startReference = getCellReferenceLabel(topRow, leftColumn)
  const endReference = getCellReferenceLabel(bottomRow, rightColumn)
  return startReference === endReference ? startReference : `${startReference}:${endReference}`
}

function normalizeFormulaReferenceRangeBounds(bounds: FormulaReferenceRangeBounds | null) {
  if (!bounds) {
    return null
  }
  return {
    startRow: Math.min(bounds.startRow, bounds.currentRow),
    endRow: Math.max(bounds.startRow, bounds.currentRow),
    startColumn: Math.min(bounds.startColumn, bounds.currentColumn),
    endColumn: Math.max(bounds.startColumn, bounds.currentColumn),
  }
}

function areFormulaReferenceRangeBoundsEqual(
  left: FormulaReferenceRangeBounds | null,
  right: FormulaReferenceRangeBounds | null,
) {
  const normalizedLeft = normalizeFormulaReferenceRangeBounds(left)
  const normalizedRight = normalizeFormulaReferenceRangeBounds(right)
  return normalizedLeft?.startRow === normalizedRight?.startRow
    && normalizedLeft?.endRow === normalizedRight?.endRow
    && normalizedLeft?.startColumn === normalizedRight?.startColumn
    && normalizedLeft?.endColumn === normalizedRight?.endColumn
}

function isCellInFormulaReferencePreview(rowIndex: number, columnIndex: number) {
  const bounds = normalizeFormulaReferenceRangeBounds(formulaReferencePreviewRange.value)
  return !!bounds
    && rowIndex >= bounds.startRow
    && rowIndex <= bounds.endRow
    && columnIndex >= bounds.startColumn
    && columnIndex <= bounds.endColumn
}

function getFormulaBarNativeInput() {
  return formulaBarInputRef.value
}

function getActiveOpenedEditor() {
  const editor = getHotInstance()?.getActiveEditor() as SheetActiveEditor | undefined
  if (!editor?.isOpened?.()) {
    return null
  }
  return editor
}

function getEditorTextInput(editor: SheetActiveEditor) {
  const input = editor.TEXTAREA
  return input instanceof HTMLInputElement || input instanceof HTMLTextAreaElement ? input : null
}

function getActiveEditorDraft(editor: SheetActiveEditor) {
  const input = getEditorTextInput(editor)
  return normalizeCellValue(input?.value ?? editor.getValue?.() ?? '')
}

function getEditorCellElement(editor: SheetActiveEditor) {
  if (editor.TD instanceof HTMLElement && editor.TD.isConnected) {
    return editor.TD
  }
  if (typeof editor.row !== 'number' || typeof editor.col !== 'number') {
    return null
  }
  const column = toSheetColumnIndex(editor.col)
  if (column < 0) {
    return null
  }
  const anchor = getMergeAnchorForGridCell(editor.row, column)
  return getHotInstance()?.getCell(anchor.row, toHotColumnIndex(anchor.column), true) ?? null
}

function getEditorInputHolder(editor: SheetActiveEditor, input: HTMLInputElement | HTMLTextAreaElement) {
  if (editor.TEXTAREA_PARENT instanceof HTMLElement) {
    return editor.TEXTAREA_PARENT
  }
  return input.closest('.handsontableInputHolder') as HTMLElement | null
}

function normalizeEditorBackgroundColor(color: string) {
  return color && color !== 'rgba(0, 0, 0, 0)' && color !== 'transparent' ? color : '#fff'
}

function styleInlineEditorAsCell(editor: SheetActiveEditor) {
  const input = getEditorTextInput(editor)
  const cell = getEditorCellElement(editor)
  if (!input || !cell) {
    return
  }

  const rect = cell.getBoundingClientRect()
  const rootElement = getHotInstance()?.rootElement
  const rootRect = rootElement instanceof HTMLElement ? rootElement.getBoundingClientRect() : null
  const style = window.getComputedStyle(cell)
  const holder = getEditorInputHolder(editor, input)
  if (holder && rootRect) {
    holder.classList.add('sheet-inline-cell-editor-holder')
    holder.style.position = 'absolute'
    holder.style.left = `${Math.round(rect.left - rootRect.left)}px`
    holder.style.top = `${Math.round(rect.top - rootRect.top)}px`
    holder.style.right = 'auto'
    holder.style.bottom = 'auto'
    holder.style.width = `${Math.max(1, Math.round(rect.width))}px`
    holder.style.height = `${Math.max(1, Math.round(rect.height))}px`
    holder.style.margin = '0'
    holder.style.overflow = 'hidden'
    holder.style.transform = 'none'
    holder.style.opacity = '1'
    holder.style.zIndex = '3600'
  }

  input.classList.add('sheet-inline-cell-editor')
  input.style.boxSizing = 'border-box'
  input.style.position = 'relative'
  input.style.left = '0'
  input.style.top = '0'
  input.style.width = '100%'
  input.style.height = '100%'
  input.style.minWidth = `${Math.max(1, Math.round(rect.width))}px`
  input.style.minHeight = `${Math.max(1, Math.round(rect.height))}px`
  input.style.maxWidth = `${Math.max(1, Math.round(rect.width))}px`
  input.style.maxHeight = `${Math.max(1, Math.round(rect.height))}px`
  input.style.margin = '0'
  input.style.padding = `${style.paddingTop} ${style.paddingRight} ${style.paddingBottom} ${style.paddingLeft}`
  input.style.border = '0'
  input.style.borderRadius = '0'
  input.style.outline = '0'
  input.style.boxShadow = 'inset 0 0 0 2px #2563eb'
  input.style.backgroundColor = normalizeEditorBackgroundColor(style.backgroundColor)
  input.style.color = style.color
  input.style.fontFamily = style.fontFamily
  input.style.fontSize = style.fontSize
  input.style.fontWeight = style.fontWeight
  input.style.fontStyle = style.fontStyle
  input.style.lineHeight = style.lineHeight === 'normal' ? `${TABLE_LINE_HEIGHT}px` : style.lineHeight
  input.style.textAlign = style.textAlign
  input.style.whiteSpace = style.whiteSpace === 'nowrap' ? 'pre' : 'pre-wrap'
  input.style.overflowWrap = style.overflowWrap
  input.style.wordBreak = style.wordBreak
  input.style.resize = 'none'
  input.style.overflow = 'auto'
}

function scheduleInlineEditorCellStyleSync() {
  if (!getActiveOpenedEditor()) {
    return
  }
  void nextTick(() => {
    const editor = getActiveOpenedEditor()
    if (!editor) {
      return
    }
    styleInlineEditorAsCell(editor)
    window.requestAnimationFrame(() => {
      const latestEditor = getActiveOpenedEditor()
      if (latestEditor) {
        styleInlineEditorAsCell(latestEditor)
      }
    })
  })
}

function areSheetCellsSame(left: SelectedSheetCell | null | undefined, right: SelectedSheetCell | null | undefined) {
  return !!left
    && !!right
    && left.row === right.row
    && left.column === right.column
    && left.documentRow === right.documentRow
}

function getRichTextContentEditorText() {
  const editor = richTextContentEditorRef.value
  if (!editor) {
    return richTextContentEditor.value.text
  }
  return normalizeCellValue(editor.innerText.replace(/\r\n/g, '\n'))
}

function getTextOffsetFromRangeBoundary(root: HTMLElement, node: Node, offset: number) {
  const range = document.createRange()
  range.selectNodeContents(root)
  try {
    range.setEnd(node, offset)
    return range.toString().length
  } catch {
    return root.innerText.length
  } finally {
    range.detach()
  }
}

function getRichTextContentEditorSelectionOffsets() {
  const editor = richTextContentEditorRef.value
  const selection = window.getSelection()
  if (!editor || !selection || selection.rangeCount <= 0) {
    return null
  }

  const range = selection.getRangeAt(0)
  if (!editor.contains(range.startContainer) || !editor.contains(range.endContainer)) {
    return null
  }

  const textLength = richTextContentEditor.value.text.length
  const start = getTextOffsetFromRangeBoundary(editor, range.startContainer, range.startOffset)
  const end = getTextOffsetFromRangeBoundary(editor, range.endContainer, range.endOffset)
  return {
    selectionStart: Math.max(0, Math.min(Math.min(start, end), textLength)),
    selectionEnd: Math.max(0, Math.min(Math.max(start, end), textLength)),
  }
}

function getTextNodeAndOffsetForContentEditor(root: HTMLElement, offset: number) {
  const targetOffset = Math.max(0, offset)
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  let currentOffset = 0
  let node = walker.nextNode()
  while (node) {
    const text = node.textContent ?? ''
    const nextOffset = currentOffset + text.length
    if (targetOffset <= nextOffset) {
      return {
        node,
        offset: Math.max(0, Math.min(targetOffset - currentOffset, text.length)),
      }
    }
    currentOffset = nextOffset
    node = walker.nextNode()
  }
  return { node: root, offset: root.childNodes.length }
}

function setRichTextContentEditorSelection(start: number, end = start) {
  const editor = richTextContentEditorRef.value
  if (!editor) {
    return
  }
  const textLength = richTextContentEditor.value.text.length
  const rangeStart = Math.max(0, Math.min(start, textLength))
  const rangeEnd = Math.max(0, Math.min(end, textLength))
  const startPoint = getTextNodeAndOffsetForContentEditor(editor, rangeStart)
  const endPoint = getTextNodeAndOffsetForContentEditor(editor, rangeEnd)
  const range = document.createRange()
  range.setStart(startPoint.node, startPoint.offset)
  range.setEnd(endPoint.node, endPoint.offset)
  const selection = window.getSelection()
  selection?.removeAllRanges()
  selection?.addRange(range)
}

function transformRichTextSpansForTextChange(
  previousText: string,
  nextText: string,
  previousSpans: SheetRichTextSpan[],
) {
  if (previousText === nextText) {
    return normalizeRichTextSpans(previousSpans, nextText.length)
  }

  let prefix = 0
  while (
    prefix < previousText.length
    && prefix < nextText.length
    && previousText[prefix] === nextText[prefix]
  ) {
    prefix += 1
  }

  let suffix = 0
  while (
    suffix < previousText.length - prefix
    && suffix < nextText.length - prefix
    && previousText[previousText.length - 1 - suffix] === nextText[nextText.length - 1 - suffix]
  ) {
    suffix += 1
  }

  const previousSlots = buildRichTextStyleSlots(previousText.length, previousSpans)
  const insertedLength = nextText.length - prefix - suffix
  const oldSuffixStart = previousText.length - suffix
  const inheritedStyle = cloneRichTextStyle(previousSlots[prefix - 1] ?? previousSlots[prefix] ?? null)
  const nextSlots: Array<SheetRichTextStyle | null> = []

  for (let index = 0; index < prefix; index += 1) {
    nextSlots.push(cloneRichTextStyle(previousSlots[index]))
  }
  for (let index = 0; index < insertedLength; index += 1) {
    nextSlots.push(cloneRichTextStyle(inheritedStyle))
  }
  for (let index = 0; index < suffix; index += 1) {
    nextSlots.push(cloneRichTextStyle(previousSlots[oldSuffixStart + index]))
  }

  return compressRichTextStyleSlots(nextSlots.slice(0, nextText.length))
}

function isActiveRichTextContentEditorForCell(cell: SelectedSheetCell | null | undefined) {
  return richTextContentEditor.value.visible && areSheetCellsSame(richTextContentEditor.value.cell, cell)
}

function updateRichTextContentEditorPosition() {
  const state = richTextContentEditor.value
  const cell = state.cell
  if (!state.visible || !cell) {
    return
  }
  const TD = getHotInstance()?.getCell(cell.row, toHotColumnIndex(cell.column), true)
  if (!TD) {
    closeRichTextContentEditor({ save: true })
    return
  }

  const rect = TD.getBoundingClientRect()
  richTextContentEditor.value = {
    ...state,
    left: Math.round(rect.left),
    top: Math.round(rect.top),
    width: Math.max(1, Math.round(rect.width)),
    height: Math.max(1, Math.round(rect.height)),
  }
}

function syncFormulaBarFromRichTextContentEditor(text: string) {
  const editorCell = richTextContentEditor.value.cell
  const cell = formulaBarCell.value
  if (
    !editorCell
    || !cell
    || cell.gridRow !== editorCell.row
    || cell.column !== editorCell.column
    || cell.documentGridRow !== editorCell.documentRow
  ) {
    return
  }
  formulaBarDraft.value = text
}

function commitRichTextContentEditor(options: { close?: boolean; save?: boolean } = {}) {
  const state = richTextContentEditor.value
  const cell = state.cell
  if (!state.visible || !cell) {
    return null
  }

  const finalText = cell.row < sheetHeaderRowCount.value
    ? getRichTextContentEditorText()
    : normalizeCellInputValueForColumn(getRichTextContentEditorText(), cell.column)
  const hot = getHotInstance()
  const previousText = getGridCellRawValue(cell.row, cell.column)
  const valueChanged = previousText !== finalText
  if (valueChanged) {
    if (hot) {
      hot.setDataAtCell(cell.row, toHotColumnIndex(cell.column), finalText, 'rich-text-inline')
    } else {
      setSheetCellRawValueAtDocumentCell(cell.documentRow, cell.column, finalText)
    }
  }

  let metaResult: SheetCellMetaPatchResult | null = null
  if (isFormulaExpression(finalText)) {
    metaResult = clearCellRichTextFormat(cell.documentRow, cell.column)
  } else {
    metaResult = setCellRichText(cell.documentRow, cell.column, { spans: state.spans }, finalText)
  }
  syncFormulaBarFromRichTextContentEditor(finalText)
  refreshFormulaDisplayState()
  if (options.save !== false) {
    queueImmediateDataCellValueAndMetaPatchSave(
      cell.documentRow,
      cell.column,
      finalText,
      metaResult,
      valueChanged,
      '富文本保存失败，已保留本地草稿',
      previousText,
    )
  }
  if (options.close) {
    richTextContentEditor.value = {
      ...state,
      visible: false,
      cell: null,
      text: '',
      spans: [],
    }
    hideRichTextInlineToolbar({ force: true })
  }
  return finalText
}

function closeRichTextContentEditor(options: { save?: boolean } = {}) {
  commitRichTextContentEditor({ close: true, save: options.save })
}

function cancelRichTextContentEditor() {
  const state = richTextContentEditor.value
  if (!state.visible && !richTextInlineToolbar.value.visible) {
    return
  }
  richTextContentEditor.value = {
    ...state,
    visible: false,
    cell: null,
    text: '',
    spans: [],
  }
  hideRichTextInlineToolbar({ force: true })
  syncFormulaBarDraftFromSelectedCell(true)
  renderCurrentHotWithReason('rich-text-editor-close')
}

function focusRichTextContentEditor(selectionStart: number, selectionEnd = selectionStart) {
  void nextTick(() => {
    const editor = richTextContentEditorRef.value
    if (!editor || !richTextContentEditor.value.visible) {
      return
    }
    editor.focus()
    setRichTextContentEditorSelection(selectionStart, selectionEnd)
    scheduleRichTextInlineToolbarSync()
  })
}

function startRichTextContentEditorFromActiveEditor(editor: SheetActiveEditor) {
  if (typeof editor.row !== 'number' || typeof editor.col !== 'number') {
    return false
  }
  const column = toSheetColumnIndex(editor.col)
  if (column < 0) {
    return false
  }
  const anchor = getMergeAnchorForGridCell(editor.row, column)
  const cell: SelectedSheetCell = {
    row: anchor.row,
    column: anchor.column,
    documentRow: anchor.documentRow,
  }
  if (!canEditCellRichTextTarget(cell)) {
    return false
  }

  const input = getEditorTextInput(editor)
  const text = getActiveEditorDraft(editor)
  if (isFormulaExpression(text)) {
    return false
  }
  const TD = getEditorCellElement(editor)
  if (!TD) {
    return false
  }

  const rect = TD.getBoundingClientRect()
  const style = window.getComputedStyle(TD)
  const selection = normalizeTextSelection(input, text)
  const richText = getCellRichTextAt(cell.documentRow, cell.column, text)
  const editorStyle: Record<string, string> = {
    backgroundColor: normalizeEditorBackgroundColor(style.backgroundColor),
    color: style.color,
    fontFamily: style.fontFamily,
    fontSize: style.fontSize,
    fontWeight: style.fontWeight,
    fontStyle: style.fontStyle,
    lineHeight: style.lineHeight === 'normal' ? `${TABLE_LINE_HEIGHT}px` : style.lineHeight,
    textAlign: style.textAlign,
    padding: `${style.paddingTop} ${style.paddingRight} ${style.paddingBottom} ${style.paddingLeft}`,
    whiteSpace: style.whiteSpace === 'nowrap' ? 'pre' : 'pre-wrap',
    overflowWrap: style.overflowWrap,
    wordBreak: style.wordBreak,
  }

  editor.finishEditing?.(true)
  richTextContentEditor.value = {
    visible: true,
    cell,
    text,
    spans: richText?.spans ?? [],
    left: Math.round(rect.left),
    top: Math.round(rect.top),
    width: Math.max(1, Math.round(rect.width)),
    height: Math.max(1, Math.round(rect.height)),
    style: editorStyle,
  }
  syncFormulaBarFromRichTextContentEditor(text)
  focusRichTextContentEditor(selection.selectionStart, selection.selectionEnd)
  return true
}

function handleRichTextContentEditorInput() {
  const state = richTextContentEditor.value
  if (!state.visible || !state.cell) {
    return
  }
  const selection = getRichTextContentEditorSelectionOffsets()
  const previousText = state.text
  const nextText = getRichTextContentEditorText()
  const nextSpans = transformRichTextSpansForTextChange(previousText, nextText, state.spans)
  richTextContentEditor.value = {
    ...state,
    text: nextText,
    spans: nextSpans,
  }
  syncFormulaBarFromRichTextContentEditor(nextText)
  if (selection) {
    focusRichTextContentEditor(selection.selectionStart, selection.selectionEnd)
  }
}

function handleRichTextContentEditorKeyDown(event: KeyboardEvent) {
  event.stopPropagation()
  if (event.key === 'Escape') {
    event.preventDefault()
    cancelRichTextContentEditor()
    return
  }
  if ((event.ctrlKey || event.metaKey) && !event.altKey) {
    const shortcutKey = event.key.toLowerCase()
    if (shortcutKey === 'b' || shortcutKey === 'i' || shortcutKey === 'u') {
      event.preventDefault()
      if (shortcutKey === 'b') {
        applyRichTextInlineToolbarPatch({ bold: true })
      } else if (shortcutKey === 'i') {
        applyRichTextInlineToolbarPatch({ italic: true })
      } else {
        applyRichTextInlineToolbarPatch({ underline: true })
      }
      return
    }
  }
  if (event.key === 'Enter' && !event.shiftKey && !event.altKey && !event.ctrlKey && !event.metaKey) {
    event.preventDefault()
    closeRichTextContentEditor({ save: true })
    getHotInstance()?.listen?.()
    return
  }
  if (event.key === 'Tab') {
    event.preventDefault()
    closeRichTextContentEditor({ save: true })
    getHotInstance()?.listen?.()
  }
}

function handleRichTextContentEditorPaste(event: ClipboardEvent) {
  const text = event.clipboardData?.getData('text/plain') ?? ''
  if (!text) {
    return
  }
  event.preventDefault()
  document.execCommand('insertText', false, text)
}

function commitPendingSheetGridEdit() {
  if (richTextContentEditor.value.visible) {
    closeRichTextContentEditor({ save: true })
  }
  if (formulaBarFocused.value) {
    commitFormulaBarDraft()
  }

  const editor = getActiveOpenedEditor()
  if (!editor) {
    syncRowsFromGrid()
    return
  }

  const rowIndex = Number(editor.row)
  const columnIndex = toSheetColumnIndex(Number(editor.col))
  const draftValue = getActiveEditorDraft(editor)
  if (typeof editor.finishEditing === 'function') {
    editor.finishEditing(false)
  } else if (Number.isInteger(rowIndex) && Number.isInteger(columnIndex) && rowIndex >= 0 && columnIndex >= 0) {
    const anchor = getMergeAnchorForGridCell(rowIndex, columnIndex)
    if (isSheetHeaderGridRow(anchor.row)) {
      applySheetHeaderGridChange(anchor.row, anchor.column, draftValue)
    } else {
      const dataRow = getDataRowIndex(anchor.row)
      if (dataRow >= 0) {
        const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
        if (!nextRows[dataRow]) {
          nextRows[dataRow] = createEmptyRow(columnHeaders.value.length)
        }
        nextRows[dataRow][anchor.column] = normalizeCellInputValueForColumn(draftValue, anchor.column)
        rows.value = nextRows
      }
    }
  }
  syncRowsFromGrid()
}

function normalizeTextSelection(input: HTMLInputElement | HTMLTextAreaElement | null, currentValue: string) {
  const selectionStart = input?.selectionStart ?? currentValue.length
  const selectionEnd = input?.selectionEnd ?? selectionStart
  return {
    selectionStart: Math.max(0, Math.min(selectionStart, currentValue.length)),
    selectionEnd: Math.max(0, Math.min(selectionEnd, currentValue.length)),
  }
}

function isFormulaReferenceTargetSame(
  left: FormulaReferenceEditTarget,
  right: FormulaReferenceEditTarget,
) {
  if (left.kind !== right.kind) {
    return false
  }
  return left.kind === 'formula-bar' || left.editor === (right as { kind: 'inline'; editor: SheetActiveEditor }).editor
}

function clearFormulaReferenceReplacementSpan() {
  formulaReferenceReplacementSpan = null
}

function setFormulaReferenceReplacementSpan(
  target: FormulaReferenceEditTarget,
  start: number,
  text: string,
) {
  formulaReferenceReplacementSpan = {
    target,
    start,
    end: start + text.length,
    text,
  }
}

function getFormulaReferenceReplacementSpan(
  target: FormulaReferenceEditTarget,
  currentValue: string,
  selectionStart: number,
  selectionEnd: number,
) {
  const span = formulaReferenceReplacementSpan
  if (!span) {
    return null
  }

  const validSpan = (
    isFormulaReferenceTargetSame(span.target, target)
    && span.start >= 0
    && span.end >= span.start
    && span.end <= currentValue.length
    && currentValue.slice(span.start, span.end) === span.text
  )
  if (!validSpan) {
    clearFormulaReferenceReplacementSpan()
    return null
  }

  if (selectionStart !== selectionEnd || selectionStart !== span.end) {
    return null
  }

  return span
}

function getFormulaReferenceReplacementBounds(target: FormulaReferenceInsertionTarget) {
  const selectionStart = Math.min(target.selectionStart, target.selectionEnd)
  const selectionEnd = Math.max(target.selectionStart, target.selectionEnd)
  const replacementSpan = getFormulaReferenceReplacementSpan(
    target,
    target.currentValue,
    selectionStart,
    selectionEnd,
  )
  return replacementSpan
    ? { selectionStart: replacementSpan.start, selectionEnd: replacementSpan.end }
    : { selectionStart, selectionEnd }
}

function isFormulaReferenceEditingKey(event: KeyboardEvent) {
  if (event.ctrlKey || event.metaKey || event.altKey) {
    return false
  }
  return event.key.length === 1 || event.key === 'Backspace' || event.key === 'Delete'
}

function isFormulaReferenceEditableMouseTarget(target: Node) {
  const formulaBarInput = getFormulaBarNativeInput()
  if (formulaBarInput && formulaBarInput.contains(target)) {
    return true
  }

  const activeEditor = getActiveOpenedEditor()
  const editorInput = activeEditor ? getEditorTextInput(activeEditor) : null
  return !!editorInput && editorInput.contains(target)
}

function getFormulaReferenceEditTarget(target: FormulaReferenceInsertionTarget): FormulaReferenceEditTarget {
  return target.kind === 'inline'
    ? { kind: 'inline', editor: target.editor }
    : { kind: 'formula-bar' }
}

function getFormulaReferenceTargetCell(target: FormulaReferenceEditTarget) {
  if (target.kind === 'inline' && typeof target.editor.row === 'number' && typeof target.editor.col === 'number') {
    const dataRow = getDataRowIndex(target.editor.row)
    const column = toSheetColumnIndex(target.editor.col)
    return dataRow >= 0 && column >= 0 ? { row: dataRow, column } : null
  }

  const cell = formulaBarCell.value
  return cell && cell.dataRow >= 0 ? { row: cell.dataRow, column: cell.column } : null
}

function getFormulaReferenceArrowDirection(event: KeyboardEvent): FormulaReferenceArrowDirection | null {
  if (event.ctrlKey || event.metaKey || event.altKey || event.isComposing) {
    return null
  }

  switch (event.key) {
    case 'ArrowUp':
      return { rowDelta: -1, columnDelta: 0 }
    case 'ArrowDown':
      return { rowDelta: 1, columnDelta: 0 }
    case 'ArrowLeft':
      return { rowDelta: 0, columnDelta: -1 }
    case 'ArrowRight':
      return { rowDelta: 0, columnDelta: 1 }
    default:
      return null
  }
}

function clampFormulaReferenceRow(rowIndex: number) {
  return Math.max(0, Math.min(rowIndex, Math.max(0, rows.value.length - 1)))
}

function clampFormulaReferenceColumn(columnIndex: number) {
  return Math.max(0, Math.min(columnIndex, Math.max(0, columnHeaders.value.length - 1)))
}

function moveFormulaReferenceBounds(
  bounds: FormulaReferenceRangeBounds,
  direction: FormulaReferenceArrowDirection,
) {
  const topRow = Math.min(bounds.startRow, bounds.currentRow)
  const bottomRow = Math.max(bounds.startRow, bounds.currentRow)
  const leftColumn = Math.min(bounds.startColumn, bounds.currentColumn)
  const rightColumn = Math.max(bounds.startColumn, bounds.currentColumn)
  const maxRow = Math.max(0, rows.value.length - 1)
  const maxColumn = Math.max(0, columnHeaders.value.length - 1)

  let rowDelta = direction.rowDelta
  let columnDelta = direction.columnDelta
  if (topRow + rowDelta < 0) {
    rowDelta = -topRow
  } else if (bottomRow + rowDelta > maxRow) {
    rowDelta = maxRow - bottomRow
  }
  if (leftColumn + columnDelta < 0) {
    columnDelta = -leftColumn
  } else if (rightColumn + columnDelta > maxColumn) {
    columnDelta = maxColumn - rightColumn
  }

  return {
    startRow: bounds.startRow + rowDelta,
    startColumn: bounds.startColumn + columnDelta,
    currentRow: bounds.currentRow + rowDelta,
    currentColumn: bounds.currentColumn + columnDelta,
  }
}

function extendFormulaReferenceBounds(
  bounds: FormulaReferenceRangeBounds,
  direction: FormulaReferenceArrowDirection,
) {
  return {
    ...bounds,
    currentRow: clampFormulaReferenceRow(bounds.currentRow + direction.rowDelta),
    currentColumn: clampFormulaReferenceColumn(bounds.currentColumn + direction.columnDelta),
  }
}

function getFormulaReferenceKeyboardBounds(
  target: FormulaReferenceInsertionTarget,
  direction: FormulaReferenceArrowDirection,
  extendRange: boolean,
) {
  const selectionStart = Math.min(target.selectionStart, target.selectionEnd)
  const selectionEnd = Math.max(target.selectionStart, target.selectionEnd)
  const replacementSpan = getFormulaReferenceReplacementSpan(
    target,
    target.currentValue,
    selectionStart,
    selectionEnd,
  )
  if (replacementSpan && formulaReferencePreviewRange.value) {
    return extendRange
      ? extendFormulaReferenceBounds(formulaReferencePreviewRange.value, direction)
      : moveFormulaReferenceBounds(formulaReferencePreviewRange.value, direction)
  }

  const targetCell = getFormulaReferenceTargetCell(target)
  if (!targetCell) {
    return null
  }

  const rowIndex = clampFormulaReferenceRow(targetCell.row + direction.rowDelta)
  const columnIndex = clampFormulaReferenceColumn(targetCell.column + direction.columnDelta)
  return {
    startRow: rowIndex,
    startColumn: columnIndex,
    currentRow: rowIndex,
    currentColumn: columnIndex,
  }
}

function setFormulaReferenceTargetCaret(target: FormulaReferenceEditTarget, cursorPosition: number) {
  const input = target.kind === 'inline'
    ? getEditorTextInput(target.editor)
    : getFormulaBarNativeInput()
  input?.setSelectionRange(cursorPosition, cursorPosition)
}

function applyFormulaReferenceRangeFromKeyboard(
  target: FormulaReferenceInsertionTarget,
  bounds: FormulaReferenceRangeBounds,
) {
  const editTarget = getFormulaReferenceEditTarget(target)
  const { selectionStart, selectionEnd } = getFormulaReferenceReplacementBounds(target)
  const reference = getCellReferenceRangeLabel(
    bounds.startRow,
    bounds.startColumn,
    bounds.currentRow,
    bounds.currentColumn,
  )
  const nextValue = `${target.currentValue.slice(0, selectionStart)}${reference}${target.currentValue.slice(selectionEnd)}`
  const cursorPosition = selectionStart + reference.length

  setFormulaReferenceTargetValue(editTarget, nextValue)
  setFormulaReferenceReplacementSpan(editTarget, selectionStart, reference)
  setFormulaReferencePreviewRange(bounds)
  renderCurrentHotWithReason('formula-reference-insert')
  setFormulaReferenceTargetCaret(editTarget, cursorPosition)
}

function handleFormulaReferenceArrowKey(event: KeyboardEvent) {
  const direction = getFormulaReferenceArrowDirection(event)
  if (!direction) {
    return false
  }

  const target = getFormulaReferenceInsertionTarget()
  if (!target) {
    return false
  }

  const bounds = getFormulaReferenceKeyboardBounds(target, direction, event.shiftKey)
  if (!bounds) {
    return false
  }

  event.preventDefault()
  event.stopImmediatePropagation()
  applyFormulaReferenceRangeFromKeyboard(target, bounds)
  return true
}

function getFormulaReferenceInsertionTarget(): FormulaReferenceInsertionTarget | null {
  const editor = getActiveOpenedEditor()
  if (editor) {
    const currentValue = getActiveEditorDraft(editor)
    if (currentValue.startsWith('=')) {
      const selection = normalizeTextSelection(getEditorTextInput(editor), currentValue)
      return {
        kind: 'inline',
        editor,
        currentValue,
        ...selection,
      }
    }
  }

  if (!isFormulaReferencePickMode()) {
    return null
  }

  const currentValue = formulaBarDraft.value
  const selection = normalizeTextSelection(getFormulaBarNativeInput(), currentValue)
  return {
    kind: 'formula-bar',
    currentValue,
    ...selection,
  }
}

function isInlineFormulaReferencePickMode() {
  const editor = getActiveOpenedEditor()
  if (!editor) {
    return false
  }
  return getActiveEditorDraft(editor).startsWith('=')
}

function stopFormulaReferenceCellSelection(event: MouseEvent, controller?: CellMouseSelectionController) {
  if (controller) {
    controller.row = false
    controller.column = false
    controller.cell = false
  }
  event.preventDefault()
  event.stopImmediatePropagation()
}

function focusFormulaReferenceTarget(target: FormulaReferenceEditTarget, cursorPosition: number) {
  void nextTick(() => {
    if (target.kind === 'inline') {
      const input = getEditorTextInput(target.editor)
      input?.setSelectionRange(cursorPosition, cursorPosition)
      target.editor.focus?.()
      return
    }

    const input = getFormulaBarNativeInput()
    input?.setSelectionRange(cursorPosition, cursorPosition)
    formulaBarInputRef.value?.focus?.()
  })
}

function setFormulaReferenceTargetValue(
  target: FormulaReferenceEditTarget,
  value: string,
) {
  if (target.kind === 'inline') {
    target.editor.setValue?.(value)
    const input = getEditorTextInput(target.editor)
    if (input) {
      input.value = value
    }
    syncFormulaBarFromInlineEditor(target.editor, value)
  } else {
    formulaBarDraft.value = value
    const input = getFormulaBarNativeInput()
    if (input && input.value !== value) {
      input.value = value
    }
  }
}

function blurFormulaBarInput() {
  formulaBarFocused.value = false
  getFormulaBarNativeInput()?.blur()
}

function clearFormulaReferencePointerDownReset() {
  if (formulaReferencePointerDownResetTimer == null) {
    return
  }
  window.clearTimeout(formulaReferencePointerDownResetTimer)
  formulaReferencePointerDownResetTimer = null
}

function markFormulaReferencePointerDown() {
  formulaReferencePointerDown = true
  clearFormulaReferencePointerDownReset()
  formulaReferencePointerDownResetTimer = window.setTimeout(() => {
    formulaReferencePointerDown = false
    formulaReferencePointerDownResetTimer = null
    if (formulaBarFocused.value && document.activeElement !== getFormulaBarNativeInput()) {
      formulaBarFocused.value = false
      commitFormulaBarDraft()
    }
  }, 300)
}

function paintFormulaReferencePreview() {
  const root = sheetFrameRef.value
  if (!root) {
    return
  }

  root
    .querySelectorAll('.sheet-cell-formula-reference-preview')
    .forEach((cell) => cell.classList.remove('sheet-cell-formula-reference-preview'))

  const bounds = normalizeFormulaReferenceRangeBounds(formulaReferencePreviewRange.value)
  const hot = getHotInstance()
  if (!bounds || !hot) {
    return
  }

  for (let rowIndex = bounds.startRow; rowIndex <= bounds.endRow; rowIndex += 1) {
    for (let columnIndex = bounds.startColumn; columnIndex <= bounds.endColumn; columnIndex += 1) {
      hot.getCell(getGridRowIndex(rowIndex), columnIndex)?.classList.add('sheet-cell-formula-reference-preview')
    }
  }
}

function setFormulaReferencePreviewRange(bounds: FormulaReferenceRangeBounds | null) {
  if (areFormulaReferenceRangeBoundsEqual(formulaReferencePreviewRange.value, bounds)) {
    return
  }
  formulaReferencePreviewRange.value = bounds
  paintFormulaReferencePreview()
}

function clearFormulaReferencePreviewRange() {
  if (!formulaReferencePreviewRange.value) {
    return
  }
  setFormulaReferencePreviewRange(null)
}

function renderFormulaReferenceRange(state: FormulaReferenceRangeState) {
  const reference = getCellReferenceRangeLabel(
    state.startRow,
    state.startColumn,
    state.currentRow,
    state.currentColumn,
  )
  const nextValue = `${state.prefix}${reference}${state.suffix}`
  const referenceStart = state.prefix.length
  state.cursorPosition = referenceStart + reference.length
  setFormulaReferenceTargetValue(state.target, nextValue)
  setFormulaReferenceReplacementSpan(state.target, referenceStart, reference)
  setFormulaReferencePreviewRange({
    startRow: state.startRow,
    startColumn: state.startColumn,
    currentRow: state.currentRow,
    currentColumn: state.currentColumn,
  })
}

function beginFormulaReferenceRange(rowIndex: number, columnIndex: number) {
  const target = getFormulaReferenceInsertionTarget()
  if (!target) {
    return false
  }

  clearScheduledFormulaReferenceRangeFinish()
  const { selectionStart, selectionEnd } = getFormulaReferenceReplacementBounds(target)
  formulaReferenceRangeState = {
    target: target.kind === 'inline'
      ? { kind: 'inline', editor: target.editor }
      : { kind: 'formula-bar' },
    prefix: target.currentValue.slice(0, selectionStart),
    suffix: target.currentValue.slice(selectionEnd),
    startRow: rowIndex,
    startColumn: columnIndex,
    currentRow: rowIndex,
    currentColumn: columnIndex,
    cursorPosition: selectionStart,
  }
  window.addEventListener('mouseup', handleFormulaReferenceWindowMouseUp, true)
  renderFormulaReferenceRange(formulaReferenceRangeState)
  return true
}

function updateFormulaReferenceRange(rowIndex: number, columnIndex: number) {
  if (!formulaReferenceRangeState) {
    return
  }

  if (
    formulaReferenceRangeState.currentRow === rowIndex
    && formulaReferenceRangeState.currentColumn === columnIndex
  ) {
    return
  }

  formulaReferenceRangeState.currentRow = rowIndex
  formulaReferenceRangeState.currentColumn = columnIndex
  renderFormulaReferenceRange(formulaReferenceRangeState)
}

function finishFormulaReferenceRange(options: { restoreFocus?: boolean } = {}) {
  clearScheduledFormulaReferenceRangeFinish()
  const finishedState = formulaReferenceRangeState
  formulaReferenceRangeState = null
  window.removeEventListener('mouseup', handleFormulaReferenceWindowMouseUp, true)
  if (options.restoreFocus && finishedState) {
    focusFormulaReferenceTarget(finishedState.target, finishedState.cursorPosition)
  }
}

function handleFormulaReferenceWindowMouseUp() {
  scheduleFormulaReferenceRangeFinish({ restoreFocus: true })
}

function clearScheduledFormulaReferenceRangeFinish() {
  if (formulaReferenceRangeFinishTimer == null) {
    return
  }
  window.clearTimeout(formulaReferenceRangeFinishTimer)
  formulaReferenceRangeFinishTimer = null
}

function scheduleFormulaReferenceRangeFinish(options: { restoreFocus?: boolean } = {}) {
  clearScheduledFormulaReferenceRangeFinish()
  formulaReferenceRangeFinishTimer = window.setTimeout(() => {
    formulaReferenceRangeFinishTimer = null
    finishFormulaReferenceRange(options)
  }, 0)
}

function insertFormulaReferenceText(reference: string) {
  const target = getFormulaReferenceInsertionTarget()
  if (!target) {
    return false
  }

  const editTarget = getFormulaReferenceEditTarget(target)
  const { selectionStart, selectionEnd } = getFormulaReferenceReplacementBounds(target)
  const nextValue = `${target.currentValue.slice(0, selectionStart)}${reference}${target.currentValue.slice(selectionEnd)}`
  const cursorPosition = selectionStart + reference.length

  setFormulaReferenceTargetValue(editTarget, nextValue)
  setFormulaReferenceReplacementSpan(editTarget, selectionStart, reference)
  focusFormulaReferenceTarget(editTarget, cursorPosition)
  return true
}

function insertFormulaReferenceIntoDraft(rowIndex: number, columnIndex: number) {
  return insertFormulaReferenceText(getCellReferenceLabel(rowIndex, columnIndex))
}

function syncFormulaBarFromInlineEditor(editor: SheetActiveEditor, value: string) {
  if (typeof editor.row !== 'number' || typeof editor.col !== 'number') {
    return
  }
  const cell = createFormulaBarCellFromGridCell(editor.row, toSheetColumnIndex(editor.col))
  if (!cell) {
    return
  }
  formulaBarCell.value = cell
  formulaBarDraft.value = value
}

function syncInlineEditorToCellEditText(editor: SheetActiveEditor) {
  if (typeof editor.row !== 'number' || typeof editor.col !== 'number') {
    return
  }

  const cell = createFormulaBarCellFromGridCell(editor.row, toSheetColumnIndex(editor.col))
  if (!cell) {
    return
  }
  const rawValue = getFormulaBarCellRawValue(cell)
  const editText = getFormulaBarCellEditText(cell)
  if (editText === rawValue || getActiveEditorDraft(editor) !== rawValue) {
    return
  }

  editor.setValue?.(editText)
  const input = getEditorTextInput(editor)
  if (input) {
    input.value = editText
    input.select()
  }
}

function isEditorForFormulaBarCell(editor: SheetActiveEditor) {
  const cell = formulaBarCell.value
  if (!cell || typeof editor.row !== 'number' || typeof editor.col !== 'number') {
    return false
  }
  const editorCell = createFormulaBarCellFromGridCell(editor.row, toSheetColumnIndex(editor.col))
  return !!editorCell && editorCell.gridRow === cell.gridRow && editorCell.column === cell.column
}

function syncFormulaBarFromActiveInlineEditor() {
  const editor = getActiveOpenedEditor()
  if (!editor) {
    return false
  }

  syncFormulaBarFromInlineEditor(editor, getActiveEditorDraft(editor))
  return true
}

function clearScheduledInlineEditorFormulaBarSync() {
  if (inlineEditorFormulaBarSyncTimer == null) {
    return
  }
  window.clearTimeout(inlineEditorFormulaBarSyncTimer)
  inlineEditorFormulaBarSyncTimer = null
}

function scheduleInlineEditorFormulaBarSync() {
  clearScheduledInlineEditorFormulaBarSync()
  if (!getActiveOpenedEditor()) {
    return
  }
  inlineEditorFormulaBarSyncTimer = window.setTimeout(() => {
    inlineEditorFormulaBarSyncTimer = null
    syncFormulaBarFromActiveInlineEditor()
  }, 0)
}

function syncActiveInlineEditorFromFormulaBarDraft(value: string) {
  const richTextEditorCell = richTextContentEditor.value.cell
  const formulaCell = formulaBarCell.value
  if (
    richTextContentEditor.value.visible
    && richTextEditorCell
    && formulaCell
    && formulaCell.gridRow === richTextEditorCell.row
    && formulaCell.column === richTextEditorCell.column
    && formulaCell.documentGridRow === richTextEditorCell.documentRow
  ) {
    const previousText = richTextContentEditor.value.text
    richTextContentEditor.value = {
      ...richTextContentEditor.value,
      text: value,
      spans: transformRichTextSpansForTextChange(previousText, value, richTextContentEditor.value.spans),
    }
    focusRichTextContentEditor(Math.min(value.length, value.length))
    return
  }

  const editor = getActiveOpenedEditor()
  if (!editor || !isEditorForFormulaBarCell(editor)) {
    return
  }

  editor.setValue?.(value)
  const input = getEditorTextInput(editor)
  if (input && input.value !== value) {
    input.value = value
  }
}

function handleInlineEditorInput(event: Event) {
  const editor = getActiveOpenedEditor()
  const input = editor ? getEditorTextInput(editor) : null
  if (!editor || event.target !== input) {
    return
  }

  clearFormulaReferenceReplacementSpan()
  syncFormulaBarFromInlineEditor(editor, input.value)
  scheduleRichTextInlineToolbarSync()
}

function handleAfterBeginEditing() {
  const editor = getActiveOpenedEditor()
  if (editor) {
    closeRichTextContentEditor({ save: true })
    syncInlineEditorToCellEditText(editor)
    if (startRichTextContentEditorFromActiveEditor(editor)) {
      scheduleInlineEditorFormulaBarSync()
      scheduleRichTextInlineToolbarSync()
      return
    }
  }
  scheduleInlineEditorCellStyleSync()
  scheduleInlineEditorFormulaBarSync()
  scheduleRichTextInlineToolbarSync()
}

function isUndoShortcut(event: KeyboardEvent) {
  return (event.ctrlKey || event.metaKey)
    && !event.altKey
    && !event.shiftKey
    && event.key.toLowerCase() === 'z'
}

function isRedoShortcut(event: KeyboardEvent) {
  return (event.ctrlKey || event.metaKey)
    && !event.altKey
    && (
      (!event.shiftKey && event.key.toLowerCase() === 'y')
      || (event.shiftKey && event.key.toLowerCase() === 'z')
    )
}

function isTextEditingTarget(target: EventTarget | null) {
  return target instanceof HTMLInputElement
    || target instanceof HTMLTextAreaElement
    || (target instanceof HTMLElement && target.isContentEditable)
}

function isFormulaBarDraftSyncedWithCell() {
  const cell = formulaBarCell.value
  if (!cell) {
    return false
  }
  return formulaBarDraft.value === getFormulaBarCellEditText(cell)
}

function canRouteFormulaBarUndoRedo(event: KeyboardEvent) {
  return event.target instanceof HTMLElement
    && !!event.target.closest('.sheet-formula-input')
    && isFormulaBarDraftSyncedWithCell()
}

function handleUndoRedoShortcut(event: KeyboardEvent, options: { allowSyncedFormulaBar?: boolean } = {}) {
  const wantsUndo = isUndoShortcut(event)
  const wantsRedo = isRedoShortcut(event)
  if (!wantsUndo && !wantsRedo) {
    return false
  }

  if (getActiveOpenedEditor()) {
    return false
  }

  const routeFormulaBarShortcut = options.allowSyncedFormulaBar && canRouteFormulaBarUndoRedo(event)
  if (isTextEditingTarget(event.target) && !routeFormulaBarShortcut) {
    return false
  }

  if (wantsUndo) {
    if (!undoSheetChange()) {
      return false
    }
    event.preventDefault()
    return true
  }

  if (!redoSheetChange()) {
    return false
  }
  event.preventDefault()
  return true
}

function handleBeforeKeyDown(event: KeyboardEvent) {
  if (isSheetNavigationKey(event)) {
    markSheetPerfInput({
      kind: 'keyboard',
      key: event.key,
    })
  }

  if (shouldBlockRowMarkerKeyboardNavigation(event)) {
    event.preventDefault()
    event.stopImmediatePropagation()
    redirectSingleRowMarkerSelection()
    return false
  }
  if (handleUndoRedoShortcut(event)) {
    return false
  }
  if (handleFormulaReferenceArrowKey(event)) {
    return false
  }
  if (clearSelectedEditableDataCellsFromKeyboard(event)) {
    return false
  }
  return undefined
}

function handleAfterDocumentKeyDown(event: KeyboardEvent) {
  if (isFormulaReferenceEditingKey(event)) {
    clearFormulaReferenceReplacementSpan()
  }
  scheduleInlineEditorFormulaBarSync()
  scheduleRichTextInlineToolbarSync()
}

function handleFormulaBarKeyDown(event: KeyboardEvent) {
  if (handleUndoRedoShortcut(event, { allowSyncedFormulaBar: true })) {
    return
  }
  if (handleFormulaReferenceArrowKey(event)) {
    return
  }
  if (isFormulaReferenceEditingKey(event)) {
    clearFormulaReferenceReplacementSpan()
  }
}

function insertFormulaReferenceIntoActiveEditor(rowIndex: number, columnIndex: number) {
  return insertFormulaReferenceText(getCellReferenceLabel(rowIndex, columnIndex))
}

function commitFormulaBarDraft() {
  const cell = formulaBarCell.value
  if (!cell) {
    return
  }

  if (cell.dataRow < 0) {
    if (!canEditConfig.value) {
      syncFormulaBarDraftFromSelectedCell(true)
      clearFormulaReferenceReplacementSpan()
      clearFormulaReferencePreviewRange()
      return
    }

    const nextValue = normalizeCellValue(formulaBarDraft.value)
    if (nextValue === getFormulaBarCellRawValue(cell)) {
      formulaBarDraft.value = nextValue
      clearFormulaReferenceReplacementSpan()
      clearFormulaReferencePreviewRange()
      return
    }

    pushLocalUndoSnapshot()
    if (applySheetHeaderGridChange(cell.gridRow, cell.column, nextValue)) {
      clearEditingColumnState()
      refreshGridStructure()
      refreshFormulaDisplayState()
      void refreshComputedRowHeights()
    }
    syncFormulaBarDraftFromSelectedCell(true)
    clearFormulaReferenceReplacementSpan()
    clearFormulaReferencePreviewRange()
    renderCurrentHotWithReason('formula-bar-commit-structure')
    return
  }

  if (!canEditDataColumn(cell.column)) {
    syncFormulaBarDraftFromSelectedCell(true)
    clearFormulaReferenceReplacementSpan()
    clearFormulaReferencePreviewRange()
    return
  }

  const nextValue = normalizeCellInputValueForColumn(formulaBarDraft.value, cell.column)
  if (nextValue === getRawCellValue(cell.dataRow, cell.column)) {
    formulaBarDraft.value = getCellEditText(cell.column, nextValue)
    clearFormulaReferenceReplacementSpan()
    clearFormulaReferencePreviewRange()
    return
  }

  const hot = getHotInstance()
  if (hot) {
    hot.setDataAtCell(cell.gridRow, toHotColumnIndex(cell.column), nextValue, 'formula-bar')
  } else {
    pushLocalUndoSnapshot()
    const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
    if (!nextRows[cell.dataRow]) {
      nextRows[cell.dataRow] = createEmptyRow(columnHeaders.value.length)
    }
    nextRows[cell.dataRow][cell.column] = nextValue
    rows.value = nextRows
  }

  syncRowsFromGrid()
  syncFormulaBarDraftFromSelectedCell(true)
  clearFormulaReferenceReplacementSpan()
  clearFormulaReferencePreviewRange()
  renderCurrentHotWithReason('formula-bar-commit-value')
  void refreshComputedRowHeights()
}

function setFormulaBarGridCell(gridRowIndex: number, columnIndex: number) {
  const nextCell = createFormulaBarCellFromGridCell(gridRowIndex, columnIndex)
  if (!nextCell) {
    clearFormulaBarSelection()
    return
  }

  if (formulaBarFocused.value && !isSameFormulaBarCell(nextCell.gridRow, nextCell.column)) {
    commitFormulaBarDraft()
  }

  formulaBarCell.value = nextCell
  scheduleFormulaBarDraftFromSelectedCell(true)
}

function updateFormulaBarDraft(value: string) {
  if (!canEditFormulaBarCell()) {
    syncFormulaBarDraftFromSelectedCell(true)
    return
  }
  clearFormulaReferenceReplacementSpan()
  formulaBarDraft.value = value
  syncActiveInlineEditorFromFormulaBarDraft(value)
}

function handleFormulaBarFocus() {
  clearScheduledFormulaBarDraftSync()
  syncFormulaBarDraftFromSelectedCell(true)
  formulaBarFocused.value = true
}

function handleFormulaBarBlur() {
  if (formulaReferencePointerDown) {
    return
  }
  formulaBarFocused.value = false
  commitFormulaBarDraft()
}

function resetFormulaBarDraft() {
  clearFormulaReferenceReplacementSpan()
  syncFormulaBarDraftFromSelectedCell(true)
}

function commitFormulaBarDraftAndExit() {
  commitFormulaBarDraft()
  blurFormulaBarInput()
}

function resetFormulaBarDraftAndExit() {
  resetFormulaBarDraft()
  clearFormulaReferencePreviewRange()
  blurFormulaBarInput()
}

function handleAfterSelection(row: number, hotColumn: number) {
  const inputTiming = consumeSheetPerfInputMarker()
  const trace = startSheetPerfTrace('selection.after', {
    row,
    hotColumn,
    waitMs: inputTiming?.waitMs,
    detail: inputTiming
      ? {
          inputKind: inputTiming.marker.kind,
          inputKey: inputTiming.marker.key,
          inputButton: inputTiming.marker.button,
          inputRow: inputTiming.marker.row,
          inputHotColumn: inputTiming.marker.hotColumn,
        }
      : undefined,
  })
  const finishPerf = (exit: string, detail: SheetPerfLogContext = {}) => {
    const cell = formulaBarCell.value
    trace?.finish({
      exit,
      formulaBarFocused: formulaBarFocused.value,
      address: getSheetPerfCellAddress(cell),
      dataRow: cell?.dataRow,
      column: cell?.column,
      documentGridRow: cell?.documentGridRow,
      ...detail,
    })
  }

  refreshContextMenuFallbackSelectionState()
  trace?.mark('contextMenuSelection')
  if (deferredCellSelectionState) {
    finishPerf('deferred')
    return
  }
  if (hotColumn >= 0 && isSingleRowMarkerCellSelection()) {
    trace?.mark('rowMarkerRedirect')
    redirectSingleRowMarkerSelection()
    finishPerf('rowMarkerRedirect')
    return
  }
  const column = hotColumn >= 0 ? toSheetColumnIndex(hotColumn) : hotColumn
  trace?.mark('resolveColumn')
  if (hotColumn >= 0 && column < 0) {
    clearSheetHeaderSelection()
    trace?.mark('clearHeader')
    clearFormulaBarSelection()
    trace?.mark('clearFormulaBar')
    syncColumnMarkerSelection()
    trace?.mark('columnMarker')
    finishPerf('invalidHotColumn', { column })
    return
  }
  if (isSheetHeaderGridRow(row) && column >= 0) {
    const anchor = getMergeAnchorForGridCell(row, column)
    const headerLevel = getSheetHeaderGridLevel(anchor.row)
    trace?.mark('headerAnchor')
    if (!isSheetHeaderCellSelected(anchor.column, headerLevel)) {
      selectedSheetHeaderCell.value = { column: anchor.column, headerLevel }
    }
    trace?.mark('headerState')
    setFormulaBarGridCell(anchor.row, anchor.column)
    trace?.mark('formulaBar')
    syncColumnMarkerSelection()
    trace?.mark('columnMarker')
    if (shouldRealignOverlayForSelection(row, column)) {
      scheduleSheetOverlayAlignment()
      trace?.mark('overlayAlignment')
    }
    finishPerf('header', {
      row: anchor.row,
      column: anchor.column,
      documentGridRow: anchor.documentRow,
    })
    return
  }
  clearSheetHeaderSelection()
  trace?.mark('clearHeader')
  if (formulaReferenceRangeState) {
    syncColumnMarkerSelection()
    trace?.mark('columnMarker')
    finishPerf('formulaReferenceRange', { column })
    return
  }

  const dataRow = row >= 0 ? getDataRowIndex(row) : -1
  trace?.mark('resolveDataRow')
  if (formulaReferencePointerDown && dataRow >= 0 && column >= 0 && isFormulaReferencePickMode()) {
    clearFormulaReferencePointerDownReset()
    formulaReferencePointerDown = false
    const anchor = getMergeAnchorForGridCell(row, column)
    trace?.mark('referenceAnchor')
    insertFormulaReferenceIntoDraft(getDataRowIndex(anchor.row), anchor.column)
    trace?.mark('insertFormulaReference')
    syncColumnMarkerSelection()
    trace?.mark('columnMarker')
    finishPerf('formulaReferencePick', {
      row: anchor.row,
      column: anchor.column,
      dataRow: getDataRowIndex(anchor.row),
      documentGridRow: anchor.documentRow,
    })
    return
  }

  clearFormulaReferencePointerDownReset()
  formulaReferencePointerDown = false
  clearFormulaReferencePreviewRange()
  trace?.mark('clearFormulaReference')
  if (row >= 0 && column >= 0) {
    const anchor = getMergeAnchorForGridCell(row, column)
    trace?.mark('cellAnchor')
    setFormulaBarGridCell(anchor.row, anchor.column)
    trace?.mark('formulaBar')
    if (shouldRealignOverlayForSelection(row, column)) {
      scheduleSheetOverlayAlignment()
      trace?.mark('overlayAlignment')
    }
  } else {
    clearFormulaBarSelection()
    trace?.mark('clearFormulaBar')
  }
  syncColumnMarkerSelection()
  trace?.mark('columnMarker')
  finishPerf(row >= 0 && column >= 0 ? 'cell' : 'cleared', { column })
}

function handleAfterDeselect() {
  closeRichTextContentEditor({ save: true })
  clearFormulaBarSelection()
  clearColumnMarkerSelection()
  clearRowMarkerSelectionAnchor()
  clearSheetHeaderSelection()
  hasContextMenuFallbackSelection.value = false
  hideRichTextInlineToolbar({ force: true })
}

function getSingleSelectedDataCell() {
  const selection = getHotInstance()?.getSelectedLast()
  if (!selection) {
    return null
  }

  const startRow = Math.min(selection[0], selection[2])
  const endRow = Math.max(selection[0], selection[2])
  const columnRange = getSheetColumnRangeFromHotRange(selection[1], selection[3])
  if (!columnRange) {
    return null
  }
  const startColumn = columnRange.start
  const endColumn = columnRange.end
  const anchor = getMergeAnchorForGridCell(startRow, startColumn)
  const dataRow = getDataRowIndex(anchor.row)
  if (
    dataRow < 0
    || startColumn < 0
    || startRow !== endRow
    || startColumn !== endColumn
  ) {
    return null
  }

  return {
    row: dataRow,
    column: anchor.column,
    documentRow: getDocumentRowIndex(dataRow),
  }
}

function getSelectedDataCells(): SelectedDataCell[] {
  const hot = getHotInstance()
  const selections = hot?.getSelected?.() as number[][] | undefined
  if (!selections?.length || rows.value.length <= 0 || columnHeaders.value.length <= 0) {
    return []
  }

  const cells: SelectedDataCell[] = []
  const seen = new Set<string>()
  for (const selection of selections) {
    if (!Array.isArray(selection) || selection.length < 4) {
      continue
    }

    const startRow = Math.max(getDataRowIndex(Math.min(selection[0], selection[2])), 0)
    const endRow = Math.min(getDataRowIndex(Math.max(selection[0], selection[2])), rows.value.length - 1)
    const columnRange = getSheetColumnRangeFromHotRange(selection[1], selection[3])
    if (!columnRange) {
      continue
    }
    const startColumn = columnRange.start
    const endColumn = columnRange.end
    if (startRow > endRow || startColumn > endColumn) {
      continue
    }

    for (let row = startRow; row <= endRow; row += 1) {
      const documentRow = getDocumentRowIndex(row)
      for (let column = startColumn; column <= endColumn; column += 1) {
        const key = createCellMetaKey(documentRow, column)
        if (seen.has(key)) {
          continue
        }
        seen.add(key)
        cells.push({ row, column, documentRow })
      }
    }
  }

  return cells
}

function getSingleSelectedSheetCell() {
  const cells = getSelectedSheetCells()
  return cells.length === 1 ? cells[0] : null
}

function getSelectedSheetCells(): SelectedSheetCell[] {
  const hot = getHotInstance()
  const selections = hot?.getSelected?.() as number[][] | undefined
  if (!selections?.length || sheetGridRows.value.length <= 0 || columnHeaders.value.length <= 0) {
    return []
  }

  const cells: SelectedSheetCell[] = []
  const seen = new Set<string>()
  for (const selection of selections) {
    if (!Array.isArray(selection) || selection.length < 4) {
      continue
    }

    const startRow = Math.max(Math.min(selection[0], selection[2]), 0)
    const endRow = Math.min(Math.max(selection[0], selection[2]), sheetGridRows.value.length - 1)
    const columnRange = getSheetColumnRangeFromHotRange(selection[1], selection[3])
    if (!columnRange) {
      continue
    }
    const startColumn = columnRange.start
    const endColumn = columnRange.end
    if (startRow > endRow || startColumn > endColumn) {
      continue
    }

    for (let row = startRow; row <= endRow; row += 1) {
      for (let column = startColumn; column <= endColumn; column += 1) {
        const anchor = getMergeAnchorForGridCell(row, column)
        const key = createCellMetaKey(anchor.documentRow, anchor.column)
        if (seen.has(key)) {
          continue
        }
        seen.add(key)
        cells.push({ row: anchor.row, column: anchor.column, documentRow: anchor.documentRow })
      }
    }
  }

  return normalizeSheetCellsToMergeAnchors(cells)
}

function hasSingleDataCellSelection() {
  return !!getSingleSelectedDataCell()
}

function hasDataCellSelection() {
  return getSelectedDataCells().length > 0
}

function hasSheetCellSelection() {
  return getSelectedSheetCells().length > 0
}

function hasSingleSheetCellSelection() {
  return !!getSingleSelectedSheetCell()
}

function getSelectedGridCellBounds() {
  const selection = getHotInstance()?.getSelectedLast()
  if (!selection) {
    return null
  }
  const startRow = Math.min(selection[0], selection[2])
  const endRow = Math.max(selection[0], selection[2])
  const columnRange = getSheetColumnRangeFromHotRange(selection[1], selection[3])
  if (endRow < 0 || !columnRange) {
    return null
  }
  return {
    startRow: Math.max(startRow, 0),
    endRow: Math.min(endRow, sheetGridRows.value.length - 1),
    startColumn: columnRange.start,
    endColumn: columnRange.end,
  }
}

function getSelectedDocumentCellBounds() {
  const bounds = getSelectedGridCellBounds()
  if (!bounds || bounds.startRow > bounds.endRow || bounds.startColumn > bounds.endColumn) {
    return null
  }
  return {
    startRow: getDocumentGridRowIndex(bounds.startRow),
    endRow: getDocumentGridRowIndex(bounds.endRow),
    startColumn: bounds.startColumn,
    endColumn: bounds.endColumn,
  }
}

function doMergedCellsIntersectRange(
  cell: SheetMergedCell,
  range: { startRow: number; endRow: number; startColumn: number; endColumn: number },
) {
  return (
    cell.row <= range.endRow
    && cell.row + cell.rowspan - 1 >= range.startRow
    && cell.col <= range.endColumn
    && cell.col + cell.colspan - 1 >= range.startColumn
  )
}

function selectionCrossesDataStart(range: { startRow: number; endRow: number }) {
  return range.startRow < sheetHeaderRowCount.value && range.endRow >= sheetHeaderRowCount.value
}

function getMergedCellsDocumentRowCount() {
  return Math.max(sheetHeaderRowCount.value + totalRowCount.value, sheetHeaderRowCount.value + rows.value.length, sheetGridRows.value.length)
}

function canMergeSelectedCells() {
  if (isWholeRowSelection()) {
    return false
  }

  const range = getSelectedDocumentCellBounds()
  if (!range) {
    return false
  }
  if (range.startRow === range.endRow && range.startColumn === range.endColumn) {
    return false
  }
  if (selectionCrossesDataStart(range)) {
    return false
  }
  return !normalizeMergedCells(
    mergedCells.value,
    getMergedCellsDocumentRowCount(),
    columnHeaders.value.length,
  ).some((cell) => doMergedCellsIntersectRange(cell, range))
}

function rangeFullyContainsMergedCell(
  range: { startRow: number; endRow: number; startColumn: number; endColumn: number },
  cell: SheetMergedCell,
) {
  return (
    range.startRow <= cell.row
    && range.endRow >= cell.row + cell.rowspan - 1
    && range.startColumn <= cell.col
    && range.endColumn >= cell.col + cell.colspan - 1
  )
}

function rangePartiallyIntersectsMergedCells(range: { startRow: number; endRow: number; startColumn: number; endColumn: number }) {
  return normalizeCurrentMergedCells().some((cell) => (
    doMergedCellsIntersectRange(cell, range)
    && !rangeFullyContainsMergedCell(range, cell)
  ))
}

function mergeSelectedCells() {
  if (!ensureCanEditConfig() || !canMergeSelectedCells()) {
    return
  }
  commitPendingSheetGridEdit()
  const range = getSelectedDocumentCellBounds()
  if (!range) {
    return
  }
  const nextCell: SheetMergedCell = {
    row: range.startRow,
    col: range.startColumn,
    rowspan: range.endRow - range.startRow + 1,
    colspan: range.endColumn - range.startColumn + 1,
  }
  const undoEntry = createLocalUndoEntry()
  const anchorSynced = syncMergedCellAnchorFromVisibleGrid(nextCell)
  if (!anchorSynced) {
    suppressNextRemoteSaveWatcher = true
  }
  mergedCells.value = normalizeMergedCells(
    [...mergedCells.value, nextCell],
    getMergedCellsDocumentRowCount(),
    columnHeaders.value.length,
  )
  refreshGridStructure()
  if (anchorSynced) {
    refreshFormulaDisplayState()
  }
  pushLocalUndoEntry(undoEntry)
  if (anchorSynced) {
    scheduleRemoteSave(0)
  } else {
    queueImmediateMergePatchSave([{
      op: 'merge-cells',
      row: nextCell.row,
      col: nextCell.col,
      rowspan: nextCell.rowspan,
      colspan: nextCell.colspan,
    }])
  }
}

function getSelectedMergedCells() {
  const range = getSelectedDocumentCellBounds()
  if (!range) {
    return []
  }
  return normalizeMergedCells(
    mergedCells.value,
    getMergedCellsDocumentRowCount(),
    columnHeaders.value.length,
  ).filter((cell) => doMergedCellsIntersectRange(cell, range))
}

function hasSelectedMergedCell() {
  return getSelectedMergedCells().length > 0
}

function setSheetCellRawValueAtDocumentCell(documentRow: number, columnIndex: number, value: string) {
  const gridRow = getCurrentGridRowIndexFromDocumentRow(documentRow)
  if (gridRow < 0 || columnIndex < 0 || columnIndex >= columnHeaders.value.length) {
    return false
  }

  if (gridRow < sheetHeaderRowCount.value) {
    const changed = applySheetHeaderGridChange(gridRow, columnIndex, value)
    if (changed) {
      setEntityCellRawValue(documentRow, columnIndex, value)
    }
    return changed
  }

  const dataRow = getDataRowIndex(gridRow)
  if (dataRow < 0 || dataRow >= rows.value.length) {
    return false
  }

  const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
  if (!nextRows[dataRow]) {
    nextRows[dataRow] = createEmptyRow(columnHeaders.value.length)
  }
  nextRows[dataRow][columnIndex] = normalizeCellInputValueForColumn(value, columnIndex)
  rows.value = nextRows
  setEntityCellRawValue(documentRow, columnIndex, nextRows[dataRow][columnIndex])
  return true
}

function syncMergedCellAnchorFromVisibleGrid(cell: SheetMergedCell) {
  const gridRow = getCurrentGridRowIndexFromDocumentRow(cell.row)
  if (gridRow < 0 || cell.col < 0 || cell.col >= columnHeaders.value.length) {
    return false
  }

  const visibleValue = (
    getLiveGridCellRawValue(gridRow, cell.col)
    || getGridCellRawValue(gridRow, cell.col)
    || getGridCellRenderSourceValue(gridRow, cell.col)
    || inferBlankHeaderMergeLabel(sheetGridRows.value, columnHeaders.value, cell, columnHeaderLevel.value)
  )
  if (!visibleValue) {
    return false
  }

  return setSheetCellRawValueAtDocumentCell(cell.row, cell.col, visibleValue)
}

function unmergeSelectedCells() {
  if (!ensureCanEditConfig()) {
    return
  }
  commitPendingSheetGridEdit()
  const selected = getSelectedMergedCells()
  if (!selected.length) {
    return
  }
  const undoEntry = createLocalUndoEntry()
  let anchorSynced = false
  selected.forEach((cell) => {
    anchorSynced = syncMergedCellAnchorFromVisibleGrid(cell) || anchorSynced
  })
  const selectedKeys = new Set(selected.map((cell) => `${cell.row}:${cell.col}`))
  if (!anchorSynced) {
    suppressNextRemoteSaveWatcher = true
  }
  mergedCells.value = normalizeMergedCells(
    mergedCells.value.filter((cell) => !selectedKeys.has(`${cell.row}:${cell.col}`)),
    getMergedCellsDocumentRowCount(),
    columnHeaders.value.length,
  )
  refreshGridStructure()
  pushLocalUndoEntry(undoEntry)
  if (anchorSynced) {
    refreshFormulaDisplayState()
    scheduleRemoteSave(0)
  } else {
    queueImmediateMergePatchSave(selected.map((cell): NoteSheetPatchOperation => ({
      op: 'unmerge-cells',
      row: cell.row,
      col: cell.col,
    })))
  }
}

function getCellMetaAt(documentRow: number, columnIndex: number) {
  return mergeCellMetaEntries(
    cellMeta.value[createCellMetaKey(documentRow, columnIndex)] ?? null,
    getEntityCellMeta(getEntityCellAt(documentRow, columnIndex)),
  )
}

function getCellLinkAt(documentRow: number, columnIndex: number) {
  if (documentRow >= 0 && documentRow < sheetHeaderRowCount.value) {
    const headerRow = sheetGridRows.value[documentRow]
    const inlineLink = Array.isArray(headerRow) ? normalizeCellLink(headerRow[columnIndex]) : null
    if (inlineLink) {
      return inlineLink
    }
  }
  return getCellMetaAt(documentRow, columnIndex)?.link ?? null
}

function getCellActionAt(documentRow: number, columnIndex: number) {
  const action = getCellMetaAt(documentRow, columnIndex)?.action ?? null
  if (!action || action.type === SHEET_CELL_ACTION_ATTENDANCE_COURSE_UPDATE_DATA) {
    return null
  }
  return isSheetCellActionAllowedAt(action, documentRow, columnIndex) ? action : null
}

function getCellStyleAt(documentRow: number, columnIndex: number) {
  return getCellMetaAt(documentRow, columnIndex)?.style ?? null
}

function getCellFormatTypeAt(documentRow: number, columnIndex: number): CellFormatType {
  const meta = getCellMetaAt(documentRow, columnIndex)
  return meta?.cell_type === 'rich_text' || meta?.rich_text ? 'rich_text' : 'normal'
}

function isRichTextCellAt(documentRow: number, columnIndex: number) {
  return getCellFormatTypeAt(documentRow, columnIndex) === 'rich_text'
}

function getCellRichTextAt(documentRow: number, columnIndex: number, text: string) {
  if (isFormulaExpression(text)) {
    return null
  }
  return normalizeRichTextForText(getCellMetaAt(documentRow, columnIndex)?.rich_text, text)
}

function hasCellRichTextAt(documentRow: number, columnIndex: number) {
  return !!getCellMetaAt(documentRow, columnIndex)?.rich_text
}

function updateCellMetaEntry(
  documentRow: number,
  columnIndex: number,
  updater: (entry: SheetCellMeta) => SheetCellMeta,
): SheetCellMetaPatchResult | null {
  const anchor = getMergeAnchorForDocumentCell(documentRow, columnIndex)
  const targetRow = anchor.documentRow
  const targetColumn = anchor.column
  const nextMeta = { ...cellMeta.value }
  const key = createCellMetaKey(targetRow, targetColumn)
  const expectedEntry = normalizeCellMetaEntry(nextMeta[key])
  const nextEntry = normalizeCellMetaEntry(updater({ ...(nextMeta[key] ?? {}) }))
  updateEntityCellEntry(targetRow, targetColumn, (entry) => {
    const currentMeta = getEntityCellMeta(entry) ?? nextMeta[key] ?? {}
    const updatedMeta = normalizeCellMetaEntry(updater({ ...currentMeta }))
    return replaceEntityCellMeta(entry, updatedMeta)
  })
  if (nextEntry) {
    nextMeta[key] = nextEntry
  } else {
    delete nextMeta[key]
  }
  cellMeta.value = normalizeCellMetaMap(nextMeta, columnHeaders.value.length)
  renderCurrentHotWithReason('cell-meta-set')
  return {
    documentRow: targetRow,
    column: targetColumn,
    expectedMeta: expectedEntry,
    meta: nextEntry,
  }
}

function setCellLink(documentRow: number, columnIndex: number, url: string) {
  const normalizedUrl = normalizeHyperlinkUrl(url)
  return updateCellMetaEntry(documentRow, columnIndex, (entry) => {
    const nextEntry = { ...entry }
    if (normalizedUrl) {
      nextEntry.link = { url: normalizedUrl }
    } else {
      delete nextEntry.link
    }
    return nextEntry
  })
}

function setColumnHeaderLink(columnIndex: number, url: string) {
  const header = columnHeaders.value[columnIndex]
  if (!header) {
    return
  }

  const normalizedLink = normalizeCellLink({ url })
  const nextConfigs = { ...columnConfigs.value }
  const nextConfig: SheetColumnConfig = { ...(nextConfigs[header] ?? {}) }
  if (normalizedLink) {
    nextConfig.header_link = normalizedLink
  } else {
    delete nextConfig.header_link
  }
  nextConfigs[header] = nextConfig
  columnConfigs.value = normalizeColumnConfigs(nextConfigs, columnHeaders.value)
  refreshGridStructure()
}

function setCellStyle(documentRow: number, columnIndex: number, styleSource: unknown) {
  const normalizedStyle = normalizeCellStyle(styleSource)
  return updateCellMetaEntry(documentRow, columnIndex, (entry) => {
    const nextEntry = { ...entry }
    if (normalizedStyle) {
      nextEntry.style = normalizedStyle
    } else {
      delete nextEntry.style
    }
    return nextEntry
  })
}

function setCellRichText(documentRow: number, columnIndex: number, richTextSource: unknown, text: string) {
  const normalizedRichText = isFormulaExpression(text)
    ? null
    : normalizeRichTextForText(richTextSource, text)
  return updateCellMetaEntry(documentRow, columnIndex, (entry) => {
    const nextEntry = { ...entry }
    if (normalizedRichText) {
      nextEntry.cell_type = 'rich_text'
      nextEntry.rich_text = normalizedRichText
    } else {
      delete nextEntry.rich_text
    }
    return nextEntry
  })
}

function clearCellRichText(documentRow: number, columnIndex: number) {
  if (!hasCellRichTextAt(documentRow, columnIndex)) {
    return null
  }
  return updateCellMetaEntry(documentRow, columnIndex, (entry) => {
    const nextEntry = { ...entry }
    delete nextEntry.rich_text
    return nextEntry
  })
}

function clearCellRichTextFormat(documentRow: number, columnIndex: number) {
  const meta = getCellMetaAt(documentRow, columnIndex)
  if (!meta?.cell_type && !meta?.rich_text) {
    return null
  }
  return updateCellMetaEntry(documentRow, columnIndex, (entry) => {
    const nextEntry = { ...entry }
    delete nextEntry.cell_type
    delete nextEntry.rich_text
    return nextEntry
  })
}

function updateCellMetaEntries(
  cells: SelectedSheetCell[],
  updater: (entry: SheetCellMeta, cell: SelectedSheetCell) => SheetCellMeta,
): SheetCellMetaPatchResult[] {
  const anchorCells = normalizeSheetCellsToMergeAnchors(cells)
  if (!anchorCells.length) {
    return []
  }

  const nextMeta = { ...cellMeta.value }
  const results: SheetCellMetaPatchResult[] = []
  anchorCells.forEach((cell) => {
    const key = createCellMetaKey(cell.documentRow, cell.column)
    const expectedEntry = normalizeCellMetaEntry(nextMeta[key])
    const nextEntry = normalizeCellMetaEntry(updater({ ...(nextMeta[key] ?? {}) }, cell))
    updateEntityCellEntry(cell.documentRow, cell.column, (entry) => {
      const currentMeta = getEntityCellMeta(entry) ?? nextMeta[key] ?? {}
      const updatedMeta = normalizeCellMetaEntry(updater({ ...currentMeta }, cell))
      return replaceEntityCellMeta(entry, updatedMeta)
    })
    if (nextEntry) {
      nextMeta[key] = nextEntry
    } else {
      delete nextMeta[key]
    }
    results.push({
      documentRow: cell.documentRow,
      column: cell.column,
      expectedMeta: expectedEntry,
      meta: nextEntry,
    })
  })
  cellMeta.value = normalizeCellMetaMap(nextMeta, columnHeaders.value.length)
  renderCurrentHotWithReason('cell-meta-batch-set')
  return results
}

function getCommonSelectedCellStyle(cells: SelectedSheetCell[], field: SheetCellStyleField) {
  if (!cells.length) {
    return ''
  }

  const firstValue = getCellStyleAt(cells[0].documentRow, cells[0].column)?.[field] ?? ''
  const hasMixedValue = cells.some((cell) => (
    (getCellStyleAt(cell.documentRow, cell.column)?.[field] ?? '') !== firstValue
  ))
  return hasMixedValue ? '' : firstValue
}

function getCommonSelectedCellFormatType(cells: SelectedSheetCell[]) {
  if (!cells.length) {
    return ''
  }

  const firstValue = getCellFormatTypeAt(cells[0].documentRow, cells[0].column)
  const hasMixedValue = cells.some((cell) => (
    getCellFormatTypeAt(cell.documentRow, cell.column) !== firstValue
  ))
  return hasMixedValue ? '' : firstValue
}

function cloneCellStyle(style: SheetCellStyle | null | undefined) {
  return normalizeCellStyle(style ? { ...style } : null)
}

function getBaseCellStyleForCopy(cell: SelectedSheetCell) {
  const headerStyle = cell.row >= 0 && cell.row < nestedHeaderStyleRows.value.length
    ? nestedHeaderStyleRows.value[cell.row]?.[cell.column] ?? null
    : null
  const explicitStyle = getCellStyleAt(cell.documentRow, cell.column)

  if (!headerStyle) {
    const header = columnHeaders.value[cell.column]
    const columnFontFamily = header
      ? getColumnFontFamilyFromConfig(columnConfigs.value[header])
      : 'default'
    const columnFontSize = header
      ? getColumnFontSizeFromConfig(columnConfigs.value[header])
      : DEFAULT_COLUMN_FONT_SIZE
    const inheritedStyle: SheetCellStyle = {}
    if (columnFontFamily !== 'default') {
      inheritedStyle.font_family = columnFontFamily
    }
    if (columnFontSize !== DEFAULT_COLUMN_FONT_SIZE) {
      inheritedStyle.font_size = columnFontSize
    }
    return normalizeCellStyle({
      ...inheritedStyle,
      ...(explicitStyle ?? {}),
    })
  }
  return normalizeCellStyle({
    ...headerStyle,
    ...(explicitStyle ?? {}),
  })
}

function hasCopiedCellFormat() {
  return copiedCellFormat.value !== null
}

function copySelectedCellFormat() {
  const cell = getSingleSelectedSheetCell()
  if (!cell) {
    return
  }

  copiedCellFormat.value = {
    cell_type: getCellFormatTypeAt(cell.documentRow, cell.column),
    style: getBaseCellStyleForCopy(cell),
  }
  ElMessage.success('已复制格式')
}

function pasteCellFormatToSelectedCells() {
  if (!ensureCanEditConfig()) {
    return
  }

  const format = copiedCellFormat.value
  if (!format) {
    ElMessage.warning('请先复制格式')
    return
  }

  const cells = getSelectedSheetCells()
  if (!cells.length) {
    return
  }

  const copiedStyle = cloneCellStyle(format.style)
  const copiedCellType = format.cell_type
  const rejectedKeys = new Set<string>()
  if (copiedCellType === 'rich_text') {
    normalizeSheetCellsToMergeAnchors(cells).forEach((cell) => {
      if (!canUseRichTextFormatForCell(cell)) {
        rejectedKeys.add(createCellMetaKey(cell.documentRow, cell.column))
      }
    })
  }
  const undoEntry = createLocalUndoEntry()
  const metaPatchResults = updateCellMetaEntries(cells, (entry, cell) => {
    const nextEntry = { ...entry }
    const key = createCellMetaKey(cell.documentRow, cell.column)
    if (copiedCellType === 'rich_text' && !rejectedKeys.has(key)) {
      nextEntry.cell_type = 'rich_text'
    } else {
      delete nextEntry.cell_type
      delete nextEntry.rich_text
    }
    if (copiedStyle) {
      nextEntry.style = { ...copiedStyle }
    } else {
      delete nextEntry.style
    }
    return nextEntry
  })
  pushLocalUndoEntry(undoEntry)
  queueImmediateCellMetaPatchSave(metaPatchResults)
  if (rejectedKeys.size) {
    ElMessage.warning('公式或动作单元格不支持富文本类型，已跳过')
  }
  ElMessage.success(cells.length > 1 ? '已粘贴格式到选区' : '已粘贴格式')
}

function getRichTextTargetRange(target: RichTextInlineToolbarTarget | null) {
  if (!target) {
    return null
  }
  const textLength = target.text.length
  const start = Math.max(0, Math.min(target.selectionStart, target.selectionEnd, textLength))
  const end = Math.max(0, Math.min(Math.max(target.selectionStart, target.selectionEnd), textLength))
  return start < end ? { start, end } : null
}

function isEditorForSheetCell(editor: SheetActiveEditor, cell: SelectedSheetCell) {
  if (typeof editor.row !== 'number' || typeof editor.col !== 'number') {
    return false
  }
  const column = toSheetColumnIndex(editor.col)
  if (column < 0) {
    return false
  }
  const anchor = getMergeAnchorForGridCell(editor.row, column)
  return anchor.row === cell.row
    && anchor.column === cell.column
    && anchor.documentRow === cell.documentRow
}

function getRichTextContentEditorTarget() {
  const state = richTextContentEditor.value
  const cell = state.cell
  if (!state.visible || !cell || !canEditCellRichTextTarget(cell)) {
    return null
  }

  const selection = getRichTextContentEditorSelectionOffsets()
  if (!selection) {
    return null
  }

  const target: RichTextInlineToolbarTarget = {
    cell,
    text: state.text,
    selectionStart: selection.selectionStart,
    selectionEnd: selection.selectionEnd,
    scope: 'selection',
  }
  return getRichTextTargetRange(target) ? target : null
}

function getRichTextInlineEditorTarget() {
  const editor = getActiveOpenedEditor()
  if (!editor || typeof editor.row !== 'number' || typeof editor.col !== 'number') {
    return null
  }

  const column = toSheetColumnIndex(editor.col)
  if (column < 0) {
    return null
  }

  const input = getEditorTextInput(editor)
  if (!input) {
    return null
  }

  const anchor = getMergeAnchorForGridCell(editor.row, column)
  const cell: SelectedSheetCell = {
    row: anchor.row,
    column: anchor.column,
    documentRow: anchor.documentRow,
  }
  if (!canEditCellRichTextTarget(cell)) {
    return null
  }

  const text = getActiveEditorDraft(editor)
  if (isFormulaExpression(text)) {
    return null
  }

  const selection = normalizeTextSelection(input, text)
  const target: RichTextInlineToolbarTarget = {
    cell,
    text,
    selectionStart: selection.selectionStart,
    selectionEnd: selection.selectionEnd,
    scope: 'selection',
  }
  return getRichTextTargetRange(target) ? target : null
}

function getSelectedRichTextToolbarCellTarget() {
  const cell = getSelectedRichTextCellTarget()
  if (!cell || !canEditCellRichTextTarget(cell)) {
    return null
  }

  const text = getCellRawTextForRichText(cell)
  if (!text || isFormulaExpression(text)) {
    return null
  }

  return {
    cell,
    text,
    selectionStart: 0,
    selectionEnd: text.length,
    scope: 'cell',
  } satisfies RichTextInlineToolbarTarget
}

function getRichTextInlineToolbarPosition(element: HTMLElement, anchor?: { x: number; y: number }) {
  const rect = element.getBoundingClientRect()
  const toolbarWidth = 260
  const toolbarHeight = 40
  const anchorX = anchor?.x ?? rect.left
  const anchorY = anchor?.y ?? rect.top
  const x = Math.max(8, Math.min(anchorX, window.innerWidth - toolbarWidth - 8))
  const preferredY = anchor ? anchorY - toolbarHeight - 8 : rect.top - toolbarHeight - 8
  const fallbackY = anchor ? anchorY + 8 : rect.bottom + 8
  const y = preferredY >= 8
    ? preferredY
    : Math.min(fallbackY, window.innerHeight - toolbarHeight - 8)
  return { x, y: Math.max(8, y) }
}

function getRichTextInlineToolbarPositionFromPoint(x: number, y: number) {
  const toolbarWidth = 260
  const toolbarHeight = 40
  const left = Math.max(8, Math.min(x, window.innerWidth - toolbarWidth - 8))
  const preferredTop = y - toolbarHeight - 8
  const fallbackTop = y + 8
  const top = preferredTop >= 8
    ? preferredTop
    : Math.min(fallbackTop, window.innerHeight - toolbarHeight - 8)
  return { x: left, y: Math.max(8, top) }
}

function hideRichTextInlineToolbar(options: { force?: boolean } = {}) {
  if (!options.force && activeRichTextInlineToolbarColorField.value) {
    return
  }
  richTextInlineToolbar.value = {
    visible: false,
    x: 0,
    y: 0,
    target: null,
  }
  activeRichTextInlineToolbarColorField.value = null
}

function updateRichTextInlineToolbarFromActiveEditor(anchor?: { x: number; y: number }) {
  const contentEditorTarget = getRichTextContentEditorTarget()
  const contentEditor = richTextContentEditorRef.value
  if (contentEditorTarget && contentEditor) {
    const position = getRichTextInlineToolbarPosition(contentEditor, anchor)
    richTextInlineToolbar.value = {
      visible: true,
      x: position.x,
      y: position.y,
      target: contentEditorTarget,
    }
    return
  }

  const target = getRichTextInlineEditorTarget()
  const editor = getActiveOpenedEditor()
  const input = editor ? getEditorTextInput(editor) : null
  if (!target || !input) {
    if (richTextInlineToolbar.value.target?.scope === 'cell') {
      return
    }
    hideRichTextInlineToolbar()
    return
  }

  const position = getRichTextInlineToolbarPosition(input, anchor)
  richTextInlineToolbar.value = {
    visible: true,
    x: position.x,
    y: position.y,
    target,
  }
}

function showRichTextInlineToolbarFromContextMenu(event: MouseEvent) {
  const target = getRichTextContentEditorTarget() ?? getRichTextInlineEditorTarget() ?? getSelectedRichTextToolbarCellTarget()
  if (!target) {
    hideRichTextInlineToolbar()
    return
  }

  const position = getRichTextInlineToolbarPositionFromPoint(event.clientX, event.clientY)
  richTextInlineToolbar.value = {
    visible: true,
    x: position.x,
    y: position.y,
    target,
  }
}

function scheduleRichTextInlineToolbarSync() {
  void nextTick(() => {
    updateRichTextInlineToolbarFromActiveEditor()
  })
}

function getRichTextInlineToolbarApplyTarget() {
  const contentEditorTarget = getRichTextContentEditorTarget()
  if (contentEditorTarget) {
    return contentEditorTarget
  }

  const currentTarget = getRichTextInlineEditorTarget()
  if (currentTarget) {
    return currentTarget
  }

  const storedTarget = richTextInlineToolbar.value.target
  if (!storedTarget || !canEditCellRichTextTarget(storedTarget.cell) || !getRichTextTargetRange(storedTarget)) {
    return null
  }
  return storedTarget
}

function commitRichTextInlineToolbarText(target: RichTextInlineToolbarTarget) {
  if (isActiveRichTextContentEditorForCell(target.cell)) {
    const finalText = commitRichTextContentEditor({ close: false, save: false })
    return finalText == null || isFormulaExpression(finalText) ? null : finalText
  }

  const text = normalizeCellValue(target.text)
  if (isFormulaExpression(text)) {
    return null
  }

  const finalText = target.cell.row < sheetHeaderRowCount.value
    ? text
    : normalizeCellInputValueForColumn(text, target.cell.column)

  if (getGridCellRawValue(target.cell.row, target.cell.column) !== finalText) {
    const hot = getHotInstance()
    if (hot) {
      hot.setDataAtCell(target.cell.row, toHotColumnIndex(target.cell.column), finalText, 'rich-text-inline')
    } else {
      setSheetCellRawValueAtDocumentCell(target.cell.documentRow, target.cell.column, finalText)
    }
  }
  return finalText
}

function restoreRichTextInlineEditorSelection(target: RichTextInlineToolbarTarget, finalText: string) {
  if (isActiveRichTextContentEditorForCell(target.cell)) {
    richTextContentEditor.value = {
      ...richTextContentEditor.value,
      text: finalText,
      spans: getCellRichTextAt(target.cell.documentRow, target.cell.column, finalText)?.spans ?? [],
    }
    const range = getRichTextTargetRange({
      ...target,
      text: finalText,
    })
    const caretStart = range?.start ?? Math.min(target.selectionStart, finalText.length)
    const caretEnd = range?.end ?? caretStart
    focusRichTextContentEditor(caretStart, caretEnd)
    return
  }

  const editor = getActiveOpenedEditor()
  if (!editor || !isEditorForSheetCell(editor, target.cell)) {
    return
  }

  editor.setValue?.(finalText)
  const input = getEditorTextInput(editor)
  if (!input) {
    return
  }
  if (input.value !== finalText) {
    input.value = finalText
  }
  const range = getRichTextTargetRange({
    ...target,
    text: finalText,
  })
  const caretStart = range?.start ?? Math.min(target.selectionStart, finalText.length)
  const caretEnd = range?.end ?? caretStart
  input.setSelectionRange(caretStart, caretEnd)
  editor.focus?.()
}

function applyRichTextInlineToolbarPatch(patch: SheetRichTextStyle) {
  const target = getRichTextInlineToolbarApplyTarget()
  const range = getRichTextTargetRange(target)
  if (!target || !range) {
    ElMessage.warning('请先选择需要设置的文字')
    hideRichTextInlineToolbar({ force: true })
    return
  }

  const undoEntry = createLocalUndoEntry()
  const previousText = getGridCellRawValue(target.cell.row, target.cell.column)
  const finalText = commitRichTextInlineToolbarText(target)
  if (finalText == null) {
    ElMessage.warning('公式单元格不支持富文本')
    const metaResult = clearCellRichTextFormat(target.cell.documentRow, target.cell.column)
    pushLocalUndoEntry(undoEntry)
    queueImmediateCellMetaPatchSave([metaResult])
    hideRichTextInlineToolbar({ force: true })
    return
  }

  const normalizedRange = {
    start: Math.min(range.start, finalText.length),
    end: Math.min(range.end, finalText.length),
  }
  if (normalizedRange.start >= normalizedRange.end) {
    ElMessage.warning('请先选择需要设置的文字')
    hideRichTextInlineToolbar({ force: true })
    return
  }

  const currentRichText = getCellRichTextAt(target.cell.documentRow, target.cell.column, finalText)
  const slots = buildRichTextStyleSlots(finalText.length, currentRichText?.spans ?? [])
  for (let index = normalizedRange.start; index < normalizedRange.end; index += 1) {
    slots[index] = mergeRichTextStyles(slots[index], patch)
  }

  const metaResult = setCellRichText(target.cell.documentRow, target.cell.column, { spans: compressRichTextStyleSlots(slots) }, finalText)
  refreshFormulaDisplayState()
  syncFormulaBarDraftFromSelectedCell(true)
  pushLocalUndoEntry(undoEntry)
  queueImmediateDataCellValueAndMetaPatchSave(
    target.cell.documentRow,
    target.cell.column,
    finalText,
    metaResult,
    previousText !== finalText,
    '富文本保存失败，已保留本地草稿',
    previousText,
  )
  restoreRichTextInlineEditorSelection(target, finalText)
  richTextInlineToolbar.value = {
    ...richTextInlineToolbar.value,
    target: {
      ...target,
      text: finalText,
      selectionEnd: target.scope === 'cell' ? finalText.length : target.selectionEnd,
    },
  }
}

function clearRichTextInlineToolbarSelectionStyle() {
  const target = getRichTextInlineToolbarApplyTarget()
  const range = getRichTextTargetRange(target)
  if (!target || !range) {
    ElMessage.warning('请先选择需要清除格式的文字')
    hideRichTextInlineToolbar({ force: true })
    return
  }

  const undoEntry = createLocalUndoEntry()
  const previousText = getGridCellRawValue(target.cell.row, target.cell.column)
  const finalText = commitRichTextInlineToolbarText(target)
  if (finalText == null) {
    ElMessage.warning('公式单元格不支持富文本')
    pushLocalUndoEntry(undoEntry)
    hideRichTextInlineToolbar({ force: true })
    return
  }

  const currentRichText = getCellRichTextAt(target.cell.documentRow, target.cell.column, finalText)
  const slots = buildRichTextStyleSlots(finalText.length, currentRichText?.spans ?? [])
  const start = Math.min(range.start, finalText.length)
  const end = Math.min(range.end, finalText.length)
  for (let index = start; index < end; index += 1) {
    slots[index] = null
  }

  const metaResult = setCellRichText(target.cell.documentRow, target.cell.column, { spans: compressRichTextStyleSlots(slots) }, finalText)
  refreshFormulaDisplayState()
  syncFormulaBarDraftFromSelectedCell(true)
  pushLocalUndoEntry(undoEntry)
  queueImmediateDataCellValueAndMetaPatchSave(
    target.cell.documentRow,
    target.cell.column,
    finalText,
    metaResult,
    previousText !== finalText,
    '富文本保存失败，已保留本地草稿',
    previousText,
  )
  restoreRichTextInlineEditorSelection(target, finalText)
}

function setRichTextInlineToolbarColor(field: SheetRichTextColorField, value: string) {
  const color = normalizeCssColor(value)
  const nextColors = {
    ...richTextInlineToolbarColors.value,
    [field]: color || richTextInlineToolbarColors.value[field],
  }
  richTextInlineToolbarColors.value = nextColors
  saveRichTextInlineToolbarColorsPreference(nextColors)
  if (!color) {
    return
  }
  applyRichTextInlineToolbarPatch(field === 'text_color'
    ? { text_color: color }
    : { background_color: color })
}

function applyRichTextInlineToolbarCurrentColor(field: SheetRichTextColorField) {
  const color = normalizeCssColor(richTextInlineToolbarColors.value[field])
  if (!color) {
    ElMessage.warning('当前颜色无效')
    return
  }
  applyRichTextInlineToolbarPatch(field === 'text_color'
    ? { text_color: color }
    : { background_color: color })
}

function handleRichTextInlineToolbarColorPopoverVisibleChange(field: SheetRichTextColorField, visible: boolean) {
  if (visible) {
    activeRichTextInlineToolbarColorField.value = field
  } else if (activeRichTextInlineToolbarColorField.value === field) {
    activeRichTextInlineToolbarColorField.value = null
    scheduleRichTextInlineToolbarSync()
  }
}

function handleRichTextInlineSelectionEvent() {
  scheduleRichTextInlineToolbarSync()
}

function getCellRawTextForRichText(cell: SelectedSheetCell) {
  return getGridCellRawValue(cell.row, cell.column)
}

function canUseRichTextFormatForCell(cell: SelectedSheetCell) {
  return !isFormulaExpression(getCellRawTextForRichText(cell))
    && !getCellActionAt(cell.documentRow, cell.column)
}

function canEditCellRichTextTarget(cell: SelectedSheetCell | null) {
  if (!cell || !canEditConfig.value) {
    return false
  }
  if (!isRichTextCellAt(cell.documentRow, cell.column) || !canUseRichTextFormatForCell(cell)) {
    return false
  }
  return cell.row < sheetHeaderRowCount.value ? canEditConfig.value : canEditDataColumn(cell.column)
}

function getFormulaBarSheetCell(): SelectedSheetCell | null {
  const cell = formulaBarCell.value
  if (!cell) {
    return null
  }
  return {
    row: cell.gridRow,
    column: cell.column,
    documentRow: cell.documentGridRow,
  }
}

function getSelectedRichTextCellTarget() {
  const singleCell = getSingleSelectedSheetCell()
  if (canEditCellRichTextTarget(singleCell)) {
    return singleCell
  }

  const editableTargets = getSelectedSheetCells().filter((cell) => canEditCellRichTextTarget(cell))
  if (editableTargets.length === 1) {
    return editableTargets[0]
  }

  const nonEmptyTargets = editableTargets.filter((cell) => (
    getCellRawTextForRichText(cell).trim()
    || hasCellRichTextAt(cell.documentRow, cell.column)
  ))
  if (nonEmptyTargets.length === 1) {
    return nonEmptyTargets[0]
  }

  const formulaBarTarget = getFormulaBarSheetCell()
  if (canEditCellRichTextTarget(formulaBarTarget)) {
    return formulaBarTarget
  }
  return null
}

function getCellStyleDraftModelValue(field: SheetCellColorField) {
  return cellStyleDraft.value[field] || (
    field === 'text_color' ? DEFAULT_CELL_TEXT_COLOR : DEFAULT_CELL_BACKGROUND_COLOR
  )
}

function setCellStyleDraftColor(field: SheetCellColorField, value: string) {
  cellStyleDraftTouched.value[field] = true
  cellStyleDraft.value = {
    ...cellStyleDraft.value,
    [field]: normalizeCssColor(value),
  }
}

function clearCellStyleDraftColor(field: SheetCellColorField) {
  setCellStyleDraftColor(field, '')
}

function setCellStyleDraftFormatType(value: unknown) {
  cellStyleDraftTouched.value.cell_type = true
  cellStyleDraft.value = {
    ...cellStyleDraft.value,
    cell_type: normalizeCellFormatType(value),
  }
}

function setCellStyleDraftFontFamily(value: unknown) {
  cellStyleDraftTouched.value.font_family = true
  cellStyleDraft.value = {
    ...cellStyleDraft.value,
    font_family: normalizeCellFontFamily(value),
  }
}

function setCellStyleDraftFontSize(value: unknown) {
  cellStyleDraftTouched.value.font_size = true
  cellStyleDraft.value = {
    ...cellStyleDraft.value,
    font_size: normalizeCellFontSize(value),
  }
}

function clearCellStyleDraftFontSize() {
  cellStyleDraftTouched.value.font_size = true
  cellStyleDraft.value = {
    ...cellStyleDraft.value,
    font_size: null,
  }
}

function setCellStyleDraftTextAlign(value: unknown) {
  cellStyleDraftTouched.value.text_align = true
  cellStyleDraft.value = {
    ...cellStyleDraft.value,
    text_align: normalizeCellTextAlign(value),
  }
}

function setCellStyleDraftVerticalAlign(value: unknown) {
  cellStyleDraftTouched.value.vertical_align = true
  cellStyleDraft.value = {
    ...cellStyleDraft.value,
    vertical_align: normalizeCellVerticalAlign(value),
  }
}

function getCellStyleDraftCells() {
  return cellStyleDialogCells.value.length ? cellStyleDialogCells.value : getSelectedSheetCells()
}

function getCellInheritedFontSize(cell: SelectedSheetCell) {
  if (cell.row >= sheetHeaderRowCount.value) {
    const header = columnHeaders.value[cell.column]
    return header ? getColumnFontSizeFromConfig(columnConfigs.value[header]) : DEFAULT_COLUMN_FONT_SIZE
  }
  return DEFAULT_COLUMN_FONT_SIZE
}

function getCellEffectiveFontSize(cell: SelectedSheetCell) {
  return normalizeCellFontSize(getCellStyleAt(cell.documentRow, cell.column)?.font_size)
    ?? getCellInheritedFontSize(cell)
}

function getCommonCellFontSize(
  cells: SelectedSheetCell[],
  resolver: (cell: SelectedSheetCell) => number | null,
) {
  const anchorCells = normalizeSheetCellsToMergeAnchors(cells)
  if (!anchorCells.length) {
    return null
  }

  const firstValue = resolver(anchorCells[0])
  const hasMixedValue = anchorCells.some((cell) => resolver(cell) !== firstValue)
  return hasMixedValue ? null : firstValue
}

function getCellStyleDraftFontSizeModelValue() {
  if (cellStyleDraftTouched.value.font_size) {
    return cellStyleDraft.value.font_size
      ?? getCommonCellFontSize(getCellStyleDraftCells(), getCellInheritedFontSize)
  }
  return getCommonCellFontSize(getCellStyleDraftCells(), getCellEffectiveFontSize)
}

function getCellStyleFontSizeStateLabel() {
  const cells = normalizeSheetCellsToMergeAnchors(getCellStyleDraftCells())
  if (!cells.length) {
    return ''
  }

  if (getCellStyleDraftFontSizeModelValue() == null) {
    return '多个值'
  }
  if (cellStyleDraftTouched.value.font_size) {
    return cellStyleDraft.value.font_size == null ? '保存后继承' : '将覆盖'
  }

  const overrideStates = cells.map((cell) => (
    normalizeCellFontSize(getCellStyleAt(cell.documentRow, cell.column)?.font_size) != null
  ))
  const overrideCount = overrideStates.filter(Boolean).length
  if (overrideCount === 0) {
    return '继承'
  }
  if (overrideCount === overrideStates.length) {
    return '手动'
  }
  return '混合来源'
}

function applyCellStyleToSelectedCells(cells: SelectedSheetCell[]) {
  const touched = cellStyleDraftTouched.value
  if (
    !touched.cell_type
    && !touched.background_color
    && !touched.text_color
    && !touched.font_family
    && !touched.font_size
    && !touched.text_align
    && !touched.vertical_align
  ) {
    return
  }

  const nextFormatType = normalizeCellFormatType(cellStyleDraft.value.cell_type)
  const richTextTypeRejectedKeys = new Set<string>()
  if (touched.cell_type && nextFormatType === 'rich_text') {
    normalizeSheetCellsToMergeAnchors(cells).forEach((cell) => {
      if (!canUseRichTextFormatForCell(cell)) {
        richTextTypeRejectedKeys.add(createCellMetaKey(cell.documentRow, cell.column))
      }
    })
  }

  const undoEntry = createLocalUndoEntry()
  const metaPatchResults = updateCellMetaEntries(cells, (entry, cell) => {
    const nextEntry = { ...entry }
    const nextStyle: SheetCellStyle = { ...(nextEntry.style ?? {}) }
    if (touched.cell_type) {
      const key = createCellMetaKey(cell.documentRow, cell.column)
      if (nextFormatType === 'rich_text' && !richTextTypeRejectedKeys.has(key)) {
        nextEntry.cell_type = 'rich_text'
      } else {
        delete nextEntry.cell_type
        delete nextEntry.rich_text
      }
    }
    if (touched.background_color) {
      const backgroundColor = normalizeCssColor(cellStyleDraft.value.background_color)
      if (backgroundColor) {
        nextStyle.background_color = backgroundColor
      } else {
        delete nextStyle.background_color
      }
    }
    if (touched.text_color) {
      const textColor = normalizeCssColor(cellStyleDraft.value.text_color)
      if (textColor) {
        nextStyle.text_color = textColor
      } else {
        delete nextStyle.text_color
      }
    }
    if (touched.font_family) {
      const fontFamily = normalizeCellFontFamily(cellStyleDraft.value.font_family)
      if (fontFamily) {
        nextStyle.font_family = fontFamily
      } else {
        delete nextStyle.font_family
      }
    }
    if (touched.font_size) {
      const fontSize = normalizeCellFontSize(cellStyleDraft.value.font_size)
      if (fontSize) {
        nextStyle.font_size = fontSize
      } else {
        delete nextStyle.font_size
      }
    }
    if (touched.text_align) {
      const textAlign = normalizeCellTextAlign(cellStyleDraft.value.text_align)
      if (textAlign) {
        nextStyle.text_align = textAlign
      } else {
        delete nextStyle.text_align
      }
    }
    if (touched.vertical_align) {
      const verticalAlign = normalizeCellVerticalAlign(cellStyleDraft.value.vertical_align)
      if (verticalAlign) {
        nextStyle.vertical_align = verticalAlign
      } else {
        delete nextStyle.vertical_align
      }
    }

    if (hasCellStyleValue(nextStyle)) {
      nextEntry.style = nextStyle
    } else {
      delete nextEntry.style
    }
    return nextEntry
  })
  pushLocalUndoEntry(undoEntry)
  queueImmediateCellMetaPatchSave(metaPatchResults)
  if (richTextTypeRejectedKeys.size) {
    ElMessage.warning('公式或动作单元格不支持富文本类型，已跳过')
  }
}

function openSelectedCellStyleDialog() {
  if (!ensureCanEditConfig()) {
    return
  }
  const cells = getSelectedSheetCells()
  if (!cells.length) {
    return
  }

  cellStyleDialogCells.value = cells
  cellStyleDraft.value = {
    cell_type: getCommonSelectedCellFormatType(cells),
    background_color: getCommonSelectedCellStyle(cells, 'background_color'),
    text_color: getCommonSelectedCellStyle(cells, 'text_color'),
    font_family: normalizeCellFontFamily(getCommonSelectedCellStyle(cells, 'font_family')),
    font_size: normalizeCellFontSize(getCommonSelectedCellStyle(cells, 'font_size')),
    text_align: normalizeCellTextAlign(getCommonSelectedCellStyle(cells, 'text_align')),
    vertical_align: normalizeCellVerticalAlign(getCommonSelectedCellStyle(cells, 'vertical_align')),
  }
  cellStyleDraftTouched.value = {
    cell_type: false,
    background_color: false,
    text_color: false,
    font_family: false,
    font_size: false,
    text_align: false,
    vertical_align: false,
  }
  cellStyleDialogVisible.value = true
}

function closeCellStyleDialog() {
  cellStyleDialogVisible.value = false
  cellStyleDialogCells.value = []
  cellStyleDraft.value = {
    cell_type: '',
    background_color: '',
    text_color: '',
    font_family: '',
    font_size: null,
    text_align: '',
    vertical_align: '',
  }
  cellStyleDraftTouched.value = {
    cell_type: false,
    background_color: false,
    text_color: false,
    font_family: false,
    font_size: false,
    text_align: false,
    vertical_align: false,
  }
}

function applyCellStyleDialog() {
  if (!ensureCanEditConfig()) {
    closeCellStyleDialog()
    return
  }
  const cells = [...cellStyleDialogCells.value]
  if (!cells.length) {
    closeCellStyleDialog()
    return
  }

  applyCellStyleToSelectedCells(cells)
  closeCellStyleDialog()
}

function clearCellStyleDialog() {
  if (!ensureCanEditConfig()) {
    closeCellStyleDialog()
    return
  }
  const cells = [...cellStyleDialogCells.value]
  if (cells.length) {
    const undoEntry = createLocalUndoEntry()
    const metaPatchResults = updateCellMetaEntries(cells, (entry) => {
      const nextEntry = { ...entry }
      delete nextEntry.style
      delete nextEntry.cell_type
      delete nextEntry.rich_text
      return nextEntry
    })
    pushLocalUndoEntry(undoEntry)
    queueImmediateCellMetaPatchSave(metaPatchResults)
  }
  closeCellStyleDialog()
}

function openCellLink(link: SheetCellLink | null) {
  openUrlInNewWindow(buildDefaultCellLinkUrl(link))
}

function getSelectedColumnHeaderCellIndex() {
  const headerCell = selectedSheetHeaderCell.value
  if (!headerCell || headerCell.headerLevel !== columnHeaderLevel.value) {
    return null
  }
  if (headerCell.column < 0 || headerCell.column >= columnHeaders.value.length) {
    return null
  }
  return headerCell.column
}

function hasSingleLinkTargetSelection() {
  return !!getSelectedLinkTarget()
}

function getSelectedLinkTarget(): LinkDialogTarget | null {
  const cell = getSingleSelectedSheetCell()
  if (!cell) {
    return null
  }

  if (cell.row === columnHeaderLevel.value) {
    return { kind: 'column_header', column: cell.column }
  }
  return { kind: 'cell', row: cell.documentRow, column: cell.column }
}

function getLinkTargetLink(target: LinkDialogTarget | null) {
  if (!target) {
    return null
  }
  if (target.kind === 'cell') {
    return getCellLinkAt(target.row, target.column)
  }

  const headerDocumentRow = getDocumentGridRowIndex(columnHeaderLevel.value)
  return getCellLinkAt(headerDocumentRow, target.column) ?? getColumnHeaderLink(target.column)
}

function getSelectedLinkTargetLink() {
  return getLinkTargetLink(getSelectedLinkTarget())
}

function hasSelectedCellLink() {
  return !!getSelectedLinkTargetLink()
}

function shouldShowStyleContextMenuGroup() {
  return (
    hasSingleSheetCellSelection()
    || (hasSheetCellSelection() && canEditConfig.value)
    || (hasSheetCellSelection() && canEditConfig.value && hasCopiedCellFormat())
    || (hasSheetCellSelection() && canEditConfig.value && canMergeSelectedCells())
    || (hasSelectedMergedCell() && canEditConfig.value)
  )
}

function shouldShowLinkContextMenuGroup() {
  return (
    hasSelectedCellLink()
    || (hasSingleLinkTargetSelection() && canEditConfig.value)
  )
}

function parseSelectedCellLinkUrl() {
  const link = getSelectedLinkTargetLink()
  if (!link?.url || typeof window === 'undefined') {
    return null
  }

  try {
    return new URL(link.url, window.location.href)
  } catch {
    return null
  }
}

function buildCodeyunLinkVariantUrl(variant: CodeyunLinkVariant) {
  const sourceUrl = parseSelectedCellLinkUrl()
  return buildCodeyunUrlVariant(sourceUrl, variant)
}

function canOpenSelectedCellLinkVariant(variant: CodeyunLinkVariant) {
  return !!buildCodeyunLinkVariantUrl(variant)
}

function openSelectedCellLinkVariant(variant: CodeyunLinkVariant) {
  openUrlInNewWindow(buildCodeyunLinkVariantUrl(variant))
}

function buildDefaultCellLinkUrl(link: SheetCellLink | null) {
  if (!link?.url) {
    return ''
  }
  return buildCodeyunUrlVariant(link.url, 'current') || link.url
}

function openSelectedCellLink() {
  openCellLink(getSelectedLinkTargetLink())
}

function openSelectedCellLinkDefault() {
  if (hasSelectedCellLink()) {
    openSelectedCellLink()
    return
  }

  openSelectedCellLinkDialog()
}

async function copySelectedCellLink() {
  const link = getSelectedLinkTargetLink()
  if (!link?.url) {
    return
  }

  try {
    await copyTextToClipboard(link.url)
    ElMessage.success('已复制超链接')
  } catch (error) {
    console.warn('Failed to copy cell link:', error)
    ElMessage.error('复制超链接失败')
  }
}

function openSelectedCellLinkDialog() {
  if (!ensureCanEditConfig()) {
    return
  }
  const target = getSelectedLinkTarget()
  if (!target) {
    return
  }

  cellLinkDialogTarget.value = target
  cellLinkInitialUrl.value = getLinkTargetLink(target)?.url ?? ''
}

function closeCellLinkDialog() {
  cellLinkDialogTarget.value = null
  cellLinkInitialUrl.value = ''
}

function applyCellLinkDialog(url: string) {
  if (!ensureCanEditConfig()) {
    closeCellLinkDialog()
    return
  }
  const target = cellLinkDialogTarget.value
  if (!target) {
    closeCellLinkDialog()
    return
  }

  const rawUrl = normalizeCellValue(url).trim()
  const normalizedUrl = normalizeHyperlinkUrl(rawUrl)
  if (rawUrl && !normalizedUrl) {
    return '请输入有效的链接地址'
  }

  const undoEntry = createLocalUndoEntry()
  let metaResult: SheetCellMetaPatchResult | null = null
  let configOperation: NoteSheetPatchOperation | null = null
  if (target.kind === 'cell') {
    metaResult = setCellLink(target.row, target.column, normalizedUrl)
  } else {
    metaResult = setCellLink(getDocumentGridRowIndex(columnHeaderLevel.value), target.column, normalizedUrl)
    setColumnHeaderLink(target.column, normalizedUrl)
    configOperation = buildColumnConfigPatchOperation(target.column)
  }
  pushLocalUndoEntry(undoEntry)
  const operations = [
    ...buildCellMetaPatchOperations([metaResult]),
    ...(configOperation ? [configOperation] : []),
  ]
  if (operations.length) {
    queueImmediateSheetPatchSave(operations, '链接保存失败，已保留本地草稿')
  }
  closeCellLinkDialog()
}

function getColumnDisplayMode(columnIndex: number): ColumnDisplayMode {
  const header = columnHeaders.value[columnIndex]
  if (!header) {
    return DEFAULT_COLUMN_DISPLAY_MODE
  }
  return normalizeColumnDisplayMode(columnConfigs.value[header]?.display_mode)
}

function resolveColumnTextAlign(config: SheetColumnConfig | ColumnSettingsDraft | undefined) {
  const align = normalizeColumnTextAlign(config?.align)
  if (align !== 'auto') {
    return align
  }

  const valueType = normalizeColumnValueType(config?.value_type)
  if (valueType === 'number' || valueType === 'percent' || valueType === 'date') {
    return 'right'
  }
  return 'left'
}

function isColumnValueValidByConfig(value: unknown, config: ColumnSettingsDraft) {
  const text = normalizeCellValue(value)
  if (!text) {
    return config.allow_empty
  }

  switch (config.value_type) {
    case 'number':
      return (typeof value === 'number' && Number.isFinite(value))
        || /^[-+]?(?:\d+(?:\.\d+)?|\.\d+)$/.test(text)
    case 'percent':
      return parsePercentDisplayNumber(value) != null
    case 'date':
      return !!parseDateDisplayValue(value)
    default:
      if (config.text_rule === 'phone') {
        return /^\d{11}$/.test(text)
      }
      if (config.text_rule === 'id_card') {
        return /^\d{17}[\dXx]$/.test(text)
      }
      return true
  }
}

function normalizeColumnValuesForValueType(columnIndex: number, valueType: ColumnValueType) {
  if (valueType !== 'multi_text') {
    return false
  }

  let changed = false
  const nextRows = rows.value.map((row) => {
    const nextRow = normalizeRow(row, columnHeaders.value)
    const currentValue = normalizeCellValue(nextRow[columnIndex])
    const nextValue = normalizeMultiTextValue(currentValue)
    if (nextValue !== currentValue) {
      nextRow[columnIndex] = nextValue
      changed = true
    }
    return nextRow
  })

  if (!changed) {
    return false
  }

  rows.value = nextRows
  loadCurrentHotGridRows(getHotInstance())
  return true
}

function getColumnSettingsDraftForColumn(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  const draft = normalizeColumnConfig(header ? columnConfigs.value[header] : null)
  draft.width_value = normalizeColumnWidthValue(getEffectiveColumnWidth(columnIndex))
  return draft
}

function getColumnSettingsIndexesFromBounds(bounds: { start: number; end: number } | null) {
  if (!bounds) {
    return []
  }

  const start = Math.max(0, Math.min(bounds.start, columnHeaders.value.length - 1))
  const end = Math.max(0, Math.min(bounds.end, columnHeaders.value.length - 1))
  const indexes: number[] = []
  for (let index = Math.min(start, end); index <= Math.max(start, end); index += 1) {
    indexes.push(index)
  }
  return indexes
}

function createColumnSettingsDraftForSelection(indexes: number[]) {
  if (!indexes.length) {
    return {
      draft: createDefaultColumnSettingsDraft(),
      mixed: createColumnSettingsMixedState(),
    }
  }

  const drafts = indexes.map((index) => getColumnSettingsDraftForColumn(index))
  const draft = { ...drafts[0] }
  const mixed = createColumnSettingsMixedState()
  for (const key of COLUMN_SETTINGS_KEYS) {
    mixed[key] = drafts.some((item) => item[key] !== draft[key])
  }
  return { draft, mixed }
}

function getCurrentColumnSettingsSelectionDrafts() {
  const indexes = getColumnSettingsIndexesFromBounds(columnSettingsSelectionBounds.value)
  return indexes.map((index) => getColumnSettingsDraftForColumn(index))
}

function markColumnSettingTouched(key: ColumnSettingsDraftKey) {
  if (columnSettingsTouched.value[key]) {
    return
  }
  columnSettingsTouched.value = {
    ...columnSettingsTouched.value,
    [key]: true,
  }
}

function isColumnSettingMixed(key: ColumnSettingsDraftKey) {
  return isColumnSettingsMultiSelection.value
    && columnSettingsMixed.value[key]
    && !columnSettingsTouched.value[key]
}

function getColumnSettingSelectModel(key: ColumnSettingsDraftKey) {
  return isColumnSettingMixed(key) ? '' : String(columnSettingsDraft.value[key] ?? '')
}

function getColumnSettingsDraftBaseType() {
  return getColumnBaseType(columnSettingsDraft.value)
}

function getColumnSettingsDraftSubType() {
  return getColumnSubType(columnSettingsDraft.value)
}

function isColumnSettingsBaseTypeMixed() {
  if (!isColumnSettingsMultiSelection.value || columnSettingsTouched.value.value_type) {
    return false
  }
  const drafts = getCurrentColumnSettingsSelectionDrafts()
  if (drafts.length <= 1) {
    return false
  }
  const firstBaseType = getColumnBaseType(drafts[0])
  return drafts.some((draft) => getColumnBaseType(draft) !== firstBaseType)
}

function isColumnSettingsSubTypeMixed() {
  if (
    !isColumnSettingsMultiSelection.value
    || columnSettingsTouched.value.value_type
    || columnSettingsTouched.value.text_rule
  ) {
    return false
  }
  const drafts = getCurrentColumnSettingsSelectionDrafts()
  if (drafts.length <= 1) {
    return false
  }
  const firstSubType = getColumnSubType(drafts[0])
  return drafts.some((draft) => getColumnSubType(draft) !== firstSubType)
}

function getColumnSettingsBaseTypeSelectModel() {
  return isColumnSettingsBaseTypeMixed() ? '' : getColumnSettingsDraftBaseType()
}

function getColumnSettingsSubTypeSelectModel() {
  return isColumnSettingsSubTypeMixed() ? '' : getColumnSettingsDraftSubType()
}

function getColumnSettingsSubTypeOptions() {
  return COLUMN_SUB_TYPE_OPTIONS[getColumnSettingsDraftBaseType()]
}

function getColumnSettingTextModel(key: 'display_format') {
  return isColumnSettingMixed(key) ? '' : columnSettingsDraft.value[key]
}

function getColumnSettingNumberModel(key: 'font_size' | 'width_value') {
  return isColumnSettingMixed(key) ? undefined : columnSettingsDraft.value[key]
}

function getColumnSettingCheckboxModel(
  key: 'allow_empty' | 'trim_whitespace' | 'duplicate_value_highlight',
) {
  return !isColumnSettingMixed(key) && columnSettingsDraft.value[key]
}

function getColumnSettingFilterEnabledModel() {
  return isColumnSettingMixed('filter_enabled')
    ? ''
    : (columnSettingsDraft.value.filter_enabled ? 'enabled' : 'disabled')
}

function setColumnSettingsValueType(value: unknown) {
  columnSettingsDraft.value.value_type = normalizeColumnValueType(value)
  handleColumnSettingsValueTypeChange(columnSettingsDraft.value.value_type)
}

function setColumnSettingsBaseType(value: unknown) {
  const baseType = normalizeColumnBaseType(value)
  applyColumnSettingsSubType(getDefaultColumnSubType(baseType), baseType)
}

function setColumnSettingsSubType(value: unknown) {
  const currentBaseType = getColumnSettingsDraftBaseType()
  const nextSubType = normalizeColumnSubType(value, currentBaseType)
  applyColumnSettingsSubType(nextSubType, currentBaseType)
}

function applyColumnSettingsSubType(nextSubType: ColumnSubType, baseType: ColumnBaseType) {
  if (getColumnSubTypeBaseType(nextSubType) !== baseType) {
    return
  }

  if (nextSubType === 'multi_text') {
    columnSettingsDraft.value.value_type = 'multi_text'
    columnSettingsDraft.value.text_rule = 'none'
  } else if (nextSubType === 'phone' || nextSubType === 'id_card') {
    columnSettingsDraft.value.value_type = 'text'
    columnSettingsDraft.value.text_rule = nextSubType === 'phone' ? 'phone' : 'id_card'
  } else if (nextSubType === 'number' || nextSubType === 'percent' || nextSubType === 'date') {
    columnSettingsDraft.value.value_type = nextSubType
    columnSettingsDraft.value.text_rule = 'none'
  } else {
    columnSettingsDraft.value.value_type = 'text'
    columnSettingsDraft.value.text_rule = 'none'
  }

  handleColumnSettingsValueTypeChange(columnSettingsDraft.value.value_type)
  markColumnSettingTouched('text_rule')
}

function setColumnSettingsTextRule(value: unknown) {
  columnSettingsDraft.value.text_rule = normalizeColumnTextRule(value, columnSettingsDraft.value.value_type)
  markColumnSettingTouched('text_rule')
}

function setColumnSettingsValueMode(value: unknown) {
  columnSettingsDraft.value.value_mode = normalizeColumnValueMode(value)
  markColumnSettingTouched('value_mode')
}

function setColumnSettingsFilterEnabled(value: unknown) {
  columnSettingsDraft.value.filter_enabled = value === 'enabled' || value === true
  markColumnSettingTouched('filter_enabled')
}

function setColumnSettingsDisplayFormat(value: unknown) {
  columnSettingsDraft.value.display_format = String(value ?? '')
  markColumnSettingTouched('display_format')
}

function setColumnSettingsDisplayMode(value: unknown) {
  columnSettingsDraft.value.display_mode = normalizeColumnDisplayMode(value)
  markColumnSettingTouched('display_mode')
}

function setColumnSettingsAlign(value: unknown) {
  columnSettingsDraft.value.align = normalizeColumnTextAlign(value)
  markColumnSettingTouched('align')
}

function setColumnSettingsHashColorMode(value: unknown) {
  columnSettingsDraft.value.hash_color_mode = normalizeColumnHashColorMode(value)
  markColumnSettingTouched('hash_color_mode')
}

function setColumnSettingsHashColorTone(value: unknown) {
  columnSettingsDraft.value.hash_color_tone = normalizeColumnHashColorTone(value)
  markColumnSettingTouched('hash_color_tone')
}

function setColumnSettingsWidthMode(value: unknown) {
  columnSettingsDraft.value.width_mode = normalizeColumnWidthMode(value)
  markColumnSettingTouched('width_mode')
}

function setColumnSettingsFontFamily(value: unknown) {
  columnSettingsDraft.value.font_family = normalizeColumnFontFamily(value)
  markColumnSettingTouched('font_family')
}

function setColumnSettingsNumberValue(key: 'font_size' | 'width_value', value: unknown) {
  if (key === 'font_size') {
    columnSettingsDraft.value.font_size = normalizeColumnFontSize(value)
  } else {
    columnSettingsDraft.value.width_value = normalizeColumnWidthValue(value)
  }
  markColumnSettingTouched(key)
}

function setColumnSettingsBooleanValue(
  key: 'allow_empty' | 'trim_whitespace' | 'duplicate_value_highlight',
  value: unknown,
) {
  columnSettingsDraft.value[key] = value === true
  markColumnSettingTouched(key)
}

function mergeColumnSettingsDraft(
  currentConfig: ColumnSettingsDraft,
  draft: ColumnSettingsDraft,
  touched: ColumnSettingsTouchedState,
  applyAll: boolean,
) {
  if (applyAll) {
    return { ...draft }
  }

  const nextConfig = { ...currentConfig }
  for (const key of COLUMN_SETTINGS_KEYS) {
    if (touched[key]) {
      ;(nextConfig[key] as ColumnSettingsDraft[typeof key]) = draft[key]
    }
  }
  return nextConfig
}

function pickPreservedColumnConfig(currentRawConfig: SheetColumnConfig | undefined) {
  const preservedConfig: SheetColumnConfig = {}
  if (!currentRawConfig) {
    return preservedConfig
  }
  if (currentRawConfig.hidden) {
    preservedConfig.hidden = true
  }
  if (currentRawConfig.restore_index != null) {
    preservedConfig.restore_index = currentRawConfig.restore_index
  }
  if (currentRawConfig.header_background_color) {
    preservedConfig.header_background_color = currentRawConfig.header_background_color
  }
  if (currentRawConfig.header_text_color) {
    preservedConfig.header_text_color = currentRawConfig.header_text_color
  }
  if (currentRawConfig.header_link) {
    preservedConfig.header_link = currentRawConfig.header_link
  }
  if (currentRawConfig.note) {
    preservedConfig.note = normalizeColumnNote(currentRawConfig.note)
  }
  return preservedConfig
}

function createStoredColumnConfig(
  nextConfig: ColumnSettingsDraft,
  preservedConfig: SheetColumnConfig,
) {
  if (
    nextConfig.value_type === 'text'
    && nextConfig.text_rule === 'none'
    && nextConfig.value_mode === 'free'
    && !nextConfig.filter_enabled
    && isDefaultColumnDisplayFormat(nextConfig.value_type, nextConfig.display_format)
    && nextConfig.allow_empty
    && nextConfig.display_mode === DEFAULT_COLUMN_DISPLAY_MODE
    && nextConfig.align === DEFAULT_COLUMN_TEXT_ALIGN
    && nextConfig.trim_whitespace
    && !nextConfig.duplicate_value_highlight
    && nextConfig.hash_color_mode === 'none'
    && nextConfig.width_mode === 'adaptive'
    && nextConfig.font_family === 'default'
    && nextConfig.font_size === DEFAULT_COLUMN_FONT_SIZE
    && Object.keys(preservedConfig).length === 0
  ) {
    return null
  }

  const storedConfig: SheetColumnConfig = { ...preservedConfig }
  if (nextConfig.value_type !== 'text') {
    storedConfig.value_type = nextConfig.value_type
  }
  if (nextConfig.value_type === 'text' && nextConfig.text_rule !== 'none') {
    storedConfig.text_rule = nextConfig.text_rule
  }
  if (nextConfig.value_mode !== 'free') {
    storedConfig.value_mode = nextConfig.value_mode
  }
  if (nextConfig.filter_enabled) {
    storedConfig.filter_enabled = true
  }
  if (!isDefaultColumnDisplayFormat(nextConfig.value_type, nextConfig.display_format)) {
    storedConfig.display_format = nextConfig.display_format
  }
  if (!nextConfig.allow_empty) {
    storedConfig.allow_empty = false
  }
  if (nextConfig.display_mode !== DEFAULT_COLUMN_DISPLAY_MODE) {
    storedConfig.display_mode = nextConfig.display_mode
  }
  if (nextConfig.align !== DEFAULT_COLUMN_TEXT_ALIGN) {
    storedConfig.align = nextConfig.align
  }
  if (!nextConfig.trim_whitespace) {
    storedConfig.trim_whitespace = false
  }
  if (nextConfig.duplicate_value_highlight) {
    storedConfig.duplicate_value_highlight = true
  }
  if (nextConfig.hash_color_mode !== 'none') {
    storedConfig.hash_color_mode = nextConfig.hash_color_mode
    if (nextConfig.hash_color_tone !== 'light') {
      storedConfig.hash_color_tone = nextConfig.hash_color_tone
    }
  }
  if (nextConfig.width_mode !== 'adaptive') {
    storedConfig.width_mode = nextConfig.width_mode
  }
  if (nextConfig.font_family !== 'default') {
    storedConfig.font_family = nextConfig.font_family
  }
  if (nextConfig.font_size !== DEFAULT_COLUMN_FONT_SIZE) {
    storedConfig.font_size = nextConfig.font_size
  }
  return storedConfig
}

function getColumnNote(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  if (!header) {
    return ''
  }
  return normalizeColumnNote(columnConfigs.value[header]?.note)
}

function getColumnHeaderLink(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  if (!header) {
    return null
  }
  return normalizeCellLink(columnConfigs.value[header]?.header_link)
}

function getColumnSettingsTitle() {
  const selectedCount = columnSettingsSelectedCount.value
  if (selectedCount > 1) {
    return `设置字段：已选 ${selectedCount} 个字段`
  }

  const columnIndex = columnSettingsColumnIndex.value
  if (columnIndex == null) {
    return '设置字段'
  }

  const header = columnHeaders.value[columnIndex]
  return header ? `设置字段：${header}` : '设置字段'
}

function openColumnSettingsForBounds(bounds: { start: number; end: number }) {
  if (!ensureCanEditConfig()) {
    return
  }

  const indexes = getColumnSettingsIndexesFromBounds(bounds)
  if (!indexes.length) {
    return
  }

  const start = Math.min(...indexes)
  const end = Math.max(...indexes)
  const nextState = createColumnSettingsDraftForSelection(indexes)
  columnSettingsColumnIndex.value = indexes.length === 1 ? indexes[0] : null
  columnSettingsSelectionBounds.value = { start, end }
  columnSettingsDraft.value = nextState.draft
  columnSettingsMixed.value = nextState.mixed
  columnSettingsTouched.value = createColumnSettingsTouchedState()
  columnSettingsDialogVisible.value = true
}

function openColumnSettings(columnIndex: number) {
  if (!ensureCanEditConfig()) {
    return
  }

  if (columnIndex < 0 || columnIndex >= columnHeaders.value.length) {
    return
  }
  openColumnSettingsForBounds({ start: columnIndex, end: columnIndex })
}

function openSelectedColumnSettings() {
  if (!ensureCanEditConfig()) {
    return
  }

  const bounds = getColumnSettingsContextBounds()
  if (!bounds) {
    return
  }
  openColumnSettingsForBounds(bounds)
}

function closeColumnSettings() {
  columnSettingsDialogVisible.value = false
}

function formatChoice(
  label: string, value: string, options: readonly SheetFormatOption[], change: (value: string) => void, mixed = false,
): Extract<SheetFormatRow['fields'][number], { kind: 'select' }> {
  return { kind: 'select', label, value, options, change, mixed }
}

function formatRow(field: SheetFormatRow['fields'][number], status?: string): SheetFormatRow {
  return { label: field.label, fields: [field], status }
}

function columnFormatChoice(
  key: ColumnSettingsDraftKey, label: string, options: readonly SheetFormatOption[], change: (value: string) => void,
) {
  return formatChoice(label, getColumnSettingSelectModel(key), options, change, isColumnSettingMixed(key))
}

function mixedStatus(...keys: ColumnSettingsDraftKey[]) {
  return keys.some(isColumnSettingMixed) ? '多个值' : undefined
}

function getColumnSettingsDialogProps(): SheetFormatDialogProps {
  const { value_type, hash_color_mode, width_mode } = columnSettingsDraft.value
  const baseMixed = isColumnSettingsBaseTypeMixed()
  const ruleRows = [
    formatRow(formatChoice('主类型', getColumnSettingsBaseTypeSelectModel(), COLUMN_BASE_TYPE_OPTIONS, setColumnSettingsBaseType, baseMixed)),
  ]
  if (!baseMixed) {
    ruleRows.push(formatRow(formatChoice('子类型', getColumnSettingsSubTypeSelectModel(), getColumnSettingsSubTypeOptions(),
      setColumnSettingsSubType, isColumnSettingsSubTypeMixed())))
  }
  ruleRows.push(formatRow(columnFormatChoice('value_mode', '值模式', COLUMN_VALUE_MODE_OPTIONS, setColumnSettingsValueMode)))
  if ((value_type === 'date' || value_type === 'percent') && !isColumnSettingMixed('value_type')) {
    ruleRows.push(formatRow({
      kind: 'text', label: '显示格式', value: getColumnSettingTextModel('display_format'), presets: value_type,
      change: setColumnSettingsDisplayFormat,
    }, mixedStatus('display_format')))
  }

  const hashFields: SheetFormatRow['fields'][number][] = [
    columnFormatChoice('hash_color_mode', '哈希颜色', [
      { label: '无', value: 'none' }, { label: '哈希前景', value: 'text' }, { label: '哈希背景', value: 'background' },
    ], setColumnSettingsHashColorMode),
  ]
  if (hash_color_mode !== 'none' && !isColumnSettingMixed('hash_color_mode')) {
    hashFields.push(columnFormatChoice('hash_color_tone', '哈希色调', [
      { label: '浅色', value: 'light' }, { label: '深色', value: 'dark' },
    ], setColumnSettingsHashColorTone))
  }

  const widthFields: SheetFormatRow['fields'][number][] = [
    columnFormatChoice('width_mode', '列宽模式', [
      { label: '自适应', value: 'adaptive' }, { label: '固定列宽', value: 'fixed' },
    ], setColumnSettingsWidthMode),
  ]
  if (width_mode === 'fixed' && !isColumnSettingMixed('width_mode')) {
    widthFields.push({
      kind: 'number', label: '列宽', value: getColumnSettingNumberModel('width_value'), min: MIN_COLUMN_WIDTH, max: MAX_COLUMN_WIDTH,
      change: value => setColumnSettingsNumberValue('width_value', value),
    })
  }

  const flags = [
    ['allow_empty', '允许空值'], ['trim_whitespace', '去除首尾空白'], ['duplicate_value_highlight', '重复值校验'],
  ] as const

  return {
    title: getColumnSettingsTitle(),
    batch: isColumnSettingsMultiSelection.value,
    close: closeColumnSettings,
    save: applyColumnSettings,
    sections: [
      { title: '基础规则', rows: ruleRows },
      { title: '字段功能', rows: [
        formatRow(formatChoice('筛选', getColumnSettingFilterEnabledModel(), COLUMN_FILTER_ENABLED_OPTIONS,
          setColumnSettingsFilterEnabled, isColumnSettingMixed('filter_enabled'))),
      ] },
      { title: '内容格式', rows: [
        formatRow(columnFormatChoice('display_mode', '内容显示', [
          { label: '单行显示（超长省略）', value: 'single_line' }, { label: '自动换行', value: 'wrap' },
        ], setColumnSettingsDisplayMode)),
        formatRow(columnFormatChoice('align', '内容对齐', [
          { label: '自动', value: 'auto' }, { label: '左对齐', value: 'left' }, { label: '居中', value: 'center' }, { label: '右对齐', value: 'right' },
        ], setColumnSettingsAlign)),
        formatRow(columnFormatChoice('font_family', '内容字体', COLUMN_FONT_FAMILY_OPTIONS, setColumnSettingsFontFamily)),
        formatRow({ kind: 'number', label: '内容字号', value: getColumnSettingNumberModel('font_size'), max: MAX_COLUMN_FONT_SIZE,
          change: value => setColumnSettingsNumberValue('font_size', value) }, mixedStatus('font_size')),
        { label: '哈希颜色', fields: hashFields, status: mixedStatus('hash_color_mode', 'hash_color_tone') },
      ] },
      { title: '列布局', rows: [{ label: '列宽', fields: widthFields, status: mixedStatus('width_mode', 'width_value') }] },
      { title: '数据处理', rows: [{ label: '', fields: flags.map(([key, label]) => ({
        kind: 'checkbox', label, checked: getColumnSettingCheckboxModel(key), mixed: isColumnSettingMixed(key),
        change: checked => setColumnSettingsBooleanValue(key, checked),
      })) }] },
    ],
  }
}

function getCellStyleDialogProps(): SheetFormatDialogProps {
  const draft = cellStyleDraft.value
  const colors = [['text_color', '文字颜色'], ['background_color', '背景颜色']] as const
  return {
    title: cellStyleDialogTitle.value,
    close: closeCellStyleDialog,
    save: applyCellStyleDialog,
    clear: clearCellStyleDialog,
    sections: [{ rows: [
      formatRow(formatChoice('类型', draft.cell_type, CELL_FORMAT_TYPE_OPTIONS, setCellStyleDraftFormatType)),
      formatRow(formatChoice('字体', draft.font_family, CELL_FONT_FAMILY_OPTIONS, setCellStyleDraftFontFamily)),
      formatRow({ kind: 'number', label: '字号', value: getCellStyleDraftFontSizeModelValue(), max: MAX_COLUMN_FONT_SIZE,
        change: setCellStyleDraftFontSize, clear: clearCellStyleDraftFontSize }, getCellStyleFontSizeStateLabel()),
      formatRow(formatChoice('水平对齐', draft.text_align, CELL_TEXT_ALIGN_OPTIONS, setCellStyleDraftTextAlign)),
      formatRow(formatChoice('垂直对齐', draft.vertical_align, CELL_VERTICAL_ALIGN_OPTIONS, setCellStyleDraftVerticalAlign)),
      ...colors.map(([field, label]) => formatRow({
        kind: 'color', label, value: draft[field], pickerValue: getCellStyleDraftModelValue(field),
        change: value => setCellStyleDraftColor(field, value),
        clear: () => clearCellStyleDraftColor(field),
      })),
    ] }],
  }
}

function handleColumnSettingsValueTypeChange(value: ColumnValueType) {
  markColumnSettingTouched('value_type')
  markColumnSettingTouched('display_format')
  if (value !== 'text') {
    columnSettingsDraft.value.text_rule = 'none'
    markColumnSettingTouched('text_rule')
  }
  if (value === 'date' || value === 'percent') {
    columnSettingsDraft.value.display_format = normalizeColumnDisplayFormat(
      columnSettingsDraft.value.display_format,
      value,
    )
    return
  }
  if (value !== 'number') {
    columnSettingsDraft.value.display_format = ''
  }
}

function applyColumnSettings() {
  if (!ensureCanEditConfig()) {
    closeColumnSettings()
    return
  }

  const indexes = getColumnSettingsIndexesFromBounds(columnSettingsSelectionBounds.value)
  if (!indexes.length) {
    closeColumnSettings()
    return
  }

  const applyAll = indexes.length === 1
  const touched = columnSettingsTouched.value
  if (!applyAll && !COLUMN_SETTINGS_KEYS.some((key) => touched[key])) {
    closeColumnSettings()
    return
  }

  const draft = normalizeColumnConfig(columnSettingsDraft.value)
  draft.width_value = normalizeColumnWidthValue(columnSettingsDraft.value.width_value)
  closeColumnSettings()
  closeColumnNotePopover()

  const currentNormalizedConfigs = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
  const nextNormalizedConfigs = { ...currentNormalizedConfigs }
  const nextWidths = [...columnWidths.value]
  const previousHeaderRowCount = sheetHeaderRowCount.value
  const previousWidths = [...columnWidths.value]
  let configChanged = false
  let widthChanged = false
  let normalizedValuesChanged = false
  const undoEntry = createLocalUndoEntry()

  for (const columnIndex of indexes) {
    const header = columnHeaders.value[columnIndex]
    if (!header) {
      continue
    }

    const currentConfig = getColumnSettingsDraftForColumn(columnIndex)
    const nextConfig = mergeColumnSettingsDraft(currentConfig, draft, touched, applyAll)
    nextConfig.display_format = normalizeColumnDisplayFormat(nextConfig.display_format, nextConfig.value_type)
    nextConfig.width_value = normalizeColumnWidthValue(nextConfig.width_value)
    const currentWidthValue = normalizeColumnWidthValue(columnWidths.value[columnIndex] ?? getEffectiveColumnWidth(columnIndex))
    const nextWidthValue = normalizeColumnWidthValue(nextConfig.width_value)
    const columnValuesChanged = normalizeColumnValuesForValueType(columnIndex, nextConfig.value_type)
    normalizedValuesChanged ||= columnValuesChanged

    const preservedConfig = pickPreservedColumnConfig(currentNormalizedConfigs[header])
    const storedConfig = createStoredColumnConfig(nextConfig, preservedConfig)
    const currentStoredConfig = currentNormalizedConfigs[header] ?? null
    if (JSON.stringify(storedConfig ?? null) !== JSON.stringify(currentStoredConfig)) {
      configChanged = true
    }
    if (storedConfig) {
      nextNormalizedConfigs[header] = storedConfig
    } else {
      delete nextNormalizedConfigs[header]
    }

    const shouldRefreshAdaptiveWidth = (
      nextConfig.width_mode === 'adaptive'
      && (
        applyAll
        || touched.width_mode
        || touched.font_family
        || touched.font_size
        || touched.display_format
        || touched.value_type
        || touched.align
      )
      && (
        nextConfig.width_mode !== currentConfig.width_mode
        || nextConfig.font_family !== currentConfig.font_family
        || nextConfig.font_size !== currentConfig.font_size
        || nextConfig.display_format !== currentConfig.display_format
        || nextConfig.value_type !== currentConfig.value_type
        || nextConfig.align !== currentConfig.align
      )
    )
    if (shouldRefreshAdaptiveWidth) {
      const nextAutoWidth = getAutoColumnWidth(columnIndex, columnHeaders.value, rows.value, nextNormalizedConfigs)
      if (nextAutoWidth !== currentWidthValue) {
        nextWidths[columnIndex] = nextAutoWidth
        widthChanged = true
      }
    } else if ((applyAll || touched.width_value) && nextWidthValue !== currentWidthValue) {
      nextWidths[columnIndex] = nextWidthValue
      widthChanged = true
    }
  }

  if (!configChanged && !widthChanged && !normalizedValuesChanged) {
    return
  }

  const nextRows = configChanged
    ? remapRowsFormulaReferencesForHeaderRowCountChange(
      rows.value,
      previousHeaderRowCount,
      getSheetHeaderRowCountForColumnNoteEntity(hasColumnNoteEntityRow.value),
    )
    : rows.value
  const canPatchColumnSettings = !normalizedValuesChanged && nextRows === rows.value
  if (canPatchColumnSettings) {
    suppressNextRemoteSaveWatcher = true
  }

  if (configChanged) {
    columnConfigs.value = nextNormalizedConfigs
  }
  if (nextRows !== rows.value) {
    rows.value = nextRows
  }
  if (widthChanged) {
    columnWidths.value = nextWidths
  }
  refreshGridStructure()
  void refreshComputedRowHeights()
  pushLocalUndoEntry(undoEntry)
  if (canPatchColumnSettings) {
    const operations: NoteSheetPatchOperation[] = []
    const normalizedConfigs = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
    for (const columnIndex of indexes) {
      const header = columnHeaders.value[columnIndex]
      if (!header) {
        continue
      }
      if (configChanged) {
        operations.push({
          op: 'set-column-config',
          column_index: columnIndex,
          column_id: columnEntityIds.value[columnIndex],
          expected_config: currentNormalizedConfigs[header] ?? {},
          config: normalizedConfigs[header] ?? {},
        })
      }
      if (widthChanged) {
        operations.push({
          op: 'set-column-width',
          column_index: columnIndex,
          column_id: columnEntityIds.value[columnIndex],
          expected_width: previousWidths[columnIndex] ?? null,
          width: normalizeColumnWidthValue(columnWidths.value[columnIndex] ?? getEffectiveColumnWidth(columnIndex)),
        })
      }
    }
    queueImmediateColumnConfigPatchSave(operations)
  } else {
    void nextTick(() => {
      scheduleRemoteSave(0)
    })
  }
}

function shouldShowRemoveColumnAction() {
  return shouldShowColumnActions() && !!getSelectionColumnBounds() && columnHeaders.value.length > 1
}

function shouldShowRemoveRowAction() {
  const hot = getHotInstance()
  return shouldShowRowActions() && !!getSelectionRowBounds() && !!hot?.countSourceRows()
}

function isRowRangeWithinData(
  bounds: { start: number; end: number } | null | undefined,
): bounds is { start: number; end: number } {
  return !!bounds && bounds.start >= 0 && bounds.end >= bounds.start && bounds.end < rows.value.length
}

function shouldShowCutRowAction() {
  return isWholeRowSelection() && !isSelectedByCorner() && isRowRangeWithinData(getSelectionRowBounds())
}

function getValidCutRowBounds() {
  if (!isRowRangeWithinData(cutRowBounds)) {
    cutRowBounds = null
    return null
  }
  return cutRowBounds
}

function shouldShowPasteCutRowAction() {
  return !!getValidCutRowBounds() && isWholeRowSelection() && !isSelectedByCorner() && isRowRangeWithinData(getSelectionRowBounds())
}

function getDataRowRangeLabel(bounds: { start: number; end: number }) {
  const startLabel = getSheetRowHeaderLabel(getGridRowIndex(bounds.start))
  const endLabel = getSheetRowHeaderLabel(getGridRowIndex(bounds.end))
  return bounds.start === bounds.end ? `第 ${startLabel} 行` : `第 ${startLabel}-${endLabel} 行`
}

function cutSelectedRows() {
  if (!ensureCanEditData()) {
    return
  }

  const bounds = getSelectionRowBounds()
  if (!isRowRangeWithinData(bounds)) {
    return
  }
  cutRowBounds = { start: bounds.start, end: bounds.end }
  renderCurrentHotWithReason('row-cut-mark')
  ElMessage.success(`已剪切${getDataRowRangeLabel(cutRowBounds)}`)
}

function pasteCutRowsFromSelection(side: 'above' | 'below') {
  if (!ensureCanEditData()) {
    return
  }

  const sourceBounds = getValidCutRowBounds()
  const targetBounds = getSelectionRowBounds()
  if (!sourceBounds || !isRowRangeWithinData(targetBounds)) {
    return
  }

  const targetDataIndex = side === 'above' ? targetBounds.start : targetBounds.end
  if (targetDataIndex >= sourceBounds.start && targetDataIndex <= sourceBounds.end) {
    ElMessage.info('目标行在已剪切行内，无需移动')
    return
  }

  const movedRows = Array.from(
    { length: sourceBounds.end - sourceBounds.start + 1 },
    (_, offset) => sourceBounds.start + offset,
  )
  const movedRowSet = new Set(movedRows)
  let remainingBeforeTarget = 0
  for (let rowIndex = 0; rowIndex < targetDataIndex; rowIndex += 1) {
    if (!movedRowSet.has(rowIndex)) {
      remainingBeforeTarget += 1
    }
  }
  const finalIndex = remainingBeforeTarget + (side === 'below' ? 1 : 0)

  const moved = moveDataRowsToFinalIndex(movedRows, finalIndex)
  if (!moved) {
    ElMessage.warning('当前行无法移动，可能是合并单元格选区不完整')
    return
  }

  cutRowBounds = null
  renderCurrentHotWithReason('row-cut-paste-clear')
  ElMessage.success(`已移动到${getDataRowRangeLabel(targetBounds)}${side === 'above' ? '上方' : '下方'}`)
}

function getSingleSelectedRowDetailIndex() {
  if ((!isSelectedByRowHeader() && !isSelectedByRowMarkerSelection()) || isSelectedByCorner()) {
    return null
  }
  const bounds = getSelectionRowBounds()
  if (!bounds || bounds.start !== bounds.end) {
    return null
  }
  return bounds.start >= 0 && bounds.start < rows.value.length ? bounds.start : null
}

function canOpenSelectedRowDetailDialog() {
  return getSingleSelectedRowDetailIndex() != null
}

function normalizeStudentLookupPersistedSelection(value: unknown): StudentLookupPersistedSelection | null {
  if (!value || typeof value !== 'object') {
    return null
  }

  const record = value as Record<string, unknown>
  const mode = normalizeCellValue(record.mode).trim() === 'questionnaire' ? 'questionnaire' : 'student'
  return {
    version: 1,
    mode,
    sequence: normalizeCellValue(record.sequence).trim(),
    group: normalizeCellValue(record.group).trim(),
    studentKey: normalizeCellValue(record.studentKey).trim(),
    studentGroup: normalizeCellValue(record.studentGroup).trim(),
    studentNumber: normalizeCellValue(record.studentNumber).trim(),
    studentName: normalizeCellValue(record.studentName).trim(),
    nickname: normalizeCellValue(record.nickname).trim(),
    updatedAt: Number(record.updatedAt) || 0,
  }
}

function readStudentLookupPersistedSelection() {
  if (typeof window === 'undefined') {
    return null
  }

  try {
    const raw = window.localStorage.getItem(studentLookupStorageKey.value)
    if (!raw) {
      return null
    }
    return normalizeStudentLookupPersistedSelection(JSON.parse(raw))
  } catch {
    window.localStorage.removeItem(studentLookupStorageKey.value)
    return null
  }
}

function isSameStudentLookupPersistedIdentity(
  option: StudentLookupOption,
  selection: StudentLookupPersistedSelection,
  requireGroup: boolean,
) {
  if (selection.mode === 'questionnaire' || option.mode === 'questionnaire') {
    return !!selection.sequence && option.sequence === selection.sequence
  }
  if (requireGroup && selection.studentGroup && option.group !== selection.studentGroup) {
    return false
  }
  if (selection.studentNumber && option.studentNumber !== selection.studentNumber) {
    return false
  }
  if (selection.studentName && option.studentName !== selection.studentName) {
    return false
  }
  if (selection.nickname && option.nickname !== selection.nickname) {
    return false
  }
  return !!selection.studentNumber || !!selection.studentName || !!selection.nickname
}

function findStudentLookupOptionFromPersistedSelection(
  selection: StudentLookupPersistedSelection | null,
  candidates: StudentLookupOption[] = studentLookupOptions.value,
) {
  if (!selection) {
    return null
  }

  if (selection.studentKey) {
    const keyMatch = candidates.find((option) => option.key === selection.studentKey)
    if (keyMatch) {
      return keyMatch
    }
  }

  return candidates.find((option) => isSameStudentLookupPersistedIdentity(option, selection, true))
    ?? candidates.find((option) => isSameStudentLookupPersistedIdentity(option, selection, false))
    ?? null
}

function persistStudentLookupSelectionToLocalStorage() {
  if (typeof window === 'undefined' || restoringStudentLookupSelection || !shouldShowStudentLookup.value) {
    return
  }

  const option = selectedStudentLookupOption.value
  const payload: StudentLookupPersistedSelection = {
    version: 1,
    mode: studentLookupMode.value,
    sequence: option?.sequence ?? (isStudentLookupQuestionnaireMode.value ? studentLookupStudentKey.value.trim() : ''),
    group: studentLookupGroup.value.trim(),
    studentKey: option?.key ?? '',
    studentGroup: option?.group ?? '',
    studentNumber: option?.studentNumber ?? '',
    studentName: option?.studentName ?? '',
    nickname: option?.nickname ?? '',
    updatedAt: Date.now(),
  }
  window.localStorage.setItem(studentLookupStorageKey.value, JSON.stringify(payload))
}

function restoreStudentLookupSelectionFromLocalStorage() {
  const selection = readStudentLookupPersistedSelection()
  const matchedOption = findStudentLookupOptionFromPersistedSelection(selection)
  const savedGroup = selection?.group ?? ''
  const nextGroup = !isStudentLookupQuestionnaireMode.value && savedGroup && studentLookupGroupOptions.value.includes(savedGroup)
    ? savedGroup
    : ''
  const nextStudentKey = matchedOption && (!nextGroup || matchedOption.group === nextGroup)
    ? matchedOption.key
    : ''

  restoringStudentLookupSelection = true
  studentLookupGroup.value = nextGroup
  studentLookupStudentKey.value = nextStudentKey
  void nextTick(() => {
    restoringStudentLookupSelection = false
  })
}

function getResolvedCellValueStyle(rowIndex: number, columnIndex: number, renderedText: string) {
  const gridRow = getGridRowIndex(rowIndex)
  const anchor = getMergeAnchorForGridCell(gridRow, columnIndex)
  const renderColumn = anchor.column
  if (renderColumn < 0) {
    return null
  }

  const dataRow = anchor.row >= 0 ? getDataRowIndex(anchor.row) : rowIndex
  const documentRow = anchor.documentRow >= 0 ? anchor.documentRow : getDocumentGridRowIndex(gridRow)
  const header = columnHeaders.value[renderColumn] ?? ''
  const columnConfig = header ? columnConfigs.value[header] : undefined
  const cellStyle = documentRow >= 0 ? getCellStyleAt(documentRow, renderColumn) : null
  const columnFontSize = getColumnFontSizeFromConfig(columnConfig)
  const detailFontSize = Math.max(columnFontSize, DETAIL_VALUE_MIN_FONT_SIZE)
  let backgroundColor = getPluginRowBackgroundColor(dataRow)
  let textColor = ''
  let fontFamilyStyle = getColumnFontFamilyStyle(columnConfig)
  let fontSizeStyle = ''
  let lineHeightStyle = ''
  let textAlignStyle = resolveColumnTextAlign(columnConfig)

  if (detailFontSize !== DEFAULT_COLUMN_FONT_SIZE) {
    fontSizeStyle = `${detailFontSize}px`
    lineHeightStyle = `${getColumnLineHeightFromFontSize(detailFontSize)}px`
  }

  const hashColorStyle = getCellHashColorStyle(renderColumn, columnConfig, renderedText)
  if (hashColorStyle?.backgroundColor) {
    backgroundColor = hashColorStyle.backgroundColor
  }
  if (hashColorStyle?.color) {
    textColor = hashColorStyle.color
  }

  const accentStyle = getCellAccentStyle(dataRow, renderColumn)
  if (accentStyle) {
    backgroundColor = accentStyle.backgroundColor
  }

  const conditionalBackgroundColor = getConditionalCellBackgroundColor(renderColumn, renderedText)
  if (conditionalBackgroundColor) {
    backgroundColor = conditionalBackgroundColor
  }

  if (cellStyle?.background_color) {
    backgroundColor = cellStyle.background_color
  }
  if (cellStyle?.text_color) {
    textColor = cellStyle.text_color
  }
  if (cellStyle?.font_family) {
    fontFamilyStyle = getCellFontFamilyStyle(cellStyle.font_family)
  }
  if (cellStyle?.font_size) {
    fontSizeStyle = `${cellStyle.font_size}px`
    lineHeightStyle = `${getColumnLineHeightFromFontSize(cellStyle.font_size)}px`
  }
  if (cellStyle?.text_align) {
    textAlignStyle = cellStyle.text_align
  }

  if (isSyntheticEmptyDisplayRow(dataRow)) {
    backgroundColor = ''
  }

  const style: SheetResolvedCellValueStyle = {}
  if (backgroundColor) {
    style.backgroundColor = backgroundColor
  }
  if (textColor) {
    style.color = textColor
  }
  if (fontFamilyStyle) {
    style.fontFamily = fontFamilyStyle
  }
  if (fontSizeStyle) {
    style.fontSize = fontSizeStyle
  }
  if (lineHeightStyle) {
    style.lineHeight = lineHeightStyle
  }
  if (textAlignStyle) {
    style.textAlign = textAlignStyle
  }
  return style
}

function buildRowDetail(rowIndex: number): SheetRowDetail | null {
  if (rowIndex < 0 || rowIndex >= rows.value.length) {
    return null
  }

  const row = normalizeRow(rows.value[rowIndex], columnHeaders.value)
  const gridRow = getGridRowIndex(rowIndex)
  const documentGridRow = getDocumentGridRowIndex(gridRow)
  const rowLabel = getSheetRowHeaderLabel(gridRow)
  const items = columnHeaders.value
    .map((header, columnIndex): SheetRowDetailItem | null => {
      if (columnConfigs.value[header]?.hidden === true) {
        return null
      }

      const rawValue = row[columnIndex] ?? ''
      const normalizedRawValue = normalizeCellValue(rawValue)
      const link = getCellLinkAt(documentGridRow, columnIndex)
      const action = getCellActionAt(documentGridRow, columnIndex)
      const displayValue = action
        ? getCellActionDisplayLabel(action, normalizedRawValue)
        : getCellDisplayText(rowIndex, columnIndex, rawValue)
      const linkDisplayValue = link ? (displayValue || link.title || link.url) : displayValue
      const value = normalizeCellValue(linkDisplayValue)
      const editValue = action ? normalizedRawValue : getCellEditText(columnIndex, rawValue)
      return {
        columnIndex,
        marker: getColumnMarkerLabel(columnIndex),
        label: header || createFallbackHeader(columnIndex),
        rawValue: editValue,
        value,
        empty: !value.trim(),
        editable: canEditDataColumn(columnIndex) && !action,
        valueStyle: getResolvedCellValueStyle(rowIndex, columnIndex, value),
        link,
      }
    })
    .filter((item): item is SheetRowDetailItem => !!item)

  return { rowIndex, rowLabel, items }
}

function getRowDetailIndex() {
  const target = rowDetailTarget
  if (!target) return -1
  if (target.rowId) return dataRowEntityIds.value.indexOf(target.rowId)
  return getLocalDataRowIndexFromDocumentDataIndex(target.documentIndex)
}

function updateRowDetailItemValue(detail: SheetRowDetail, columnIndex: number, columnId: string, value: string) {
  if (rowDetail.value !== detail || workspaceLoading.value || !canReadSheet.value || !canEditDataColumn(columnIndex)
    || !columnHeaders.value[columnIndex] || columnConfigs.value[columnHeaders.value[columnIndex]]?.hidden
    || getColumnEntityId(columnIndex) !== columnId) {
    return
  }

  const nextValue = normalizeCellInputValueForColumn(value, columnIndex)
  if (detail.mode === 'new_registration_student') {
    const item = detail.items.find(field => field.columnIndex === columnIndex)
    if (item) {
      item.rawValue = nextValue
      item.value = nextValue
      item.empty = !nextValue.trim()
    }
    return
  }

  const rowIndex = getRowDetailIndex()
  const gridRow = getGridRowIndex(rowIndex)
  if (rowIndex < 0 || rowIndex >= rows.value.length || getCellActionAt(getDocumentGridRowIndex(gridRow), columnIndex)) {
    return
  }

  const hot = getHotInstance()
  if (hot && gridRow >= sheetHeaderRowCount.value) {
    hot.setDataAtCell(gridRow, toHotColumnIndex(columnIndex), nextValue, 'row-detail')
    return
  }

  const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
  const previousValue = normalizeCellInputValueForColumn(
    normalizeCellValue(nextRows[rowIndex]?.[columnIndex] ?? ''),
    columnIndex,
  )
  nextRows[rowIndex][columnIndex] = nextValue
  suppressNextRemoteSaveWatcher = true
  rows.value = nextRows
  const documentRowIndex = getDocumentRowIndex(rowIndex)
  const documentGridRow = sheetHeaderRowCount.value + documentRowIndex
  const rowId = ensureDocumentRowEntityId(documentGridRow)
  queueImmediateCellPatchSave([{
    op: 'set-cell-value',
    row_index: documentRowIndex,
    column_index: columnIndex,
    ...(rowId ? { row_id: rowId } : {}),
    ...(columnId ? { column_id: columnId } : {}),
    expected_value: previousValue,
    value: nextValue,
  }])
}

function getStudentLookupSectionTitle(columnIndex: number) {
  const topGroupRow = normalizedHeaderGroups.value[0]
  if (!topGroupRow?.length) {
    return ''
  }

  let startColumn = 0
  for (const cell of topGroupRow) {
    const colspan = Math.max(1, cell.colspan ?? 1)
    const endColumn = startColumn + colspan - 1
    if (columnIndex >= startColumn && columnIndex <= endColumn) {
      return normalizeCellValue(cell.label).trim()
    }
    startColumn += colspan
  }
  return ''
}

function openRowDetailDialog(rowIndex: number) {
  const detail = buildRowDetail(rowIndex)
  if (!detail) {
    return
  }
  rowDetailTarget = {
    rowId: dataRowEntityIds.value[rowIndex] ?? '',
    documentIndex: getDocumentRowIndex(rowIndex),
  }
  rowDetail.value = detail
}

function closeRowDetailDialog() {
  rowDetailTarget = null
  rowDetail.value = null
}

function buildNewRegistrationStudentRowDetail(targetDataIndex: number): SheetRowDetail {
  const row = createEmptyRow(columnHeaders.value.length)
  const groupColumn = getHeaderColumnIndex(STUDENT_LOOKUP_GROUP_HEADER)
  const sequenceColumn = getHeaderColumnIndex(STUDENT_LOOKUP_SEQUENCE_HEADER)
  const submittedAtColumn = getHeaderColumnIndex(STUDENT_LOOKUP_SUBMITTED_AT_HEADER)
  const now = new Date()
  const groupValue = getRegistrationStudentGroupDefaultValue(targetDataIndex)
  if (groupColumn >= 0 && groupValue) {
    row[groupColumn] = groupValue
  }
  if (submittedAtColumn >= 0) {
    row[submittedAtColumn] = createDefaultRegistrationSubmittedAtValue(now)
    applyRegistrationTrackingValuesToRow(row, row[submittedAtColumn], now)
  }
  if (sequenceColumn >= 0) {
    row[sequenceColumn] = normalizeCellInputValueForColumn(
      getNextRegistrationSequenceValue(-1, groupValue),
      sequenceColumn,
    )
  }

  const items = columnHeaders.value
    .map((header, columnIndex): SheetRowDetailItem | null => {
      if (columnConfigs.value[header]?.hidden === true) {
        return null
      }

      const rawValue = row[columnIndex] ?? ''
      const value = normalizeCellValue(rawValue)
      return {
        columnIndex,
        marker: getColumnMarkerLabel(columnIndex),
        label: header || createFallbackHeader(columnIndex),
        rawValue,
        value,
        empty: !value.trim(),
        editable: canEditDataColumn(columnIndex),
        valueStyle: null,
        link: null,
      }
    })
    .filter((item): item is SheetRowDetailItem => !!item)

  return {
    rowIndex: -1,
    rowLabel: '',
    items,
    mode: 'new_registration_student',
    insertIndex: targetDataIndex,
  }
}

function openNewRegistrationStudentDialog(targetDataIndex: number) {
  rowDetailTarget = null
  rowDetail.value = buildNewRegistrationStudentRowDetail(targetDataIndex)
}

function confirmNewRegistrationStudentRow() {
  const detail = rowDetail.value
  if (detail?.mode !== 'new_registration_student') {
    return
  }
  if (!ensureCanEditData()) {
    return
  }

  const hot = getHotInstance()
  const targetDataIndex = Math.max(0, Math.min(detail.insertIndex ?? rows.value.length, rows.value.length))
  const nextRow = createEmptyRow(columnHeaders.value.length)
  for (const item of detail.items) {
    if (item.columnIndex < 0 || item.columnIndex >= nextRow.length) {
      continue
    }
    nextRow[item.columnIndex] = normalizeCellInputValueForColumn(normalizeCellValue(item.rawValue), item.columnIndex)
  }

  const templateDataIndex = targetDataIndex > 0
    ? targetDataIndex - 1
    : (rows.value.length > 0 ? 0 : -1)
  pushLocalUndoSnapshot()

  if (hot) {
    pendingRowInsertionTemplate = createRowInsertionTemplate(templateDataIndex, targetDataIndex)
    try {
      hot.alter('insert_row_above', getGridRowIndex(targetDataIndex), 1)
    } finally {
      pendingRowInsertionTemplate = null
    }

    const gridRow = getGridRowIndex(targetDataIndex)
    nextRow.forEach((value, columnIndex) => {
      hot.setDataAtCell(gridRow, toHotColumnIndex(columnIndex), value, 'registration-add-student')
    })
  } else {
    const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
    nextRows.splice(targetDataIndex, 0, nextRow)
    rows.value = nextRows
    scheduleRemoteSave()
  }

  closeRowDetailDialog()
  void nextTick(() => {
    selectRowFromMarker(getGridRowIndex(targetDataIndex))
  })
}

function openSelectedRowDetailDialog() {
  const rowIndex = getSingleSelectedRowDetailIndex()
  if (rowIndex == null) {
    return
  }
  openRowDetailDialog(rowIndex)
}

function openStudentLookupFeedbackDialog() {
  const option = selectedStudentLookupOption.value
  if (!option) {
    return
  }

  studentLookupFeedbackCorrectionRequest.value = ''
  studentLookupFeedbackError.value = ''
  studentLookupFeedbackLastSubmittedKey.value = ''
  studentLookupFeedbackSubmittedAt.value = ''
  studentLookupFeedbackDialogVisible.value = true
}

function resetStudentLookupFeedbackHistory() {
  studentLookupFeedbackHistoryError.value = ''
  studentLookupFeedbackHistoryRequestId += 1
  studentLookupFeedbackHistoryItems.value = []
  studentLookupFeedbackHistoryTotal.value = 0
  studentLookupFeedbackHistoryLoading.value = false
}

async function loadStudentLookupFeedbackHistory() {
  const courseName = studentLookupFeedbackCourseName.value.trim()
  const studentName = studentLookupFeedbackStudentName.value.trim()
  if (!courseName || !studentName) {
    resetStudentLookupFeedbackHistory()
    return
  }

  const requestId = studentLookupFeedbackHistoryRequestId + 1
  studentLookupFeedbackHistoryRequestId = requestId
  studentLookupFeedbackHistoryItems.value = []
  studentLookupFeedbackHistoryTotal.value = 0
  studentLookupFeedbackHistoryError.value = ''
  studentLookupFeedbackHistoryLoading.value = true
  try {
    const { fetchAttendanceFeedbackHistory } = await loadAttendanceApi()
    const result = await fetchAttendanceFeedbackHistory({
      course_name: courseName,
      student_name: studentName,
      include_all: true,
    })
    if (requestId !== studentLookupFeedbackHistoryRequestId) {
      return
    }
    studentLookupFeedbackHistoryItems.value = result.items || []
    studentLookupFeedbackHistoryTotal.value = result.total || 0
  } catch {
    if (requestId !== studentLookupFeedbackHistoryRequestId) {
      return
    }
    studentLookupFeedbackHistoryError.value = '历史记录读取失败，请重新选择学员重试。'
    studentLookupFeedbackHistoryItems.value = []
    studentLookupFeedbackHistoryTotal.value = 0
  } finally {
    if (requestId === studentLookupFeedbackHistoryRequestId) {
      studentLookupFeedbackHistoryLoading.value = false
    }
  }
}

async function submitStudentLookupFeedback() {
  if (studentLookupFeedbackSubmitting.value || hasSubmittedStudentLookupFeedbackDraft.value) return
  studentLookupFeedbackError.value = ''
  const option = selectedStudentLookupOption.value
  const { workbookId, sheetId } = props
  const generation = userStore.getGeneration()
  const stillCurrent = () => props.sheetId === sheetId && props.workbookId === workbookId
    && userStore.getGeneration() === generation && selectedStudentLookupOption.value?.key === option?.key
  const courseName = studentLookupFeedbackCourseName.value.trim()
  const studentId = studentLookupFeedbackStudentId.value
  const studentName = studentLookupFeedbackStudentName.value.trim()
  const correctionRequest = studentLookupFeedbackCorrectionRequest.value.trim()

  if (!option) {
    studentLookupFeedbackError.value = '请先选择学员'
    return
  }
  if (!courseName) {
    studentLookupFeedbackError.value = '未识别所属课程'
    return
  }
  if (!studentId) {
    studentLookupFeedbackError.value = '当前学员缺少学号'
    return
  }
  if (!studentName) {
    studentLookupFeedbackError.value = '当前学员缺少姓名'
    return
  }
  if (!correctionRequest) {
    studentLookupFeedbackError.value = '请填写修正需求'
    return
  }

  studentLookupFeedbackSubmitting.value = true
  try {
    const { submitAttendanceFeedback } = await loadAttendanceApi()
    if (!stillCurrent()) return
    const saved = await submitAttendanceFeedback({
      course_name: courseName,
      student_id_text: studentId,
      student_name: studentName,
      correction_request: correctionRequest,
      extra_note: '',
      workbook_id: workbookId ?? null,
      sheet_id: sheetId ?? null,
    })
    if (!stillCurrent()) return
    studentLookupFeedbackCorrectionRequest.value = correctionRequest
    studentLookupFeedbackLastSubmittedKey.value = studentLookupFeedbackCurrentDraftKey.value
    studentLookupFeedbackSubmittedAt.value = saved.submitted_at_text || new Date().toLocaleString('zh-CN', { hour12: false })
    void loadStudentLookupFeedbackHistory()
  } catch (error) {
    if (stillCurrent()) studentLookupFeedbackError.value = getSheetActionErrorMessage(error, '提交反馈失败')
  } finally {
    studentLookupFeedbackSubmitting.value = false
  }
}

function getNextCustomColumnNumber(headers: string[]) {
  const usedNumbers = headers
    .map((header) => header.match(new RegExp(`^${CUSTOM_COLUMN_PREFIX}(\\d+)$`)))
    .filter((match): match is RegExpMatchArray => !!match)
    .map((match) => Number(match[1]))
    .filter((value) => Number.isFinite(value))

  return usedNumbers.length ? Math.max(...usedNumbers) + 1 : 1
}

function createCustomColumnNames(amount: number, existingHeaders = columnHeaders.value) {
  const nextHeaders = [...existingHeaders]
  const names: string[] = []
  let nextNumber = getNextCustomColumnNumber(nextHeaders)

  while (names.length < amount) {
    const candidate = `${CUSTOM_COLUMN_PREFIX}${nextNumber}`
    nextNumber += 1
    if (nextHeaders.includes(candidate) || names.includes(candidate)) {
      continue
    }
    names.push(candidate)
  }

  return names
}

function cloneColumnConfigForInsertedColumn(source: SheetColumnConfig | undefined) {
  if (!source) {
    return null
  }

  const config = { ...source }
  delete config.hidden
  delete config.restore_index
  delete config.note
  delete config.header_link
  return Object.keys(config).length ? { ...config } : null
}

function createColumnInsertionTemplate(templateColumnIndex: number, targetIndex: number): ColumnInsertionTemplate | null {
  const header = columnHeaders.value[templateColumnIndex]
  if (!header) {
    return null
  }

  const normalizedConfigs = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
  const config = cloneColumnConfigForInsertedColumn(normalizedConfigs[header])
  const width = normalizeColumnWidthValue(columnWidths.value[templateColumnIndex] ?? getEffectiveColumnWidth(templateColumnIndex))
  const cellStyles = Object.entries(cellMeta.value)
    .map(([key, meta]) => {
      const position = parseCellMetaKey(key)
      if (!position || position.column !== templateColumnIndex) {
        return null
      }

      const style = normalizeCellStyle(meta.style)
      return style ? { row: position.row, style } : null
    })
    .filter((item): item is ColumnInsertionTemplate['cellStyles'][number] => !!item)

  return { targetIndex, width, config, cellStyles }
}

function applyColumnInsertionTemplate(
  headers: string[],
  index: number,
  amount: number,
  template: ColumnInsertionTemplate | null,
) {
  const normalizedConfigs = normalizeColumnConfigs(columnConfigs.value, headers)
  if (!template || template.targetIndex !== index) {
    return normalizedConfigs
  }

  for (let offset = 0; offset < amount; offset += 1) {
    const header = headers[index + offset]
    if (header && template.config) {
      normalizedConfigs[header] = { ...template.config }
    }
  }
  return normalizeColumnConfigs(normalizedConfigs, headers)
}

function applyColumnInsertionTemplateCellStyles(index: number, amount: number, template: ColumnInsertionTemplate | null) {
  if (!template || template.targetIndex !== index || !template.cellStyles.length) {
    return
  }

  const nextMeta = { ...cellMeta.value }
  for (const cell of template.cellStyles) {
    for (let offset = 0; offset < amount; offset += 1) {
      const key = createCellMetaKey(cell.row, index + offset)
      const entry = normalizeCellMetaEntry({ ...(nextMeta[key] ?? {}), style: { ...cell.style } })
      if (entry) {
        nextMeta[key] = entry
      } else {
        delete nextMeta[key]
      }
    }
  }
  cellMeta.value = normalizeCellMetaMap(nextMeta, columnHeaders.value.length)
}

function getDocumentGridRowIndexForDataRow(dataRowIndex: number) {
  return sheetHeaderRowCount.value + getDocumentRowIndex(dataRowIndex)
}

function createRowInsertionTemplate(templateDataIndex: number, targetDataIndex: number): RowInsertionTemplate | null {
  if (templateDataIndex < 0 || templateDataIndex >= rows.value.length) {
    return null
  }

  const sourceDocumentRow = getDocumentGridRowIndexForDataRow(templateDataIndex)
  const targetDocumentRow = getDocumentGridRowIndexForDataRow(targetDataIndex)
  const cellStyles = Object.entries(cellMeta.value)
    .map(([key, meta]) => {
      const position = parseCellMetaKey(key)
      if (!position || position.row !== sourceDocumentRow || position.column >= columnHeaders.value.length) {
        return null
      }

      const style = normalizeCellStyle(meta.style)
      return style ? { column: position.column, style } : null
    })
    .filter((item): item is RowInsertionTemplate['cellStyles'][number] => !!item)

  return { targetDocumentRow, cellStyles }
}

function applyRowInsertionTemplateCellStyles(startDocumentRow: number, amount: number, template: RowInsertionTemplate | null) {
  if (!template || template.targetDocumentRow !== startDocumentRow || !template.cellStyles.length) {
    return
  }

  const nextMeta = { ...cellMeta.value }
  for (let offset = 0; offset < amount; offset += 1) {
    for (const cell of template.cellStyles) {
      const key = createCellMetaKey(startDocumentRow + offset, cell.column)
      const entry = normalizeCellMetaEntry({ ...(nextMeta[key] ?? {}), style: { ...cell.style } })
      if (entry) {
        nextMeta[key] = entry
      } else {
        delete nextMeta[key]
      }
    }
  }
  cellMeta.value = normalizeCellMetaMap(nextMeta, columnHeaders.value.length)
}

function insertColumnFromSelection(side: 'left' | 'right', amount = 1) {
  if (!ensureCanEditConfig()) {
    return
  }

  const hot = getHotInstance()
  if (!hot) {
    return
  }

  const bounds = getSelectionColumnBounds()
  const columnAmount = normalizeColumnInsertAmount(amount)
  const targetIndex = bounds
    ? (side === 'left' ? bounds.start : bounds.end + 1)
    : columnHeaders.value.length
  const templateColumnIndex = bounds
    ? (side === 'left' ? bounds.start : bounds.end)
    : columnHeaders.value.length - 1

  pushLocalUndoSnapshot()
  pendingColumnInsertionTemplate = createColumnInsertionTemplate(templateColumnIndex, targetIndex)
  try {
    hot.alter('insert_col_start', toHotColumnIndex(targetIndex), columnAmount)
  } finally {
    pendingColumnInsertionTemplate = null
  }
}

function insertRowFromSelection(side: 'above' | 'below', amount = 1) {
  if (!ensureCanEditData()) {
    return
  }

  const hot = getHotInstance()
  if (!hot) {
    return
  }

  const bounds = getSelectionRowBounds()
  const rowAmount = normalizeRowInsertAmount(amount)
  const targetDataIndex = bounds
    ? (side === 'above' ? bounds.start : bounds.end + 1)
    : rows.value.length
  const templateDataIndex = bounds
    ? (side === 'above' ? bounds.start : bounds.end)
    : rows.value.length - 1

  pushLocalUndoSnapshot()
  pendingRowInsertionTemplate = createRowInsertionTemplate(templateDataIndex, targetDataIndex)
  try {
    hot.alter('insert_row_above', getGridRowIndex(targetDataIndex), rowAmount)
  } finally {
    pendingRowInsertionTemplate = null
  }
}

function isArchivedRegistrationRowForInsert(row: SheetRow, now = new Date()) {
  const submittedAtColumn = getHeaderColumnIndex(STUDENT_LOOKUP_SUBMITTED_AT_HEADER)
  const normalizedRow = normalizeRow(row, columnHeaders.value)

  if (submittedAtColumn < 0) {
    return false
  }
  const submittedAt = getRegistrationSubmittedAtDate(normalizedRow[submittedAtColumn])
  if (!submittedAt) {
    return false
  }

  const submittedDate = new Date(submittedAt.getFullYear(), submittedAt.getMonth(), submittedAt.getDate())
  return submittedDate < getRegistrationCutoffDate(now)
}

function getRegistrationStudentInsertDataIndex() {
  if (!isNianzhuChuangguanWorkbook.value) {
    return rows.value.length
  }

  const now = new Date()
  const archivedIndex = rows.value.findIndex((row) => isArchivedRegistrationRowForInsert(row, now))
  return archivedIndex >= 0 ? archivedIndex : rows.value.length
}

function getRegistrationStudentGroupDefaultValue(targetDataIndex: number) {
  const groupColumn = getHeaderColumnIndex(STUDENT_LOOKUP_GROUP_HEADER)
  if (groupColumn < 0 || targetDataIndex < 0) {
    return ''
  }

  const currentGroup = normalizeCellValue(rows.value[targetDataIndex]?.[groupColumn]).trim()
  if (currentGroup) {
    return currentGroup
  }

  let groupValue = ''
  for (let rowIndex = targetDataIndex - 1; rowIndex >= 0; rowIndex -= 1) {
    groupValue = normalizeCellValue(rows.value[rowIndex]?.[groupColumn]).trim()
    if (groupValue) {
      break
    }
  }
  if (!groupValue) {
    return ''
  }

  return normalizeCellInputValueForColumn(groupValue, groupColumn)
}

function applyRegistrationStudentGroupDefault(targetDataIndex: number) {
  const groupColumn = getHeaderColumnIndex(STUDENT_LOOKUP_GROUP_HEADER)
  if (groupColumn < 0 || targetDataIndex < 0 || targetDataIndex >= rows.value.length) {
    return ''
  }

  const nextValue = getRegistrationStudentGroupDefaultValue(targetDataIndex)
  if (!nextValue) {
    return ''
  }

  const hot = getHotInstance()
  const gridRow = getGridRowIndex(targetDataIndex)
  if (hot && gridRow >= sheetHeaderRowCount.value) {
    hot.setDataAtCell(gridRow, toHotColumnIndex(groupColumn), nextValue, 'registration-add-student')
    return nextValue
  }

  const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
  nextRows[targetDataIndex][groupColumn] = nextValue
  rows.value = nextRows
  scheduleRemoteSave()
  return nextValue
}

const REGISTRATION_GROUP_SEQUENCE_PATTERN = /^\s*(\d{1,3})\s*(?:[_\-－–—]|组)\s*(\d{1,4})\s*(?:号)?\s*$/
const REGISTRATION_CHINESE_DIGITS: Record<string, number> = {
  零: 0,
  〇: 0,
  一: 1,
  二: 2,
  两: 2,
  三: 3,
  四: 4,
  五: 5,
  六: 6,
  七: 7,
  八: 8,
  九: 9,
}

function parseRegistrationChineseInteger(value: string) {
  const text = value.trim()
  if (!text) {
    return null
  }
  if (/^\d+$/.test(text)) {
    return Number(text)
  }
  if ([...text].some((char) => !(char in REGISTRATION_CHINESE_DIGITS) && char !== '十')) {
    return null
  }
  if (text.includes('十')) {
    const [left, right = ''] = text.split('十')
    const tens = left ? REGISTRATION_CHINESE_DIGITS[left] : 1
    const ones = right ? REGISTRATION_CHINESE_DIGITS[right] : 0
    return tens == null || ones == null ? null : tens * 10 + ones
  }
  if (text.length === 1) {
    return REGISTRATION_CHINESE_DIGITS[text] ?? null
  }
  const digits = [...text].map((char) => REGISTRATION_CHINESE_DIGITS[char])
  return digits.some((digit) => digit == null) ? null : Number(digits.join(''))
}

function parseRegistrationGroupNumber(value: unknown) {
  const text = normalizeCellValue(value).trim()
  if (!text) {
    return null
  }
  const digitMatch = text.match(/(?:第\s*)?(\d{1,3})\s*(?:小组|组)/)
  if (digitMatch) {
    return String(Number(digitMatch[1]))
  }
  const chineseMatch = text.match(/(?:第\s*)?([零〇一二两三四五六七八九十]{1,4})\s*(?:小组|组)/)
  if (chineseMatch) {
    const number = parseRegistrationChineseInteger(chineseMatch[1])
    return number && number > 0 ? String(number) : null
  }
  return null
}

function parseRegistrationGroupedSequenceValue(value: unknown) {
  const text = normalizeCellValue(value).trim()
  const match = text.match(REGISTRATION_GROUP_SEQUENCE_PATTERN)
  if (!match) {
    return null
  }
  return {
    group: String(Number(match[1])),
    member: Number(match[2]),
    width: Math.max(match[2].length, 2),
  }
}

function parseRegistrationSequenceValue(value: unknown) {
  const text = normalizeCellValue(value).trim()
  if (!text) {
    return null
  }

  if (!/^\d+(?:\.0+)?$/.test(text)) {
    return null
  }

  const integerValue = Math.floor(Number(text))
  return integerValue >= 0 ? integerValue : null
}

function shouldUseRegistrationGroupedSequenceForInsert() {
  const sequenceColumn = getHeaderColumnIndex(STUDENT_LOOKUP_SEQUENCE_HEADER)
  const groupColumn = getHeaderColumnIndex(STUDENT_LOOKUP_GROUP_HEADER)
  if (sequenceColumn < 0) {
    return false
  }

  const plainSequenceGroups = new Map<number, Set<string>>()
  for (const row of rows.value) {
    if (parseRegistrationGroupedSequenceValue(row?.[sequenceColumn])) {
      return true
    }
    if (groupColumn < 0) {
      continue
    }
    const groupNumber = parseRegistrationGroupNumber(row?.[groupColumn])
    const sequence = parseRegistrationSequenceValue(row?.[sequenceColumn])
    if (!groupNumber || sequence == null) {
      continue
    }
    const groups = plainSequenceGroups.get(sequence) ?? new Set<string>()
    groups.add(groupNumber)
    plainSequenceGroups.set(sequence, groups)
    if (groups.size > 1) {
      return true
    }
  }
  return false
}

function getNextRegistrationSequenceValue(targetDataIndex: number, preferredGroup = '') {
  const sequenceColumn = getHeaderColumnIndex(STUDENT_LOOKUP_SEQUENCE_HEADER)
  if (sequenceColumn < 0) {
    return ''
  }

  const groupColumn = getHeaderColumnIndex(STUDENT_LOOKUP_GROUP_HEADER)
  const groupNumber = parseRegistrationGroupNumber(preferredGroup)
    ?? (groupColumn >= 0 ? parseRegistrationGroupNumber(rows.value[targetDataIndex]?.[groupColumn]) : null)
  if (groupNumber && shouldUseRegistrationGroupedSequenceForInsert()) {
    let maxMember = 0
    let width = 2
    rows.value.forEach((row, rowIndex) => {
      if (rowIndex === targetDataIndex) {
        return
      }
      const grouped = parseRegistrationGroupedSequenceValue(row?.[sequenceColumn])
      if (grouped?.group === groupNumber) {
        maxMember = Math.max(maxMember, grouped.member)
        width = Math.max(width, grouped.width)
        return
      }
      if (groupColumn >= 0 && parseRegistrationGroupNumber(row?.[groupColumn]) === groupNumber) {
        const sequence = parseRegistrationSequenceValue(row?.[sequenceColumn])
        if (sequence != null) {
          maxMember = Math.max(maxMember, sequence)
        }
      }
    })
    return `${groupNumber}_${String(maxMember + 1).padStart(width, '0')}`
  }

  const maxSequence = rows.value.reduce((maxValue, row, rowIndex) => {
    if (rowIndex === targetDataIndex) {
      return maxValue
    }

    const sequence = parseRegistrationSequenceValue(row[sequenceColumn])
    return sequence == null ? maxValue : Math.max(maxValue, sequence)
  }, 0)
  return String(maxSequence + 1)
}

function applyRegistrationStudentSequenceDefault(targetDataIndex: number, preferredGroup = '') {
  const sequenceColumn = getHeaderColumnIndex(STUDENT_LOOKUP_SEQUENCE_HEADER)
  if (sequenceColumn < 0 || targetDataIndex < 0 || targetDataIndex >= rows.value.length) {
    return
  }

  if (normalizeCellValue(rows.value[targetDataIndex]?.[sequenceColumn]).trim()) {
    return
  }

  const nextValue = normalizeCellInputValueForColumn(getNextRegistrationSequenceValue(targetDataIndex, preferredGroup), sequenceColumn)
  const hot = getHotInstance()
  const gridRow = getGridRowIndex(targetDataIndex)
  if (hot && gridRow >= sheetHeaderRowCount.value) {
    hot.setDataAtCell(gridRow, toHotColumnIndex(sequenceColumn), nextValue, 'registration-add-student')
    return
  }

  const nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))
  nextRows[targetDataIndex][sequenceColumn] = nextValue
  rows.value = nextRows
  scheduleRemoteSave()
}

function addRegistrationStudentRow() {
  if (!ensureCanEditData()) {
    return
  }

  const targetDataIndex = getRegistrationStudentInsertDataIndex()
  openNewRegistrationStudentDialog(targetDataIndex)
}

function removeSelectedColumns() {
  if (!ensureCanEditConfig()) {
    return
  }

  const hot = getHotInstance()
  const bounds = getSelectionColumnBounds()
  if (!hot || !bounds || columnHeaders.value.length <= 1) {
    return
  }

  pushLocalUndoSnapshot()
  hot.alter('remove_col', toHotColumnIndex(bounds.start), bounds.end - bounds.start + 1)
}

function hideSelectedColumns() {
  if (!ensureCanEditConfig()) {
    return
  }

  const bounds = getSelectionColumnBounds()
  if (!bounds || !shouldShowHideColumnAction()) {
    return
  }

  const nextConfigs = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
  for (let index = bounds.start; index <= bounds.end; index += 1) {
    const header = columnHeaders.value[index]
    if (!header) {
      continue
    }
    nextConfigs[header] = {
      ...(nextConfigs[header] ?? {}),
      hidden: true,
    }
    delete nextConfigs[header].restore_index
  }

  clearEditingColumnState()
  closeColumnNotePopover()
  suppressNextRemoteSaveWatcher = true
  columnConfigs.value = nextConfigs
  refreshGridStructure()
  void refreshComputedRowHeights()
  queueImmediateColumnConfigPatchSave(
    Array.from({ length: bounds.end - bounds.start + 1 }, (_, offset): NoteSheetPatchOperation => ({
      op: 'set-column-hidden',
      column_index: bounds.start + offset,
      hidden: true,
    })),
  )
}

function isVisibleColumnEmpty(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  if (!header || columnConfigs.value[header]?.hidden === true) {
    return false
  }

  return rows.value.every((row, rowIndex) => {
    const normalizedRow = normalizeRow(row, columnHeaders.value)
    const value = getCellSemanticValue(rowIndex, columnIndex, normalizedRow[columnIndex])
    return !normalizeCellValue(value).trim()
  })
}

function getEmptyVisibleColumnIndexes() {
  return columnHeaders.value
    .map((_, index) => (isVisibleColumnEmpty(index) ? index : -1))
    .filter((index) => index >= 0)
}

function looksLikeUrlValue(value: string) {
  return /^(?:https?:\/\/|www\.)/i.test(value)
}

function isColumnLikelyOptionFilter(columnIndex: number) {
  const header = columnHeaders.value[columnIndex]
  if (!header || columnConfigs.value[header]?.hidden === true) {
    return false
  }

  const values: string[] = []
  for (const [rowIndex, row] of rows.value.entries()) {
    const normalizedRow = normalizeRow(row, columnHeaders.value)
    const value = normalizeColumnFilterOptionValue(
      getCellDisplayText(rowIndex, columnIndex, normalizedRow[columnIndex]),
    )
    if (value) {
      values.push(value)
    }
  }
  if (values.length < 3) {
    return false
  }

  const distinctValues = new Set(values)
  const distinctCount = distinctValues.size
  if (distinctCount < 2 || distinctCount >= values.length || distinctCount > 200) {
    return false
  }

  const distinctRatio = distinctCount / values.length
  const maxDistinctRatio = values.length >= 30 ? 0.6 : 0.7
  if (distinctRatio > maxDistinctRatio) {
    return false
  }

  let totalLength = 0
  let urlCount = 0
  for (const value of distinctValues) {
    if (value.length > 80 || /[\r\n]/.test(value)) {
      return false
    }
    totalLength += value.length
    if (looksLikeUrlValue(value)) {
      urlCount += 1
    }
  }

  if (urlCount > 0 && urlCount / distinctCount >= 0.5) {
    return false
  }
  return totalLength / distinctCount <= 40
}

function getDetectableOptionFilterColumnIndexes() {
  return columnHeaders.value
    .map((header, index) => {
      if (!isColumnLikelyOptionFilter(index)) {
        return -1
      }
      const config = normalizeColumnConfig(columnConfigs.value[header])
      return config.value_mode === 'fixed_options' && config.filter_enabled ? -1 : index
    })
    .filter((index) => index >= 0)
}

function detectAndSetOptionFilters() {
  if (!ensureCanEditConfig()) {
    return
  }

  const indexes = getDetectableOptionFilterColumnIndexes()
  if (!indexes.length) {
    ElMessage.info('没有检测到需要设置的选项筛选字段')
    return
  }

  const nextConfigs = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
  indexes.forEach((index) => {
    const header = columnHeaders.value[index]
    if (!header) {
      return
    }
    nextConfigs[header] = {
      ...(nextConfigs[header] ?? {}),
      value_mode: 'fixed_options',
      filter_enabled: true,
    }
  })

  const undoEntry = createLocalUndoEntry()
  closeColumnFilterPopover()
  closeColumnNotePopover()
  suppressNextRemoteSaveWatcher = true
  columnConfigs.value = nextConfigs
  refreshGridStructure()
  void refreshComputedRowHeights()
  pushLocalUndoEntry(undoEntry)
  queueImmediateColumnConfigPatchSave(indexes.map((index): NoteSheetPatchOperation => ({
    op: 'set-column-config',
    column_index: index,
    config: nextConfigs[columnHeaders.value[index]] ?? {},
  })))
  ElMessage.success(`已设置 ${indexes.length} 个选项筛选字段`)
}

function hideEmptyColumns() {
  if (!ensureCanEditConfig()) {
    return
  }

  const indexes = getEmptyVisibleColumnIndexes()
  if (!indexes.length) {
    ElMessage.info('没有可隐藏的空列')
    return
  }

  const nextConfigs = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
  indexes.forEach((index) => {
    const header = columnHeaders.value[index]
    if (!header) {
      return
    }
    nextConfigs[header] = {
      ...(nextConfigs[header] ?? {}),
      hidden: true,
    }
    delete nextConfigs[header].restore_index
  })

  const undoEntry = createLocalUndoEntry()
  clearEditingColumnState()
  closeColumnNotePopover()
  suppressNextRemoteSaveWatcher = true
  columnConfigs.value = nextConfigs
  refreshGridStructure()
  void refreshComputedRowHeights()
  pushLocalUndoEntry(undoEntry)
  queueImmediateColumnConfigPatchSave(indexes.map((index): NoteSheetPatchOperation => ({
    op: 'set-column-hidden',
    column_index: index,
    hidden: true,
  })))
  ElMessage.success(`已隐藏 ${indexes.length} 个空列`)
}

function showHiddenColumnsFromSelection() {
  if (!ensureCanEditConfig()) {
    return
  }

  const indexes = getHiddenColumnIndexesToShowFromSelection()
  if (!indexes.length) {
    return
  }

  const nextConfigs = normalizeColumnConfigs(columnConfigs.value, columnHeaders.value)
  indexes.forEach((index) => {
    const header = columnHeaders.value[index]
    if (!header || nextConfigs[header]?.hidden !== true) {
      return
    }
    delete nextConfigs[header].hidden
    delete nextConfigs[header].restore_index
    if (Object.keys(nextConfigs[header]).length === 0) {
      delete nextConfigs[header]
    }
  })

  const undoEntry = createLocalUndoEntry()
  clearEditingColumnState()
  closeColumnNotePopover()
  suppressNextRemoteSaveWatcher = true
  columnConfigs.value = nextConfigs
  refreshGridStructure()
  void refreshComputedRowHeights()
  pushLocalUndoEntry(undoEntry)
  queueImmediateColumnConfigPatchSave(indexes.map((index): NoteSheetPatchOperation => ({
    op: 'set-column-hidden',
    column_index: index,
    hidden: false,
  })))
}

function restoreHiddenColumn(header: string) {
  if (!ensureCanEditConfig() || !header || columnConfigs.value[header]?.hidden !== true) {
    return
  }

  const currentIndex = columnHeaders.value.indexOf(header)
  if (currentIndex < 0) {
    return
  }

  const restoreIndex = normalizeNonNegativeInt(columnConfigs.value[header]?.restore_index, -1)
  let nextHeaders = [...columnHeaders.value]
  let nextWidths = [...columnWidths.value]
  let nextColumnEntityIds = [...columnEntityIds.value]
  let nextRows = rows.value.map((row) => normalizeRow(row, columnHeaders.value))

  if (restoreIndex >= 0 && currentIndex !== restoreIndex) {
    const visibleCount = getVisibleColumnCount()
    const targetIndex = Math.min(Math.max(restoreIndex, 0), visibleCount)
    const columnIndexMap = buildMoveIndexMap(columnHeaders.value.length, [currentIndex], targetIndex)
    nextHeaders = reorderItemsByMove(columnHeaders.value, [currentIndex], targetIndex)
    nextWidths = reorderItemsByMove(columnWidths.value, [currentIndex], targetIndex)
    nextColumnEntityIds = reorderItemsByMove(columnEntityIds.value, [currentIndex], targetIndex)
    nextRows = remapRowsWithFormulaReferenceMaps(rows.value, undefined, columnIndexMap)
  }

  const nextConfigs = normalizeColumnConfigs(columnConfigs.value, nextHeaders)
  if (nextConfigs[header]) {
    delete nextConfigs[header].hidden
    delete nextConfigs[header].restore_index
    if (Object.keys(nextConfigs[header]).length === 0) {
      delete nextConfigs[header]
    }
  }

  const undoEntry = createLocalUndoEntry()
  clearEditingColumnState()
  closeColumnNotePopover()
  if (restoreIndex >= 0 && currentIndex !== restoreIndex) {
    moveCellMetaColumns([currentIndex], Math.min(Math.max(restoreIndex, 0), getVisibleColumnCount()))
  }
  columnHeaders.value = nextHeaders
  columnWidths.value = nextWidths
  columnEntityIds.value = nextColumnEntityIds
  rows.value = nextRows
  columnConfigs.value = nextConfigs
  refreshGridStructure()
  void refreshComputedRowHeights()
  pushLocalUndoEntry(undoEntry)
  if (restoreIndex >= 0 && currentIndex !== restoreIndex) {
    scheduleRemoteSave(0)
  } else {
    suppressNextRemoteSaveWatcher = true
    queueImmediateColumnConfigPatchSave([{
      op: 'set-column-hidden',
      column_index: currentIndex,
      hidden: false,
    }])
  }
}

function removeSelectedRows() {
  if (!ensureCanEditData()) {
    return
  }

  const hot = getHotInstance()
  const bounds = getSelectionRowBounds()
  if (!hot || !bounds) {
    return
  }

  pushLocalUndoSnapshot()
  hot.alter('remove_row', getGridRowIndex(bounds.start), bounds.end - bounds.start + 1)
}

function resolveCellMeta(row: number, col: number) {
  const perfStart = getSheetPerfRenderCallbackStart()
  try {
    if (isRowMarkerHotColumn(col)) {
      return {
        wordWrap: false,
        textEllipsis: false,
        readOnly: true,
        className: joinSheetCellClassNames('sheet-row-marker-cell', getCutRowClassName(row)),
      }
    }

    const column = toSheetColumnIndex(col)
    if (column < 0) {
      return {
        wordWrap: true,
        textEllipsis: false,
        readOnly: true,
      }
    }

    const action = row >= 0
      ? getCellActionAt(getDocumentGridRowIndex(row), column)
      : null
    if (isSheetHeaderGridRow(row)) {
      return {
        wordWrap: true,
        textEllipsis: false,
        readOnly: !!action || !canEditConfig.value,
        className: row === columnNoteHeaderLevel.value ? 'sheet-grid-note-header-cell' : 'sheet-grid-header-cell',
      }
    }

    if (getColumnDisplayMode(column) === 'single_line') {
      return {
        wordWrap: false,
        textEllipsis: true,
        readOnly: !!action || !canEditDataColumn(column),
        className: getCutRowClassName(row),
      }
    }

    return {
      wordWrap: true,
      textEllipsis: false,
      readOnly: !!action || !canEditDataColumn(column),
      className: getCutRowClassName(row),
    }
  } finally {
    recordSheetPerfRenderCallback('cellMeta', perfStart)
  }
}

function resolveCoreCellMeta(row: number, col: number) {
  const perfStart = getSheetPerfRenderCallbackStart()
  try {
    if (isRowMarkerHotColumn(col)) {
      return {
        wordWrap: false,
        textEllipsis: false,
        readOnly: true,
        className: joinSheetCellClassNames('sheet-row-marker-cell', getCutRowClassName(row)),
      }
    }

    const column = toSheetColumnIndex(col)
    if (column < 0) {
      return {
        wordWrap: false,
        textEllipsis: true,
        readOnly: true,
      }
    }

    if (isSheetHeaderGridRow(row)) {
      return {
        wordWrap: false,
        textEllipsis: true,
        readOnly: true,
        className: row === columnNoteHeaderLevel.value ? 'sheet-grid-note-header-cell' : 'sheet-grid-header-cell',
      }
    }

    return {
      wordWrap: false,
      textEllipsis: true,
      readOnly: true,
      className: getCutRowClassName(row),
    }
  } finally {
    recordSheetPerfRenderCallback('cellMeta', perfStart)
  }
}

function getCellAccentStyle(rowIndex: number, columnIndex: number) {
  if (isSyntheticEmptyDisplayRow(rowIndex)) {
    return null
  }
  return cellAccentStyleMap.value.get(`${rowIndex}:${columnIndex}`) ?? null
}

function getConditionalCellBackgroundColor(columnIndex: number, renderedText: string) {
  const header = normalizeCellValue(columnHeaders.value[columnIndex] ?? '').trim()
  if (header === '考试资格' && renderedText.trim() === '是') {
    return ATTENDANCE_QUALIFIED_BACKGROUND
  }
  return ''
}

function isAttendanceSummarySheetPluginEnabled() {
  return props.sheetId === ATTENDANCE_SUMMARY_SHEET_ID
    && (props.workbookId == null || props.workbookId === ATTENDANCE_SUMMARY_WORKBOOK_ID)
}

function isAttendanceCompletedRow(rowIndex: number) {
  if (!isAttendanceSummarySheetPluginEnabled() || rowIndex < 0) {
    return false
  }
  const completedColumnIndex = attendanceCompletedColumnIndex.value
  if (completedColumnIndex < 0) {
    return false
  }
  return normalizeCellValue(rows.value[rowIndex]?.[completedColumnIndex] ?? '').trim() !== ''
}

function getPluginRowBackgroundColor(rowIndex: number) {
  if (isSyntheticEmptyDisplayRow(rowIndex)) {
    return ''
  }
  if (isAttendanceCompletedRow(rowIndex)) {
    return ATTENDANCE_COMPLETED_ROW_BACKGROUND
  }
  return ''
}

function getHashColorTokenOptions(
  mode: ColumnHashColorMode,
  tone: ColumnHashColorTone,
): StableVisualColorOptions {
  if (mode === 'background') {
    return {
      colorSpace: tone === 'dark' ? 'solid' : 'soft',
    }
  }
  return {}
}

function createHashColorStyleFromToken(
  mode: ColumnHashColorMode,
  toneName: ColumnHashColorTone,
  token: StableVisualToken,
): HashColorStyle | null {
  const { hue, tone } = token
  if (mode === 'background') {
    const textSaturation = Math.max(42, tone.saturation - 18)
    return {
      backgroundColor: `hsl(${hue} ${tone.saturation}% ${tone.backgroundLightness}%)`,
      color: `hsl(${hue} ${textSaturation}% ${tone.textLightness}%)`,
    }
  }

  if (mode === 'text') {
    const textLightness = toneName === 'dark' ? 26 : 44
    const textSaturation = Math.max(54, tone.saturation - 4)
    return {
      color: `hsl(${hue} ${textSaturation}% ${textLightness}%)`,
    }
  }

  return null
}

function createColumnHashColorStyleKey(
  columnIndex: number,
  mode: ColumnHashColorMode,
  tone: ColumnHashColorTone,
  seed: string,
) {
  return `${columnIndex}:${mode}:${tone}:${seed}`
}

function compareHashColorSeeds(a: string, b: string) {
  const naturalOrder = HASH_COLOR_SEED_COLLATOR.compare(a, b)
  if (naturalOrder !== 0) {
    return naturalOrder
  }
  return stableHash32(a) - stableHash32(b)
}

function getCellHashColorStyle(columnIndex: number, config: SheetColumnConfig | undefined, value: string) {
  const mode = normalizeColumnHashColorMode(config?.hash_color_mode)
  if (mode === 'none') {
    return null
  }

  const seed = normalizeCellValue(value).trim()
  if (!seed) {
    return null
  }

  const tone = normalizeColumnHashColorTone(config?.hash_color_tone)
  const columnCacheKey = createColumnHashColorStyleKey(columnIndex, mode, tone, seed)
  const columnStyle = columnHashColorStyleMap.value.get(columnCacheKey)
  if (columnStyle) {
    return columnStyle
  }

  const cacheKey = `${mode}:${tone}:${seed}`
  if (cellHashColorStyleCache.has(cacheKey)) {
    return cellHashColorStyleCache.get(cacheKey) ?? null
  }

  const token = getStableVisualToken(seed, getHashColorTokenOptions(mode, tone))
  if (!token) {
    cellHashColorStyleCache.set(cacheKey, null)
    return null
  }

  const style = createHashColorStyleFromToken(mode, tone, token)
  cellHashColorStyleCache.set(cacheKey, style)
  return style
}

function handleBeforeRender(isForced: boolean) {
  if (!sheetPerfLoggingEnabled.value) {
    return
  }
  patchSheetPerfHotInstance()
  const selection = sheetPerfLastSelectionEntry
  sheetPerfCurrentRender = {
    id: ++sheetPerfRenderSeq,
    start: getSheetPerfNow(),
    isForced,
    cellCount: 0,
    cellMetaCount: 0,
    cellMetaMs: 0,
    rowHeightCount: 0,
    rowHeightMs: 0,
    rendererCount: 0,
    rendererMs: 0,
    selectionId: selection?.id,
    selectionAddress: selection?.address,
    selectionRow: selection?.row,
    selectionHotColumn: selection?.hotColumn,
  }
}

function handleAfterRender(isForced: boolean) {
  scheduleSheetFreezeMeasurement()
  scheduleInlineEditorCellStyleSync()
  updateRichTextContentEditorPosition()
  if (!sheetPerfLoggingEnabled.value) {
    return
  }
  const end = getSheetPerfNow()
  const renderState = sheetPerfCurrentRender
  sheetPerfCurrentRender = null
  if (!renderState) {
    recordSheetPerfEvent('handsontable.render', {
      isForced,
      duration: 0,
      detail: {
        missingBeforeRender: true,
        ...getSheetPerfSelectedCellContext(),
        viewport: getSheetPerfHotViewport(),
      },
    })
    return
  }

  const duration = Math.max(0, end - renderState.start)
  recordSheetPerfEvent('handsontable.render', {
    renderId: renderState.id,
    isForced,
    duration: roundSheetPerfMs(duration),
    perfStart: roundSheetPerfMs(renderState.start),
    perfEnd: roundSheetPerfMs(end),
    detail: {
      beforeRenderIsForced: renderState.isForced,
      cellCount: renderState.cellCount,
      cellMetaCount: renderState.cellMetaCount,
      cellMetaMs: roundSheetPerfMs(renderState.cellMetaMs),
      rowHeightCount: renderState.rowHeightCount,
      rowHeightMs: roundSheetPerfMs(renderState.rowHeightMs),
      rendererCount: renderState.rendererCount,
      rendererMs: roundSheetPerfMs(renderState.rendererMs),
      callbackMs: roundSheetPerfMs(renderState.cellMetaMs + renderState.rowHeightMs + renderState.rendererMs),
      callbackShare: duration > 0
        ? roundSheetPerfMs((renderState.cellMetaMs + renderState.rowHeightMs + renderState.rendererMs) / duration)
        : 0,
      selectionId: renderState.selectionId,
      selectionAddress: renderState.selectionAddress,
      selectionRow: renderState.selectionRow,
      selectionHotColumn: renderState.selectionHotColumn,
      ...getSheetPerfSelectedCellContext(),
      viewport: getSheetPerfHotViewport(),
    },
  })
}

function handleAfterScrollHorizontally() {
  recordSheetPerfEvent('handsontable.scrollHorizontal', {
    detail: {
      ...getSheetPerfSelectedCellContext(),
      viewport: getSheetPerfHotViewport(),
    },
  })
  scheduleRichTextInlineToolbarSync()
  scheduleInlineEditorCellStyleSync()
  scheduleSheetOverlayAlignment()
  updateRichTextContentEditorPosition()
}

function handleAfterScrollVertically() {
  recordSheetPerfEvent('handsontable.scrollVertical', {
    detail: {
      ...getSheetPerfSelectedCellContext(),
      viewport: getSheetPerfHotViewport(),
    },
  })
  scheduleRichTextInlineToolbarSync()
  scheduleInlineEditorCellStyleSync()
  scheduleSheetOverlayAlignment()
  updateRichTextContentEditorPosition()
}

function handleCoreAfterRenderer(
  TD: HTMLTableCellElement,
  row: number,
  hotColumn: number,
  _prop: string | number,
  value: string,
) {
  const perfStart = getSheetPerfRenderCallbackStart()
  try {
    if (row >= 0 && isRowMarkerHotColumn(hotColumn)) {
      renderRowMarkerCell(TD, row)
      return
    }

    const column = toSheetColumnIndex(hotColumn)
    if (column < 0) {
      resetRenderedCellState(TD)
      return
    }
    if (hiddenColumnIndexSet.value.has(column)) {
      resetRenderedCellState(TD)
      TD.classList.add('sheet-hidden-column-cell')
      setRenderedCellText(TD, '')
      return
    }

    if (row >= 0 && isSheetHeaderGridRow(row)) {
      renderCoreSheetHeaderGridCell(TD, row, column, value)
      return
    }

    resetRenderedCellState(TD)
    applyFreezePaneBoundaryClasses(TD, row, column)
  } finally {
    recordSheetPerfRenderCallback('renderer', perfStart)
  }
}

function handleAfterRenderer(
  TD: HTMLTableCellElement,
  row: number,
  hotColumn: number,
  _prop: string | number,
  value: string,
) {
  const perfStart = getSheetPerfRenderCallbackStart()
  try {
    if (row >= 0 && isRowMarkerHotColumn(hotColumn)) {
      renderRowMarkerCell(TD, row)
      return
    }

    const column = toSheetColumnIndex(hotColumn)
    if (column < 0) {
      resetRenderedCellState(TD)
      return
    }
    if (hiddenColumnIndexSet.value.has(column)) {
      resetRenderedCellState(TD)
      TD.classList.add('sheet-hidden-column-cell')
      setRenderedCellText(TD, '')
      return
    }

    if (row >= 0 && column >= 0 && isSheetHeaderGridRow(row)) {
      const anchor = getMergeAnchorForGridCell(row, column)
      renderSheetHeaderGridCell(TD, anchor.row, anchor.column, getGridCellRenderSourceValue(anchor.row, anchor.column))
      return
    }

  const anchor = row >= 0 && column >= 0
    ? getMergeAnchorForGridCell(row, column)
    : { row, column, documentRow: -1 }
  const renderColumn = anchor.column
  const dataRow = anchor.row >= 0 ? getDataRowIndex(anchor.row) : -1
  resetRenderedCellState(TD)
  applyFreezePaneBoundaryClasses(TD, anchor.row, renderColumn)
  const documentRow = dataRow >= 0 ? anchor.documentRow : -1
  const rawText = dataRow >= 0 && renderColumn >= 0
    ? getGridCellRawValue(anchor.row, renderColumn)
    : normalizeCellValue(value)
  const header = renderColumn >= 0 ? columnHeaders.value[renderColumn] ?? '' : ''
  const columnConfig = header ? columnConfigs.value[header] : undefined
  const cellMetaEntry = documentRow >= 0 && renderColumn >= 0
    ? getCellMetaAt(documentRow, renderColumn)
    : null
  const link = cellMetaEntry?.link ?? null
  const sourceAction = cellMetaEntry?.action ?? null
  const action = sourceAction
    && sourceAction.type !== SHEET_CELL_ACTION_ATTENDANCE_COURSE_UPDATE_DATA
    && isSheetCellActionAllowedAt(sourceAction, documentRow, renderColumn)
    ? sourceAction
    : null
  const linkDisplayText = rawText.trim() ? '' : (link?.title || link?.url || '')
  const formulaCell = dataRow >= 0 && renderColumn >= 0 && isFormulaExpression(rawText)
    ? getFormulaCellModel(dataRow, renderColumn)
    : null
  const formulaText = formulaCell?.text ?? null
  let renderedText = rawText
  if (action) {
    renderedText = getCellActionDisplayLabel(action, rawText)
  } else if (formulaCell) {
    renderedText = formulaCell.text
  } else if (linkDisplayText) {
    renderedText = linkDisplayText
  } else if (dataRow >= 0 && renderColumn >= 0) {
    renderedText = formatCellDisplayValueCached(rawText, columnConfig)
  }

  const richText = (
    !action
    && formulaText == null
    && renderedText === rawText
    && documentRow >= 0
    && renderColumn >= 0
  )
    ? normalizeRichTextForText(cellMetaEntry?.rich_text, rawText)
    : null

  if (action) {
    renderCellActionButton(TD, renderedText, action, {
      documentRow,
      column: renderColumn,
    }, rawText)
  } else if (richText) {
    renderRichTextCell(TD, renderedText, richText)
  } else if (formulaText != null || renderedText !== rawText) {
    setRenderedCellText(TD, renderedText)
  }

  const hasFormula = formulaText != null
  const hasFormulaError = hasFormula && (isFormulaErrorValue(formulaCell?.value) || formulaCell.text.startsWith('#'))
  const isFormulaReferencePreview = dataRow >= 0 && renderColumn >= 0 && isCellInFormulaReferencePreview(dataRow, renderColumn)
  const displayMode = normalizeColumnDisplayMode(columnConfig?.display_mode)

  const cellStyle = cellMetaEntry?.style ?? null
  let backgroundColor = ''
  let textColor = ''
  let fontFamilyStyle = ''
  let fontSizeStyle = ''
  let lineHeightStyle = ''
  let textAlignStyle = ''
  let verticalAlignStyle = ''

  if (renderColumn >= 0) {
    backgroundColor = getPluginRowBackgroundColor(dataRow)
    fontFamilyStyle = getColumnFontFamilyStyle(columnConfig)
    textAlignStyle = resolveColumnTextAlign(columnConfig)
    const fontSize = getColumnFontSizeFromConfig(columnConfig)
    if (fontSize !== DEFAULT_COLUMN_FONT_SIZE) {
      fontSizeStyle = `${fontSize}px`
      lineHeightStyle = `${getColumnLineHeightFromFontSize(fontSize)}px`
    }

    const hashColorStyle = getCellHashColorStyle(renderColumn, columnConfig, renderedText)
    if (hashColorStyle?.backgroundColor) {
      backgroundColor = hashColorStyle.backgroundColor
    }
    if (hashColorStyle?.color) {
      textColor = hashColorStyle.color
    }

    const accentStyle = getCellAccentStyle(dataRow, renderColumn)
    if (accentStyle) {
      backgroundColor = accentStyle.backgroundColor
    }

    const conditionalBackgroundColor = getConditionalCellBackgroundColor(renderColumn, renderedText)
    if (conditionalBackgroundColor) {
      backgroundColor = conditionalBackgroundColor
    }

    if (cellStyle?.background_color) {
      backgroundColor = cellStyle.background_color
    }
    if (cellStyle?.text_color) {
      textColor = cellStyle.text_color
    }
    if (cellStyle?.font_family) {
      fontFamilyStyle = getCellFontFamilyStyle(cellStyle.font_family)
    }
    if (cellStyle?.font_size) {
      fontSizeStyle = `${cellStyle.font_size}px`
      lineHeightStyle = `${getColumnLineHeightFromFontSize(cellStyle.font_size)}px`
    }
    if (cellStyle?.text_align) {
      textAlignStyle = cellStyle.text_align
    }
    if (cellStyle?.vertical_align) {
      verticalAlignStyle = cellStyle.vertical_align
    }

    if (isSyntheticEmptyDisplayRow(dataRow)) {
      backgroundColor = ''
    }
  }

  let title = ''

  const hasLink = !!link
  TD.classList.toggle('sheet-cell-has-link', hasLink)
  TD.classList.toggle('sheet-cell-has-action', !!action)
  TD.classList.toggle('sheet-cell-formula', hasFormula)
  TD.classList.toggle('sheet-cell-formula-error', hasFormulaError)
  TD.classList.toggle('sheet-cell-formula-reference-preview', isFormulaReferencePreview)
  TD.classList.toggle('sheet-cell-single-line', displayMode === 'single_line')
  TD.classList.toggle('sheet-cell-wrap', displayMode === 'wrap')
  TD.style.backgroundColor = backgroundColor
  TD.style.color = textColor
  TD.style.fontFamily = fontFamilyStyle
  TD.style.fontSize = fontSizeStyle
  TD.style.lineHeight = lineHeightStyle
  TD.style.textAlign = textAlignStyle
  TD.style.verticalAlign = verticalAlignStyle

  if (link) {
    TD.dataset.hyperlinkUrl = link.url
  } else if (TD.dataset.hyperlinkUrl) {
    delete TD.dataset.hyperlinkUrl
  }

  if (formulaText == null && renderedText !== rawText && rawText) {
    title = `${rawText}\n= ${renderedText}`
  }

  if (link) {
    title = title ? `${title}\n${link.url}` : link.url
  }
  if (action) {
    const actionTitle = getCellActionTitle(action)
    if (actionTitle) {
      title = title ? `${title}\n${actionTitle}` : actionTitle
    }
  }
  if (title) {
    if (TD.title !== title) {
      TD.title = title
    }
  } else if (TD.title) {
    TD.removeAttribute('title')
  }
  } finally {
    recordSheetPerfRenderCallback('renderer', perfStart)
  }
}

function getExcelColumnLabel(index: number) {
  let current = index
  let label = ''

  do {
    label = String.fromCharCode(65 + (current % 26)) + label
    current = Math.floor(current / 26) - 1
  } while (current >= 0)

  return label
}

function handleAfterColumnResize(newSize: number, hotColumn: number, isDoubleClick = false) {
  if (!canEditConfig.value) {
    return
  }
  const column = toSheetColumnIndex(hotColumn)
  if (column < 0 || column >= columnHeaders.value.length || !Number.isFinite(newSize) || newSize <= 0) {
    return
  }

  setColumnWidth(column, newSize, {
    commitAdaptiveWidth: isDoubleClick,
    commitFixedWidth: !isDoubleClick,
    refreshRowHeights: true,
    save: true,
  })
  scheduleInlineEditorCellStyleSync()
  updateRichTextContentEditorPosition()
}

function handleAfterRowResize() {
  void updateSheetViewportHeight()
  scheduleInlineEditorCellStyleSync()
  updateRichTextContentEditorPosition()
}

watch(
  hasFormulaExpressions,
  (hasFormula) => {
    if (hasFormula) {
      void ensureFormulaEngineLoaded()
    }
  },
  { immediate: true },
)

watch(
  [rows, columnHeaders, headerGroups, columnConfigs, sheetViewSettings],
  () => {
    const columnNotesRestored = syncColumnNotesFromHeaderPrefixRows()
    if (suppressNextFormulaDisplayStructureWatcher) {
      suppressNextFormulaDisplayStructureWatcher = false
    } else {
      refreshFormulaDisplayState()
    }
    if (columnNotesRestored) {
      refreshGridStructure()
    }
  },
  { deep: true, flush: 'post' },
)

watch(
  () => {
    const cell = formulaBarCell.value
    return cell ? getFormulaBarCellRawValue(cell) : ''
  },
  () => {
    syncFormulaBarDraftFromSelectedCell()
  },
)

watch(
  [rows, columnHeaders, headerGroups, cellMeta, columnConfigs, columnWidths],
  () => {
    if (suppressNextRemoteSaveWatcher) {
      suppressNextRemoteSaveWatcher = false
      return
    }
    scheduleRemoteSave()
  },
  { deep: true },
)

watch(
  () => sheetTitle.value,
  () => {
    scheduleRemoteSave()
  },
)

watch(
  effectiveAccessCapabilities,
  () => {
    if (!canPersistSheet.value) {
      clearSaveTimer()
      clearDraftStorage()
      resetLocalUndoHistory()
    }
    const hot = getHotInstance()
    if (hot) {
      if (!hasLoadedCurrentHotInitialGridRows(hot)) {
        return
      }
      hot.updateSettings({
        cells: sheetHotRenderCellMetaResolver.value,
        readOnly: sheetHotRenderReadOnly.value,
      })
      renderHotWithReason(hot, 'access-capabilities')
    }
  },
  { deep: true },
)

watch(
  () => props.accessCapabilities,
  () => {
    invalidateSheetDocumentCache(props.sheetId, props.workbookId ?? null)
  },
  { deep: true },
)

watch(
  () => props.sheetId,
  (nextSheetId, previousSheetId) => {
    sheetWorkspaceView.value = getDefaultSheetWorkspaceView()
    clearUserMatchRunPollTimer()
    clearClockinLinkDetectionRunPollTimer()
    userMatchRunStatus.value = null
    clockinLinkDetectionRunStatus.value = null
    userMatchStartPending.value = false
    clearSaveTimer()
    resetSheetFilterReloadState()
    closeSheetResourceSocket()
    if (!nextSheetId) {
      restoreInitialDocumentSeq += 1
      sheetLoadSettled.value = true
      if (hasInlineDocument.value) {
        applyInlineSheetDocument()
      } else {
        suppressPersistence = true
        resetWorkspaceState()
        currentPage.value = 1
        pageCount.value = 1
        totalRowCount.value = 0
        unfilteredTotalRowCount.value = 0
        pageRowOffset.value = 0
        pageLoadedRowCount.value = 0
        pageRowIndexes.value = null
        pendingDeletedPageRowIndexes.value = []
        suppressPersistence = false
      }
      void updateSheetViewportHeight()
      return
    }
    if (nextSheetId === previousSheetId) {
      return
    }
    columnFilters.value = {}
    closeColumnFilterPopover()
    sheetLoadSettled.value = false
    currentPage.value = 1
    pageCount.value = 1
    totalRowCount.value = 0
    unfilteredTotalRowCount.value = 0
    sheetVersion.value = 0
    markSheetContentNotReady()
    loadedSheetContentIdentity = ''
    resetHotInitialGridRowsLoaded()
    clearHotMergeCellsPlugin(getHotInstance())
    pageRowOffset.value = 0
    pageLoadedRowCount.value = 0
    pageRowIndexes.value = null
    pendingDeletedPageRowIndexes.value = []
    void restoreInitialDocument({
        preserveContent: false,
        reason: 'sheet-id-change',
      clearOnError: true,
      initialDetail: getUsableInitialSheetDetail(props.initialDetail),
      applyInitialWorkspaceView: true,
    }).finally(() => {
      connectSheetResourceSocket()
      void updateSheetViewportHeight()
    })
  },
)

watch(
  [() => props.inlineDocument, () => props.inlineTitle],
  () => {
    if (props.sheetId != null) {
      return
    }
    applyInlineSheetDocument()
    void updateSheetViewportHeight()
  },
  { deep: true },
)

watch(
  () => props.workbookId,
  (nextWorkbookId, previousWorkbookId) => {
    if (nextWorkbookId === previousWorkbookId || props.sheetId == null) {
      return
    }
    sheetWorkspaceView.value = getDefaultSheetWorkspaceView()
    clearUserMatchRunPollTimer()
    clearClockinLinkDetectionRunPollTimer()
    userMatchRunStatus.value = null
    clockinLinkDetectionRunStatus.value = null
    userMatchStartPending.value = false
    clearSaveTimer()
    resetSheetFilterReloadState()
    sheetLoadSettled.value = false
    void restoreInitialDocument({
      preserveContent: sheetContentReady.value,
      reason: 'workbook-id-change',
      clearOnError: true,
      initialDetail: getUsableInitialSheetDetail(props.initialDetail),
      applyInitialWorkspaceView: true,
    }).finally(() => {
      void updateSheetViewportHeight()
    })
  },
)

watch(
  () => props.initialWorkspaceView,
  (nextView, previousView) => {
    if (nextView === previousView || !sheetContentReady.value) {
      return
    }
    restoreSheetWorkspaceViewFromLocalStorage({
      applyInitialWorkspaceView: true,
    })
  },
)

watch(
  [() => rows.value.length, () => columnHeaders.value.length, () => props.sheetId],
  () => {
    void updateSheetViewportHeight()
  },
)

watch(
  [studentLookupGroup, filteredStudentLookupOptions],
  () => {
    if (
      studentLookupGroup.value
      && !studentLookupGroupOptions.value.includes(studentLookupGroup.value)
    ) {
      studentLookupGroup.value = ''
      return
    }

    if (
      studentLookupStudentKey.value
      && !filteredStudentLookupOptions.value.some((option) => option.key === studentLookupStudentKey.value)
    ) {
      if (isStudentLookupQuestionnaireMode.value) {
        const matchedSequenceOption = filteredStudentLookupOptions.value.find(
          (option) => option.sequence === studentLookupStudentKey.value.trim(),
        )
        if (matchedSequenceOption) {
          studentLookupStudentKey.value = matchedSequenceOption.key
        }
        return
      }

      const persistedOption = findStudentLookupOptionFromPersistedSelection(
        readStudentLookupPersistedSelection(),
        filteredStudentLookupOptions.value,
      )
      if (persistedOption) {
        studentLookupStudentKey.value = persistedOption.key
        return
      }
      studentLookupStudentKey.value = ''
    }
  },
)

watch(
  [studentLookupGroup, studentLookupStudentKey],
  () => {
    persistStudentLookupSelectionToLocalStorage()
  },
)

watch(
  [studentLookupStudentKey, shouldShowStudentLookup],
  () => {
    void updateSheetViewportHeight()
  },
)

watch(
  [
    studentLookupFeedbackDialogVisible,
    isStudentLookupViewActive,
    studentLookupFeedbackCourseName,
    studentLookupFeedbackStudentId,
    studentLookupFeedbackStudentName,
  ],
  () => {
    if (!studentLookupFeedbackDialogVisible.value && !isStudentLookupViewActive.value) {
      resetStudentLookupFeedbackHistory()
      return
    }
    void loadStudentLookupFeedbackHistory()
  },
)

watch(
  isOriginalSheetViewActive,
  (active) => {
    if (active) {
      void updateSheetViewportHeight()
    }
  },
)

const hotTableOptions = computed(() => ({
  colHeaders: sheetColumnHeaders.value,
  colWidths: sheetHotColumnWidths.value,
  fixedRowsTop: fixedRowsTop.value,
  fixedColumnsStart: fixedHotColumnsStart.value,
  hiddenColumns: sheetHotHiddenColumnsSettings.value,
  hiddenRows: sheetHotHiddenRowsSettings.value,
  viewportColumnRenderingOffset: sheetHotViewportColumnRenderingOffset.value,
  height: sheetGridHeight.value,
  ...getCurrentSheetHotRenderSettings(),
}))

const stopHotTableMount = watch(hotTableHost, async (host, _, onCleanup) => {
  if (!host) return
  let disposed = false
  let table: Handsontable | undefined
  onCleanup(() => {
    disposed = true
    if (hotTableRef.value === table) hotTableRef.value = null
    table?.destroy()
  })
  hotTableFailure.value = false
  try {
    const { mountHandsontable } = await markBootPerfAsync('note-sheet-workspace.HotTable.import', () => (
      import('@/components/data-grid/mountHandsontable')
    ))
    if (disposed) return
    table = mountHandsontable(host, {
      ...hotTableOptions.value,
      data: sheetHotGridRows.value,
      language: 'zh-CN',
      rowHeaders: false,
      copyPaste: true,
      undo: true,
      autoColumnSize: false,
      autoRowSize: false,
      autoWrapRow: false,
      autoWrapCol: false,
      renderAllColumns: false,
      minSpareRows: 0,
      renderAllRows: false,
      viewportRowRenderingOffset: SHEET_HOT_ROW_RENDERING_OFFSET,
      stretchH: 'none',
      selectionMode: 'range',
      outsideClickDeselects: false,
      licenseKey: 'non-commercial-and-evaluation',
      beforeChange: handleBeforeChange,
      beforeAutofill: handleBeforeAutofill,
      beforeCopy: (data, coords) => prepareSheetClipboard(data, coords, 'copy'),
      beforeCut: handleBeforeCut,
      beforePaste: handleBeforePaste,
      afterChange: handleAfterChange,
      beforeCreateRow: handleBeforeCreateRow,
      afterCreateRow: handleAfterCreateRow,
      afterRemoveRow: handleAfterRemoveRow,
      afterCreateCol: handleAfterCreateCol,
      beforeRemoveCol: handleBeforeRemoveCol,
      afterRemoveCol: handleAfterRemoveCol,
      afterColumnResize: handleAfterColumnResize,
      afterRowResize: handleAfterRowResize,
      beforeColumnMove: handleBeforeColumnMove,
      beforeRowMove: handleBeforeRowMove,
      beforeOnCellMouseDown: handleBeforeCellMouseDown,
      beforeOnCellMouseOver: handleBeforeCellMouseOver,
      beforeOnCellMouseUp: handleBeforeCellMouseUp,
      afterContextMenuShow: handleAfterContextMenuShow,
      afterOnCellMouseDown: handleHeaderMouseDown,
      afterBeginEditing: handleAfterBeginEditing,
      beforeKeyDown: handleBeforeKeyDown,
      afterDocumentKeyDown: handleAfterDocumentKeyDown,
      afterSelection: handleAfterSelection,
      afterDeselect: handleAfterDeselect,
      afterInit: handleAfterHotInit,
      afterGetColHeader: handleAfterGetColHeader,
      afterGetRowHeader: handleAfterGetRowHeader,
      beforeRender: handleBeforeRender,
      afterRender: handleAfterRender,
      afterScrollHorizontally: handleAfterScrollHorizontally,
      afterScrollVertically: handleAfterScrollVertically,
    })
    hotTableRef.value = table
  } catch (error) {
    if (!disposed) {
      hotTableFailure.value = true
      console.warn('Failed to mount the worksheet grid:', error)
    }
  }
}, { flush: 'post' })

watch(
  [hotTableOptions, sheetHotGridRows],
  ([options], [previousOptions]) => {
    const table = getHotInstance()
    if (!table) return
    // Data replacement belongs to the worksheet controller. Reapplying data here
    // could interrupt an edit or reset the active row and column mappings.
    const current = table.getSettings()
    const changes = Object.fromEntries(Object.entries(options).filter(([key, value]) => {
      const option = key as keyof typeof options
      return !Object.is(previousOptions[option], value) && !Object.is(current[option], value)
    }))
    if (Object.keys(changes).length) updateHotSettingsWithMergeReset(table, changes)
    else renderHotWithReason(table, 'grid-options-unchanged')
  },
  { flush: 'post' },
)

watch(
  [hotTableRef, sheetContentReady, sheetHotGridRows],
  () => {
    requestHotInitialGridRowsLoaded('hot-instance-ready')
  },
  { flush: 'post' },
)

watch(
  [columnHeaders, columnConfigs],
  () => {
    pruneColumnFilters()
  },
  { deep: true },
)

watch(
  [
    columnFilters,
    () => props.baseRowFilterProgram,
    () => props.baseRowFilterPrograms,
    () => props.rowFilterProgram,
  ],
  () => {
    scheduleFilteredPaginationReload()
  },
  { deep: true },
)

watch(
  [
    () => sheetContentReady.value,
    () => effectivePaginationEnabled.value,
    () => pageRowIndexes.value,
    () => activeColumnFilterEntries.value.length,
    () => externalRowFilterProgramActive.value,
  ],
  () => {
    if (
      sheetContentReady.value
      && effectivePaginationEnabled.value
      && pageRowIndexes.value === null
      && (activeColumnFilterEntries.value.length > 0 || externalRowFilterProgramActive.value)
    ) {
      scheduleFilteredPaginationReload()
    }
  },
)

watch(
  sheetFilterHiddenRows,
  (hiddenRows) => {
    const hot = getHotInstance()
    if (!hot) {
      return
    }
    if (!hasLoadedCurrentHotInitialGridRows(hot)) {
      return
    }
    const hiddenRowsSignature = getHiddenRowsSignature(hiddenRows)
    if (
      hotRuntimeHiddenRowsContentIdentity === loadedSheetContentIdentity
      && hotRuntimeHiddenRowsSignature === hiddenRowsSignature
    ) {
      return
    }
    hot.updateSettings({
      hiddenRows: {
        rows: [...hiddenRows],
        indicators: false,
      },
    })
    markRuntimeHiddenRowsApplied(hiddenRows)
    renderHotWithReason(hot, 'hidden-rows-filter')
    void refreshComputedRowHeights()
    void updateSheetViewportHeight()
  },
  { deep: true },
)

watch([fixedColumnsStart, fixedRowsTop], () => {
  scheduleSheetOverlayAlignment()
}, { flush: 'post' })

watch([
  configuredFrozenColumns,
  configuredFrozenRows,
  sheetHotColumnWidths,
  sheetFilterHiddenRows,
  hotHiddenColumnIndexes,
  rowHeightLayoutState,
], () => {
  scheduleSheetFreezeMeasurement()
}, { flush: 'post' })

watch(sheetFrameRef, () => {
  bindSheetLayoutObserver()
  scheduleSheetFreezeMeasurement()
}, { flush: 'post' })

const setFormulaBarInput = (node: HTMLInputElement | null) => { formulaBarInputRef.value = node }
const setTouchMenuButton = (node: HTMLButtonElement | null) => { contextMenuFallbackButtonRef.value = node }
const formulaBarProps = computed<SheetFormulaBarProps>(() => {
  const menuState = sheetWorkspaceViewLinkMenu.value
  const menuVisible = shouldRenderSheetContent.value && props.showSheetMenu && canReadSheet.value
  return {
    title: menuVisible ? sheetTitle.value : null,
    view: shouldShowSheetWorkspaceViewSelect.value ? {
      value: sheetWorkspaceView.value,
      options: sheetWorkspaceViewOptions.value,
      change: handleSheetWorkspaceViewChange,
    } : null,
    formula: isOriginalSheetViewActive.value ? {
      address: formulaBarAddress.value,
      value: formulaBarDraft.value,
      disabled: !formulaBarCell.value,
      readOnly: !canEditFormulaBarCell() || !shouldUseEnhancedSheetRenderSettings.value,
      inputRef: setFormulaBarInput,
      onChange: updateFormulaBarDraft,
      onFocus: handleFormulaBarFocus,
      onBlur: handleFormulaBarBlur,
      onKeyDown: handleFormulaBarKeyDown,
      onCommit: commitFormulaBarDraftAndExit,
      onReset: resetFormulaBarDraftAndExit,
    } : null,
    touchMenu: showContextMenuFallbackButton.value ? {
      buttonRef: setTouchMenuButton,
      open: openTouchContextMenuFallback,
    } : null,
    menu: menuVisible && menuState.visible ? {
      x: menuState.x,
      y: menuState.y,
      actions: [
        ...(canEditConfig.value ? [{ label: '重命名', run: renameSheetFromWorkspaceViewMenu }] : []),
        { label: '导出.xlsx', run: downloadSheetExportFromWorkspaceViewMenu,
          disabled: sheetCellActionRunning.value === SHEET_CELL_ACTION_SHEET_EXPORT },
        ...(canEditConfig.value ? [{ label: '设置表格', run: openSheetSettingsFromWorkspaceViewMenu }] : []),
        ...(canManageAccess.value ? [{ label: '设置权限', run: openSheetAccessFromWorkspaceViewMenu }] : []),
        { label: `复制${getSheetWorkspaceViewLabel(sheetWorkspaceView.value)}链接`,
          run: () => { void copySheetWorkspaceViewLink(sheetWorkspaceView.value) } },
      ],
    } : null,
    openMenu: openSheetWorkspaceViewLinkMenu,
    closeMenu: closeSheetWorkspaceViewLinkMenu,
  }
})
let formulaBar: ReturnType<typeof mountSheetFormulaBar> | undefined
let mountedFormulaBarHost: HTMLDivElement | null = null
watch([formulaBarHost, formulaBarProps], ([host, nextProps]) => {
  if (host !== mountedFormulaBarHost) {
    formulaBar?.dispose()
    formulaBar = host ? mountSheetFormulaBar(host) : undefined
    mountedFormulaBarHost = host
  }
  formulaBar?.render(nextProps)
}, { flush: 'post' })

let workspaceDialogs: ReturnType<typeof mountSheetWorkspaceDialogs> | undefined
const sheetPaginationHost = shallowRef<HTMLDivElement | null>(null)
const sheetPaginationProps = computed(() => ({
  page: currentPage.value,
  pageSize: pageSize.value,
  pageCount: pageCount.value,
  total: totalRowCount.value,
  disabled: workspaceLoading.value || sheetPageChanging.value || saveInFlight,
  onPageChange: handlePageChange,
}))
let sheetPagination: ReturnType<typeof mountSheetPagination> | undefined
watch(sheetPaginationHost, (host, _, onCleanup) => {
  if (!host) return
  sheetPagination = mountSheetPagination(host)
  sheetPagination.render(sheetPaginationProps.value)
  onCleanup(() => { sheetPagination?.dispose(); sheetPagination = undefined })
}, { flush: 'post' })
watch(sheetPaginationProps, next => sheetPagination?.render(next), { flush: 'post' })

const studentLookupHost = shallowRef<HTMLElement | null>(null)
const studentLookupPanelOptions = computed(() => filteredStudentLookupOptions.value.map(option => ({
  key: option.key, label: option.label, secondaryLabel: option.secondaryLabel,
  archived: isStudentLookupArchivedOption(option),
})))
const studentLookupPanelProps = computed<SheetLookupPanelProps | null>(() => {
  if (!isStudentLookupViewActive.value) return null
  const questionnaire = isStudentLookupQuestionnaireMode.value
  const selected = !!selectedStudentLookupOption.value
  return {
    group: studentLookupGroup.value,
    groups: studentLookupGroupOptions.value,
    changeGroup: group => { studentLookupGroup.value = group },
    selection: studentLookupStudentKey.value,
    options: studentLookupPanelOptions.value,
    changeSelection: selection => { studentLookupStudentKey.value = selection },
    questionnaire,
    placeholder: studentLookupStudentPlaceholder.value,
    records: selectedStudentLookupDetailRecords.value,
    canOpenFeedback: selected,
    openFeedback: openStudentLookupFeedbackDialog,
    history: selected && !questionnaire ? {
      ready: canLoadStudentLookupFeedbackHistory.value,
      loading: studentLookupFeedbackHistoryLoading.value,
      error: studentLookupFeedbackHistoryError.value,
      items: studentLookupFeedbackHistoryItems.value,
      total: studentLookupFeedbackHistoryTotal.value,
    } : null,
    feedback: studentLookupFeedbackDialogVisible.value && selected && !questionnaire ? {
      course: studentLookupFeedbackCourseName.value,
      studentId: studentLookupFeedbackStudentId.value,
      studentName: studentLookupFeedbackStudentName.value,
      nickname: studentLookupFeedbackNickname.value,
      example: studentLookupFeedbackCorrectionExample.value,
      draft: studentLookupFeedbackCorrectionRequest.value,
      submitting: studentLookupFeedbackSubmitting.value,
      submittedDraft: hasSubmittedStudentLookupFeedbackDraft.value,
      submittedAt: studentLookupFeedbackSubmittedAt.value,
      error: studentLookupFeedbackError.value,
      change: draft => {
        studentLookupFeedbackCorrectionRequest.value = draft
        studentLookupFeedbackError.value = ''
      },
      submit: submitStudentLookupFeedback,
      close: () => { studentLookupFeedbackDialogVisible.value = false },
    } : null,
  }
})
let lookupPanel: ReturnType<typeof mountSheetLookupPanel> | undefined
const stopLookupPanelMount = watch(studentLookupHost, async (host, _, onCleanup) => {
  if (!host) {
    studentLookupFeedbackDialogVisible.value = false
    return
  }
  let active = true
  onCleanup(() => {
    active = false
    lookupPanel?.dispose()
    lookupPanel = undefined
  })
  try {
    const { mountSheetLookupPanel } = await import('./SheetLookupPanel')
    if (!active || !studentLookupPanelProps.value) return
    lookupPanel = mountSheetLookupPanel(host)
    lookupPanel.render(studentLookupPanelProps.value)
  } catch (error) {
    if (!active) return
    console.warn('Failed to load the sheet lookup view:', error)
    ElMessage.error('加载速查界面失败，请刷新页面重试')
  }
}, { flush: 'post' })
watch(studentLookupPanelProps, next => { if (next) lookupPanel?.render(next) }, { flush: 'post' })

const richTextToolbarHost = shallowRef<HTMLElement | null>(null)
const richTextToolbarProps = computed<SheetRichTextToolbarProps>(() => ({
  x: richTextInlineToolbar.value.x,
  y: richTextInlineToolbar.value.y,
  colors: richTextInlineToolbarColors.value,
  activeColor: activeRichTextInlineToolbarColorField.value,
  applyFormat: format => applyRichTextInlineToolbarPatch({ [format]: true }),
  applyCurrentColor: applyRichTextInlineToolbarCurrentColor,
  changeColor: setRichTextInlineToolbarColor,
  changeColorPicker: handleRichTextInlineToolbarColorPopoverVisibleChange,
  clear: clearRichTextInlineToolbarSelectionStyle,
}))
let richTextToolbar: ReturnType<typeof mountSheetRichTextToolbar> | undefined
watch(richTextToolbarHost, async (host, _, onCleanup) => {
  if (!host) return
  let active = true
  onCleanup(() => {
    active = false
    richTextToolbar?.dispose()
    richTextToolbar = undefined
  })
  try {
    const { mountSheetRichTextToolbar } = await import('./SheetRichTextToolbar')
    if (!active) return
    richTextToolbar = mountSheetRichTextToolbar(host)
    richTextToolbar.render(richTextToolbarProps.value)
  } catch (error) {
    if (!active) return
    console.warn('Failed to load the rich text toolbar:', error)
    hideRichTextInlineToolbar({ force: true })
    ElMessage.error('加载富文本格式工具栏失败，请重试')
  }
}, { flush: 'post' })
watch(richTextToolbarProps, next => richTextToolbar?.render(next), { flush: 'post' })

let workspaceColumnPopovers: ReturnType<typeof mountSheetColumnPopovers> | undefined
const columnPopoversProps = computed<SheetColumnPopoversProps>(() => {
  const filter = columnFilterPopover.value
  const note = columnNotePopover.value
  if (!canReadSheet.value) return { filter: null, note: null }
  return {
    filter: filter.visible && filter.columnIndex != null ? {
      column: filter.columnIndex,
      x: filter.x,
      y: filter.y,
      title: filter.header,
      rule: columnFilterPopoverIsDateMode.value ? {
        type: 'date',
        start: filter.draftDateRange[0] ?? '',
        end: filter.draftDateRange[1] ?? '',
        change: (index, value) => { filter.draftDateRange[index] = value },
        shortcut: setColumnFilterDateShortcut,
      } : columnFilterPopoverIsNumberMode.value ? {
        type: 'number',
        operator: filter.draftNumberOperator,
        operators: COLUMN_FILTER_NUMBER_OPERATOR_OPTIONS,
        value: filter.draftNumberValue,
        end: filter.draftNumberValueTo,
        changeOperator: value => { filter.draftNumberOperator = normalizeColumnFilterNumberOperator(value) },
        changeValue: value => { filter.draftNumberValue = value },
        changeEnd: value => { filter.draftNumberValueTo = value },
      } : {
        type: 'text',
        query: filter.draftQuery,
        change: value => { filter.draftQuery = value },
      },
      options: columnFilterPopoverIsOptionMode.value ? {
        entries: columnFilterPopoverOptionEntries.value,
        emptyText: columnFilterPopoverOptionEmptyText.value,
        scopeText: columnFilterPopoverOptionScopeText.value,
        failed: !!filter.globalOptionsError,
        select: setColumnFilterPopoverOptionSelected,
        selectGroup: setColumnFilterPopoverOptionGroupSelected,
        toggleGroup: toggleColumnFilterOptionGroup,
        all: selectAllColumnFilterOptions,
        invert: invertColumnFilterOptions,
        duplicates: selectColumnFilterDuplicateOptions,
        unique: selectColumnFilterUniqueOptions,
      } : undefined,
      close: closeColumnFilterPopover,
      clear: clearColumnFilterPopover,
      apply: applyColumnFilterPopover,
    } : null,
    note: note.visible ? { x: note.x, y: note.y, title: note.title, text: note.note } : null,
  }
})
watch(columnPopoversProps, async (props, _, onCleanup) => {
  if (!props.filter && !props.note) {
    workspaceColumnPopovers?.render(props)
    return
  }
  let current = true
  onCleanup(() => { current = false })
  try {
    if (!workspaceColumnPopovers) {
      const { mountSheetColumnPopovers } = await import('./SheetColumnPopovers')
      if (!current) return
      workspaceColumnPopovers = mountSheetColumnPopovers()
    }
    workspaceColumnPopovers.render(props)
  } catch (error) {
    if (!current) return
    console.warn('Failed to load sheet column popovers:', error)
    closeColumnFilterPopover()
    closeColumnNotePopover()
    ElMessage.error('加载筛选或备注失败，请重试')
  }
}, { flush: 'post' })

watch([() => props.sheetId, () => props.workbookId, () => userStore.accountGeneration], () => {
  closeColumnFilterPopover()
  closeColumnNotePopover()
  closeSheetSettings()
  closeDefinedNamesDialog()
  closeCellLinkDialog()
  closeExcelImportDialog(true)
  closeRowDetailDialog()
  closeColumnSettings()
  closeCellStyleDialog()
  resetUserMatchContext()
  hideRichTextInlineToolbar({ force: true })
  sheetAccessDialog.value = null
  studentLookupFeedbackDialogVisible.value = false
})
watch(canReadSheet, allowed => {
  if (allowed) return
  closeRowDetailDialog()
  closeColumnFilterPopover()
  closeColumnNotePopover()
})
watch(canOpenExcelImportDialog, allowed => { if (!allowed) closeExcelImportDialog(true) })
watch(canRunRegistrationMatchAction, allowed => { if (!allowed) resetUserMatchContext() })
watch(canManageAccess, allowed => { if (!allowed) sheetAccessDialog.value = null })
watch(canEditConfig, allowed => {
  if (!allowed) {
    closeSheetSettings()
    closeDefinedNamesDialog()
    closeCellLinkDialog()
    closeColumnSettings()
    closeCellStyleDialog()
    hideRichTextInlineToolbar({ force: true })
  }
})
const rowDetailDialogProps = computed<SheetWorkspaceDialogs['rowDetail']>(() => {
  const target = rowDetail.value
  if (!target || !canReadSheet.value || workspaceLoading.value) return null
  const creating = target.mode === 'new_registration_student'
  const detail = creating ? target : buildRowDetail(getRowDetailIndex())
  if (!detail || (creating && !canEditData.value)) return null
  return {
    title: creating ? '新增学员' : (detail.rowLabel ? `第 ${detail.rowLabel} 行` : '单独显示此条'),
    fields: detail.items.map(item => {
      const columnId = getColumnEntityId(item.columnIndex)
      return {
        ...item,
        key: columnId || item.columnIndex,
        editable: item.editable && canEditDataColumn(item.columnIndex),
        update: value => updateRowDetailItemValue(target, item.columnIndex, columnId, value),
      }
    }),
    close: closeRowDetailDialog,
    confirm: creating ? confirmNewRegistrationStudentRow : undefined,
  }
})
watch(
  (): SheetWorkspaceDialogs => ({
    settings: sheetSettingsInitialValue.value ? {
      initialSettings: sheetSettingsInitialValue.value,
      showMobileDefaultView: shouldShowStudentLookup.value,
      columnFilterSummary: sheetSettingsColumnFilterSummary.value,
      hiddenColumns: hiddenColumnsForSettings.value,
      onSetAllColumnFilters: setSheetSettingsAllColumnFilters,
      onRestoreColumn: restoreHiddenColumn,
      onCancel: closeSheetSettings,
      onSave: applySheetSettings,
    } : null,
    access: sheetAccessDialog.value,
    names: definedNamesDialogVisible.value ? {
      rows: definedNameDraftRows.value,
      scopes: definedNameScopeOptions.value,
      loading: definedNamesLoading.value,
      saving: definedNamesSaving.value,
      loadFailed: definedNamesLoadFailed.value,
      error: definedNamesError.value,
      add: addDefinedNameDraftRow,
      change: updateDefinedNameDraftRow,
      remove: removeDefinedNameDraftRow,
      retry: openDefinedNamesDialog,
      save: applyDefinedNamesDialog,
      close: closeDefinedNamesDialog,
    } : null,
    link: cellLinkDialogTarget.value ? {
      initialUrl: cellLinkInitialUrl.value,
      save: applyCellLinkDialog,
      close: closeCellLinkDialog,
    } : null,
    excelImport: excelImportActionCell.value && canOpenExcelImportDialog() ? {
      canReset: shouldShowExcelImportResetButton.value,
      canSync: shouldShowExcelImportSyncButton.value,
      running: excelImportRunningMode.value,
      error: excelImportError.value,
      close: () => closeExcelImportDialog(),
      clearError: clearExcelImportError,
      submit: applyExcelImport,
    } : null,
    rowDetail: rowDetailDialogProps.value,
    columnSettings: columnSettingsDialogVisible.value && canEditConfig.value ? getColumnSettingsDialogProps() : null,
    cellStyle: cellStyleDialogVisible.value && canEditConfig.value ? getCellStyleDialogProps() : null,
    userMatch: userMatchDialogVisible.value && canRunRegistrationMatchAction() ? {
      browserFallback: userMatchUseBrowserFallback.value,
      running: activeUserMatchRun.value,
      starting: userMatchStartPending.value,
      status: userMatchRunSummary.value,
      error: userMatchError.value,
      changeFallback: value => { userMatchUseBrowserFallback.value = value; userMatchError.value = '' },
      start: startUserMatchRun,
      close: closeUserMatchDialog,
    } : null,
  }),
  async (dialogs, _, onCleanup) => {
    if (!Object.values(dialogs).some(Boolean)) {
      workspaceDialogs?.render(dialogs)
      return
    }
    let current = true
    onCleanup(() => { current = false })
    try {
      if (!workspaceDialogs) {
        const { mountSheetWorkspaceDialogs } = await import('./mountSheetWorkspaceDialogs')
        if (!current) return
        workspaceDialogs = mountSheetWorkspaceDialogs()
      }
      workspaceDialogs.render(dialogs)
    } catch (error) {
      if (!current) return
      console.warn('Failed to load sheet workspace dialogs:', error)
      closeSheetSettings()
      closeDefinedNamesDialog()
      closeCellLinkDialog()
      closeExcelImportDialog(true)
      closeRowDetailDialog()
      closeColumnSettings()
      closeCellStyleDialog()
      closeUserMatchDialog()
      sheetAccessDialog.value = null
      ElMessage.error('加载表格弹窗失败，请重试')
    }
  },
  { flush: 'post' },
)

onMounted(() => {
  markBootPerf('note-sheet-workspace.mounted', {
    sheetId: props.sheetId ?? null,
    workbookId: props.workbookId ?? null,
    hasInitialDetail: !!props.initialDetail,
    hasInlineDocument: hasInlineDocument.value,
  })
  installSheetPerfLogger()
  scheduleSheetFreezeMeasurement()
  touchContextMenuFallbackEnabled.value = shouldEnableTouchContextMenuFallback()
  bindSheetLayoutObserver()
  window.addEventListener('resize', handleWindowResize)
  window.visualViewport?.addEventListener('resize', handleWindowResize)
  window.addEventListener('scroll', handleWindowScroll, true)
  window.addEventListener('mousedown', handleGlobalMouseDown)
  document.addEventListener('visibilitychange', handleSheetVisibilityChange)
  document.addEventListener('selectionchange', handleRichTextInlineSelectionEvent)
  document.addEventListener('mouseup', handleRichTextInlineSelectionEvent, true)
  document.addEventListener('keyup', handleRichTextInlineSelectionEvent, true)
  document.addEventListener('input', handleInlineEditorInput, true)
  if (props.sheetId != null) {
    void restoreInitialDocument({
      initialDetail: getUsableInitialSheetDetail(props.initialDetail),
      applyInitialWorkspaceView: true,
      reason: 'mounted',
    }).finally(() => {
      markBootPerf('note-sheet-workspace.mounted.restore.finally')
      connectSheetResourceSocket()
      void updateSheetViewportHeight()
    })
  } else if (hasInlineDocument.value) {
    applyInlineSheetDocument()
    void updateSheetViewportHeight()
  } else {
    void updateSheetViewportHeight()
  }
})

onBeforeUnmount(() => {
  sheetPageChanging.value = false
  closeDefinedNamesDialog()
  closeExcelImportDialog(true)
  closeRowDetailDialog()
  resetUserMatchContext()
  stopLookupPanelMount()
  formulaBar?.dispose()
  workspaceDialogs?.dispose()
  workspaceColumnPopovers?.dispose()
  if (sheetFreezeMeasurementFrame != null) {
    window.cancelAnimationFrame(sheetFreezeMeasurementFrame)
    sheetFreezeMeasurementFrame = null
  }
  closeSheetResourceSocket()
  closeRichTextContentEditor({ save: true })
  clearSheetRenderEnhancementFrame()
  clearSheetOverlayAlignmentFrame()
  clearSaveTimer()
  if (readOnlyActionWarningSuppressTimer != null) {
    window.clearTimeout(readOnlyActionWarningSuppressTimer)
    readOnlyActionWarningSuppressTimer = null
  }
  clearDeferredCellSelectionState()
  clearCellLinkOpenPointerGuard()
  resetSheetFilterReloadState()
  clearInitialSheetActionStatusRefreshTimer()
  clearUserMatchRunPollTimer()
  clearClockinLinkDetectionRunPollTimer()
  finishFormulaReferenceRange()
  clearScheduledFormulaBarDraftSync()
  clearScheduledInlineEditorFormulaBarSync()
  clearScheduledRowMarkerSelection()
  clearRowMarkerSelectionAnchor()
  clearFormulaReferencePointerDownReset()
  studentLookupFeedbackHistoryRequestId += 1
  window.removeEventListener('resize', handleWindowResize)
  window.visualViewport?.removeEventListener('resize', handleWindowResize)
  window.removeEventListener('scroll', handleWindowScroll, true)
  window.removeEventListener('mousedown', handleGlobalMouseDown)
  document.removeEventListener('visibilitychange', handleSheetVisibilityChange)
  document.removeEventListener('selectionchange', handleRichTextInlineSelectionEvent)
  document.removeEventListener('mouseup', handleRichTextInlineSelectionEvent, true)
  document.removeEventListener('keyup', handleRichTextInlineSelectionEvent, true)
  document.removeEventListener('input', handleInlineEditorInput, true)
  void flushSheetPerfLogEntries({ beacon: true })
  uninstallSheetPerfLogger()
  sheetLayoutObserver?.disconnect()
  sheetLayoutObserver = null
  stopHotTableMount()
})

/** 工作区切换/关闭前提交编辑并等待远端确认；失败时由宿主保留标签。 */
async function flush() {
  commitPendingSheetGridEdit()
  await nextTick()
  await cellPatchQueue
  if (saveInFlightPromise) await saveInFlightPromise
  if (sheetRemoteConflictActive) throw new Error('工作表存在版本冲突，请先合并本地修改')
  if (isSheetLocallyDirty()) await flushRemoteSave()
  if (isSheetLocallyDirty()) throw new Error('表格尚未保存，请重试；本地草稿已保留')
}

defineExpose({
  flush,
  renameWorksheetTitle,
  canEditConfig,
  isLoading: workspaceLoading,
  openSheetSettings,
  openDefinedNamesDialog,
  hideEmptyColumns,
  detectAndSetOptionFilters,
})
</script>

<template>
  <div
    class="note-sheet-workspace"
    :class="{
      'is-content-height': isContentHeightMode,
      'is-lookup-view': isStudentLookupViewActive,
    }"
    :style="sheetWorkspaceStyle"
  >
    <div
      v-if="shouldRenderSheetContent && (showBackButton || showUserIdentity)"
      class="sheet-topbar"
    >
      <button v-if="showBackButton" type="button" class="sheet-login-button" @click="router.push(backTo)">{{ backLabel }}</button>
      <div v-if="showUserIdentity" class="sheet-user-slot">
        <span v-if="userIdentityLabel" class="sheet-user-identity">{{ userIdentityLabel }}</span>
        <button v-else type="button" class="sheet-login-button" @click="openLoginPage">
          登录
        </button>
      </div>
    </div>

    <div v-if="shouldRenderSheetContent" ref="formulaBarHost" class="sheet-formula-bar" />

    <section
      v-if="isStudentLookupViewActive"
      ref="studentLookupHost"
      class="sheet-student-lookup"
      :style="getStudentLookupLayoutStyle(selectedStudentLookupDetailRecords)"
    />

    <div
      v-if="shouldShowOriginalSheetArea"
      ref="sheetFrameRef"
      v-loading="workspaceLoading && shouldRenderSheetContent"
      class="sheet-frame"
      :class="{
        'is-empty': !shouldRenderSheetContent,
        'has-frozen-columns': fixedColumnsStart > 0,
        'has-frozen-rows': fixedRowsTop > 0,
      }"
      v-context-menu.capture="openSheetContextMenuAt"
    >
      <template v-if="shouldMountOriginalHotTable">
        <div :key="hotTableInstanceKey" ref="hotTableHost" class="ht-theme-main" />
        <div v-if="hotTableFailure" class="sheet-empty-state" role="alert">
          表格网格加载失败，请刷新页面重试。
        </div>
      </template>

      <div v-else class="sheet-empty-state">{{ sheetEmptyStateText }}</div>

      <Teleport to="body">
        <div
          v-if="richTextContentEditor.visible"
          ref="richTextContentEditorRef"
          class="sheet-rich-text-cell-editor"
          :style="[
            richTextContentEditor.style,
            {
              left: `${richTextContentEditor.left}px`,
              top: `${richTextContentEditor.top}px`,
              width: `${richTextContentEditor.width}px`,
              height: `${richTextContentEditor.height}px`,
            },
          ]"
          contenteditable="true"
          spellcheck="false"
          @mousedown.stop
          @click.stop
          @contextmenu.stop
          @input="handleRichTextContentEditorInput"
          @keydown="handleRichTextContentEditorKeyDown"
          @keyup="handleRichTextInlineSelectionEvent"
          @mouseup="handleRichTextInlineSelectionEvent"
          @paste="handleRichTextContentEditorPaste"
        >
          <template v-if="richTextContentEditorSegments.length">
            <span
              v-for="(segment, index) in richTextContentEditorSegments"
              :key="index"
              class="sheet-rich-text-segment"
              :style="getRichTextSegmentStyle(segment.style)"
            >{{ segment.text }}</span>
          </template>
          <br v-else>
        </div>
      </Teleport>

      <div v-if="richTextInlineToolbar.visible" ref="richTextToolbarHost" />
    </div>

    <div v-if="isOriginalSheetViewActive && shouldRenderSheetContent && pageStatusText" class="sheet-pagination-bar">
      <div class="sheet-pagination-status">{{ pageStatusText }}</div>
      <div v-if="effectivePaginationEnabled" ref="sheetPaginationHost" />
    </div>

  </div>
</template>

<style scoped>
:global(.handsontable.htContextMenu table tbody tr td.htCustomMenuRenderer:not(.htSubmenu) > .htItemWrapper:empty) {
  display: none;
}

:global(.note-sheet-insert-menu) {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 170px;
  min-height: 26px;
  margin-inline: calc(2 * var(--ht-gap-size, 4px));
  font: inherit;
}

:global(.note-sheet-insert-menu--submenu) {
  padding-inline-end: calc(var(--ht-icon-size, 16px) + var(--ht-gap-size, 4px) * 3);
}

:global(.note-sheet-insert-menu-action) {
  flex: 1 1 auto;
  min-width: 72px;
  appearance: none;
  border: 0;
  padding: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  line-height: inherit;
  text-align: left;
  white-space: nowrap;
  cursor: pointer;
}

:global(.note-sheet-insert-menu-action:hover) {
  color: #1d4ed8;
}

:global(.note-sheet-insert-menu-input) {
  flex: 0 0 56px;
  width: 56px;
  height: 26px;
  box-sizing: border-box;
  border: 1px solid #d1d5db;
  border-radius: 6px;
  padding: 0 6px;
  background: #fff;
  color: #111827;
  font: inherit;
  line-height: 24px;
}

:global(.note-sheet-insert-menu-input:focus) {
  border-color: #2563eb;
  outline: none;
  box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.14);
}

.note-sheet-workspace {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  height: 100%;
  width: 100%;
  min-height: 0;
  padding: 10px 18px 18px;
  overflow: hidden;
  gap: 10px;
}

.note-sheet-workspace.is-lookup-view {
  overflow-x: hidden;
  overflow-y: auto;
}

.note-sheet-workspace.is-lookup-view .sheet-formula-bar {
  align-self: flex-start;
  width: auto;
}

.note-sheet-workspace.is-content-height {
  align-items: flex-start;
  height: auto;
  min-height: 0;
  overflow: visible;
}

.note-sheet-workspace.is-content-height .sheet-formula-bar,
.note-sheet-workspace.is-content-height .sheet-student-lookup,
.note-sheet-workspace.is-content-height .sheet-frame,
.note-sheet-workspace.is-content-height .sheet-pagination-bar {
  width: min(100%, var(--sheet-content-width, 100%));
}

.note-sheet-workspace.is-content-height .sheet-frame {
  flex: 0 0 auto;
  min-height: 0;
}

.sheet-topbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.sheet-user-slot {
  display: inline-flex;
  align-items: center;
  min-height: 32px;
}

.sheet-user-identity,
.sheet-login-button {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: #475569;
  font-size: 14px;
  line-height: 32px;
  white-space: nowrap;
}

.sheet-login-button {
  border: 0;
  padding: 0;
  background: transparent;
  color: #2563eb;
  cursor: pointer;
}

.sheet-login-button:hover {
  color: #1d4ed8;
}

.sheet-student-lookup {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fbfdff;
}

.note-sheet-workspace.is-lookup-view .sheet-student-lookup {
  width: var(--sheet-student-lookup-panel-width, auto);
  max-width: 100%;
}


.sheet-pagination-bar {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  min-height: 28px;
}

.sheet-pagination-status {
  color: #8b7355;
  font-size: 12px;
  line-height: 1.2;
}

.sheet-formula-bar {
  box-sizing: border-box;
  display: flex;
  align-items: center;
  min-height: 34px;
  border: 1px solid #e7dcc9;
  border-radius: 8px;
  background: #fffdfa;
  overflow: hidden;
}


.sheet-rich-text-cell-editor {
  position: fixed;
  z-index: 3800;
  box-sizing: border-box;
  min-width: 1px;
  min-height: 1px;
  margin: 0;
  border: 0;
  border-radius: 0;
  outline: 0;
  box-shadow: inset 0 0 0 2px #2563eb;
  overflow: auto;
  cursor: text;
}

.sheet-rich-text-cell-editor:focus {
  outline: 0;
}

.sheet-frame {
  position: relative;
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
  overscroll-behavior: none;
  border: 1px solid #e7dcc9;
  border-radius: 10px;
  background: #fff;
}

.sheet-frame.is-empty {
  display: flex;
}

.sheet-empty-state {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
  color: #8c7a62;
  font-size: 13px;
}

.sheet-frame :deep(.handsontable) {
  font-size: 13px;
}

:global(.handsontableInputHolder.sheet-inline-cell-editor-holder) {
  z-index: 3600 !important;
}

:global(textarea.handsontableInput.sheet-inline-cell-editor) {
  border: 0 !important;
  border-radius: 0 !important;
  outline: 0 !important;
  box-shadow: inset 0 0 0 2px #2563eb !important;
  resize: none !important;
}


.sheet-frame :deep(.wtHolder) {
  overscroll-behavior: none;
  -webkit-overflow-scrolling: auto;
}

.sheet-frame :deep(.htCore td),
.sheet-frame :deep(.htCore th) {
  vertical-align: top;
}

.sheet-frame :deep(.handsontable tbody th) {
  vertical-align: middle;
}

.sheet-frame :deep(.handsontable td.sheet-row-marker-cell) {
  padding: 0;
  color: var(--ht-header-row-foreground-color);
  background: var(--ht-header-row-background-color, #f7f7f7) !important;
  font-weight: 400;
  text-align: center;
  vertical-align: middle;
  white-space: nowrap;
}

.sheet-frame :deep(.handsontable th.sheet-row-marker-col-header) {
  background: var(--ht-header-background-color, #f7f7f7) !important;
}

.sheet-frame :deep(.handsontable tbody th .relative) {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  min-height: 100%;
}

.sheet-frame :deep(.handsontable td.sheet-cell-has-link) {
  color: #1d4ed8;
  text-decoration: underline;
  text-underline-offset: 2px;
  cursor: pointer;
}

.sheet-frame :deep(.handsontable td.sheet-cell-has-action) {
  text-align: center !important;
  vertical-align: middle;
}

.sheet-frame :deep(.handsontable td.sheet-grid-note-header-cell.sheet-cell-has-action) {
  background: #f2f2f2 !important;
}

.sheet-frame :deep(.handsontable td.sheet-cell-has-action .sheet-cell-action-button-inner) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-sizing: border-box;
  max-width: 100%;
  min-height: 24px;
  padding: 0 12px;
  border: 1px solid #b8c7e8;
  border-radius: 6px;
  background: #eef5ff;
  color: #1f4f99;
  font: 600 12px/22px Inter, "Segoe UI", sans-serif;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  cursor: pointer;
}

.sheet-frame :deep(.handsontable td.sheet-cell-has-action:hover .sheet-cell-action-button-inner) {
  border-color: #7ea4e8;
  background: #e3efff;
}

.sheet-frame :deep(.handsontable td.sheet-cell-has-action .sheet-cell-action-button-inner.is-running) {
  border-color: #409eff;
  background: #dbeafe;
  color: #1d4ed8;
  cursor: progress;
}

.sheet-frame :deep(.handsontable td.sheet-cell-has-action .sheet-cell-action-button-inner.is-disabled) {
  border-color: #d1d5db;
  background: #f3f4f6;
  color: #9ca3af;
  cursor: not-allowed;
}

.sheet-frame :deep(.handsontable td.sheet-cell-formula-error) {
  color: #b91c1c;
  font-weight: 600;
}

.sheet-frame :deep(.handsontable td.sheet-cell-formula-reference-preview) {
  outline: 2px solid #409eff;
  outline-offset: -2px;
  background-color: rgba(64, 158, 255, 0.08) !important;
}

.sheet-frame :deep(.handsontable td.sheet-cell-single-line) {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sheet-frame :deep(.handsontable td.sheet-cell-wrap) {
  overflow-wrap: anywhere;
  white-space: pre-wrap;
  word-break: break-word;
}

.sheet-frame.has-frozen-columns :deep(.handsontable .ht_clone_inline_start::after),
.sheet-frame.has-frozen-columns :deep(.handsontable .ht_clone_left::after),
.sheet-frame.has-frozen-columns :deep(.handsontable .ht_clone_top_inline_start_corner::after),
.sheet-frame.has-frozen-columns :deep(.handsontable .ht_clone_top_left_corner::after) {
  content: "";
  position: absolute;
  top: 0;
  right: 0;
  bottom: 0;
  z-index: 5;
  width: 2px;
  background: #8f8f8f;
  pointer-events: none;
}

.sheet-frame.has-frozen-rows :deep(.handsontable .ht_clone_top::after) {
  content: "";
  position: absolute;
  right: 0;
  bottom: 0;
  left: 0;
  z-index: 5;
  height: 2px;
  background: #7f9b70;
  pointer-events: none;
}

.sheet-frame.has-frozen-rows :deep(.handsontable .ht_clone_top_inline_start_corner::before),
.sheet-frame.has-frozen-rows :deep(.handsontable .ht_clone_top_left_corner::before) {
  content: "";
  position: absolute;
  right: 0;
  bottom: 0;
  left: 0;
  z-index: 6;
  height: 2px;
  background: #7f9b70;
  pointer-events: none;
}

.sheet-frame :deep(.handsontable td.sheet-freeze-column-boundary),
.sheet-frame :deep(.handsontable th.sheet-freeze-column-boundary) {
  box-shadow: inset -2px 0 0 #8f8f8f;
}

.sheet-frame :deep(.handsontable td.sheet-freeze-row-boundary),
.sheet-frame :deep(.handsontable tbody th.sheet-freeze-row-boundary) {
  box-shadow: inset 0 -2px 0 #7f9b70;
}

.sheet-frame :deep(.handsontable td.sheet-freeze-column-boundary.sheet-freeze-row-boundary) {
  box-shadow:
    inset -2px 0 0 #8f8f8f,
    inset 0 -2px 0 #7f9b70;
}

@keyframes sheet-cut-row-dash {
  to {
    background-position-x: 12px;
  }
}

.sheet-frame :deep(.handsontable td.sheet-cut-row-cell),
.sheet-frame :deep(.handsontable tbody th.sheet-cut-row-cell) {
  background-color: #fff7d6 !important;
}

.sheet-frame :deep(.handsontable td.sheet-cut-row-cell--start),
.sheet-frame :deep(.handsontable tbody th.sheet-cut-row-cell--start) {
  background-image: linear-gradient(90deg, #2563eb 50%, transparent 50%);
  background-position: 0 0;
  background-repeat: repeat-x;
  background-size: 12px 2px;
  animation: sheet-cut-row-dash 0.8s linear infinite;
}

.sheet-frame :deep(.handsontable td.sheet-cut-row-cell--end),
.sheet-frame :deep(.handsontable tbody th.sheet-cut-row-cell--end) {
  background-image: linear-gradient(90deg, #2563eb 50%, transparent 50%);
  background-position: 0 100%;
  background-repeat: repeat-x;
  background-size: 12px 2px;
  animation: sheet-cut-row-dash 0.8s linear infinite;
}

.sheet-frame :deep(.handsontable td.sheet-cut-row-cell--start.sheet-cut-row-cell--end),
.sheet-frame :deep(.handsontable tbody th.sheet-cut-row-cell--start.sheet-cut-row-cell--end) {
  background-image:
    linear-gradient(90deg, #2563eb 50%, transparent 50%),
    linear-gradient(90deg, #2563eb 50%, transparent 50%);
  background-position:
    0 0,
    0 100%;
  background-repeat:
    repeat-x,
    repeat-x;
  background-size:
    12px 2px,
    12px 2px;
}

.sheet-frame :deep(th.sheet-col-marker) {
  background: #f7f7f7 !important;
  color: #8c7a62;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.sheet-frame :deep(th.sheet-col-marker .colHeader) {
  opacity: 0.9;
}

.sheet-frame :deep(.handsontable th.sheet-column-marker-header-selected) {
  background: #e8f2ff !important;
  color: #1d4ed8;
}

.sheet-frame :deep(.handsontable td.sheet-grid-header-cell) {
  font-weight: 700;
  text-align: center;
  vertical-align: middle;
}

.sheet-frame :deep(.handsontable td.sheet-grid-group-header-cell) {
  color: #0f172a;
}

.sheet-frame :deep(.handsontable td.sheet-grid-field-header-cell) {
  background: #e7eefb;
  color: #0f172a;
}

.sheet-frame :deep(.handsontable td.sheet-grid-field-header-cell-filtered) {
  background: #dbeafe;
  color: #0f2f6b;
}

.sheet-frame :deep(.handsontable td.sheet-grid-note-header-cell) {
  background: #f2f2f2;
  color: #5f6368;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.35;
  white-space: pre-wrap;
  word-break: break-word;
}

.sheet-frame :deep(.sheet-header-label) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  width: 100%;
  min-width: 0;
}

.sheet-frame :deep(.sheet-header-title) {
  display: block;
  flex: 0 0 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sheet-frame :deep(.sheet-header-title.has-link) {
  color: #1d4ed8;
  text-decoration: underline;
  text-underline-offset: 2px;
  cursor: pointer;
}

.sheet-frame :deep(.sheet-header-filter-button) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 18px;
  height: 18px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 4px;
  background: transparent;
  color: #64748b;
  cursor: pointer;
}

.sheet-frame :deep(.sheet-header-filter-button:hover),
.sheet-frame :deep(.sheet-header-filter-button.is-active) {
  border-color: #93c5fd;
  background: #eff6ff;
  color: #1d4ed8;
}

.sheet-frame :deep(.sheet-header-filter-button svg) {
  width: 12px;
  height: 12px;
  fill: currentColor;
}

.sheet-frame :deep(.sheet-header-rename-input) {
  min-width: 32px;
  border: 0;
  outline: none;
  background: transparent;
  padding: 0;
  margin: 0;
  color: inherit;
  font: inherit;
  font-weight: 700;
  line-height: 1.2;
}

@media (max-width: 900px) {
  .note-sheet-workspace {
    padding: 12px;
  }

  .sheet-student-lookup {
    padding: 9px;
  }

  .note-sheet-workspace.is-lookup-view {
    --sheet-lookup-sticky-formula-height: 34px;
    --sheet-lookup-sticky-scroll-padding: 12px;
    --sheet-lookup-sticky-side-bleed: 13px;
  }

  .note-sheet-workspace.is-lookup-view .sheet-formula-bar {
    position: sticky;
    top: calc(-1 * var(--sheet-lookup-sticky-scroll-padding));
    z-index: 21;
    width: 100%;
    max-width: 100%;
  }



}
</style>
