<script setup lang="ts">
import { compactText, formatCountLabel, formatRawValue, splitFanxiuList, uniqueLabels } from './wikiPresentation'
import {
  buildLinearFormula, buildProgressionDisplayGroups, buildProgressionStepFormulaText, buildProgressionViewGroups,
  formatFormulaNumber, getNumericTokens, getProgressionDisplayTitle, getProgressionParagraphTemplateSignature,
  getProgressionRenderedText, getProgressionSectionLines, getProgressionSections, getProgressionSectionTitle,
  getProgressionTitleHint, hasFeatureLink, isBlankProgressionLine, nearlyEqual, progressionConsumeSignature,
  shouldRenderProgressionSections, splitProgressionParagraphs, splitProgressionSectionsFromText,
  type ProgressionInheritedBadge,
} from './wikiProgression'
import type { WikiCatalogActions, WikiCatalogSnapshot } from './wikiCatalogContract'
import { isAuxiliaryWikiTab, normalizeWikiTab, PAGE_CONFIG_STORAGE_KEY, WIKI_TABS, type WikiTab } from './wikiTabs'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, watchEffect } from 'vue'
import type { ReactRouteLocation } from '@/router/reactRoute'
import type { BrowserQuery } from '@/router/resolveCompatibility'
import { ElMessage } from 'element-plus'
import { Search, TopRight } from '@element-plus/icons-vue'
import UniversalNoteEditor from '@/features/notes/components/UniversalNoteEditor.vue'
import StandardPagination from '@/components/StandardPagination.vue'
import { noteKey, type NoteNode, useNoteStore } from '@/api/notes'
import type { EditableNotePatch } from '@/features/notes/noteAutoSave'
import {
  NOTE_CATEGORY_DEFAULT,
  NOTE_FORM_DOCUMENT,
  NOTE_SCENE_DEFAULT,
} from '@/features/notes/noteSemantics'

import {
  buildFanxiuResourceHref,
  buildFanxiuLinkTargetGroups,
  buildFanxiuRewardPreview,
  cleanFanxiuDisplayText,
  cleanFanxiuPreview,
  escapeFanxiuHtml,
  renderFanxiuRichText,
  sameFanxiuPreview,
  type FanxiuResourceType,
  type FanxiuResourceLinkTarget,
} from '../resourceRenderer'
import FanxiuResourceHoverScope from '../FanxiuResourceHoverScope.vue'
import FanxiuLinkedItemChip from '../FanxiuLinkedItemChip.vue'
import { formatChineseCompactNumber } from '../numberFormat'
import {
  getFanxiuActivityCard,
  searchFanxiuActivityCards,
  type FanxiuActivityCard,
  type FanxiuActivityChallengeLevel,
  type FanxiuActivityChallengeRarityStat,
  type FanxiuActivityChallengeSection,
  type FanxiuActivityOption,
  type FanxiuActivityRewardRow,
  type FanxiuActivityRewardSection,
  type FanxiuActivitySearchItem,
  type FanxiuActivityStats,
} from '@/api/fanxiu/activityCatalog';
import {
  getFanxiuGongfaCard,
  getFanxiuGongfaHomeMakeBuffParameterSemantics,
  getFanxiuGongfaHomeMakeStaticDetail,
  getFanxiuGongfaHomeMakeXianShuFormulaCatalog,
  getFanxiuGongfaSpecialFazeCatalog,
  searchFanxiuGongfaCards,
  type FanxiuGongfaCard,
  type FanxiuGongfaHomeMakeBuffParameterGroup,
  type FanxiuGongfaHomeMakeBuffParameterLink,
  type FanxiuGongfaHomeMakeBuffParameterSemanticsResponse,
  type FanxiuGongfaHomeMakeStaticDetailResponse,
  type FanxiuGongfaHomeMakeStaticDetailRow,
  type FanxiuGongfaHomeMakeXianShuFormulaCatalogResponse,
  type FanxiuGongfaHomeMakeXianShuFormulaGroup,
  type FanxiuGongfaLinkedItem,
  type FanxiuGongfaProgressionRow,
  type FanxiuGongfaProgressionSection,
  type FanxiuGongfaQualityPartOption,
  type FanxiuGongfaSearchItem,
  type FanxiuGongfaSkill,
  type FanxiuGongfaSkillTypeOption,
  type FanxiuGongfaStats,
  type FanxiuGongfaSpecialFazeCatalogResponse,
  type FanxiuGongfaSpecialFazeEffectType,
  type FanxiuGongfaSpecialFazeReason,
  type FanxiuGongfaSpecialFazeStage,
} from '@/api/fanxiu/gongfa';
import {
  getFanxiuItemCard,
  searchFanxiuItemCards,
  type FanxiuItemCard,
  type FanxiuItemIconQualityOption,
  type FanxiuItemIconOption,
  type FanxiuItemQualityOption,
  type FanxiuItemSearchItem,
  type FanxiuItemStats,
  type FanxiuItemTypeOption,
} from '@/api/fanxiu/items';
import {
  getFanxiuLatestWorldlineActivitySchedule,
  type FanxiuWorldlineActivityItem,
  type FanxiuWorldlineActivityScheduleResponse,
} from '@/api/fanxiu/activities';
import {
  getFanxiuWikiMediaUrl,
  getFanxiuWikiLinkTargets,
} from '@/api/fanxiu/wiki';
import {
  getFanxiuResourceIconUrl,
  type FanxiuFacetIndex,
  type FanxiuTimelineHint,
} from '@/api/fanxiu/catalogCommon';

const props = defineProps<{
  signal: AbortSignal
  route: ReactRouteLocation
  replaceQuery: (query: BrowserQuery) => void
  resolveHref: (path: string) => string
  publish: (snapshot: WikiCatalogSnapshot, actions: WikiCatalogActions) => void
}>()

const SEARCH_HISTORY_STORAGE_KEY = 'fanxiu:wiki:search-history'
const ACTIVITY_PERIOD_PANE_HEIGHT_STORAGE_KEY = 'fanxiu:wiki:activity-period-pane-height'
const ACTIVITY_NOTE_QUERY_TAB_ID = 'fanxiu-wiki-activity-note-binding'
const ACTIVITY_NOTE_INDEX_QUERY_TAB_ID = 'fanxiu-wiki-activity-note-index'
const ACTIVITY_NOTE_FIELD_SOURCE = '__fanxiu_source'
const ACTIVITY_NOTE_FIELD_ACTIVITY_ID = '__fanxiu_activity_id'
const ACTIVITY_NOTE_FIELD_ACTIVITY_NAME = '__fanxiu_activity_name'
const FACET_OPTION_DISPLAY_LIMIT = 100
const SEARCH_HISTORY_LIMIT = 12
const PAGE_SIZE_OPTIONS = [20, 50, 100, 200]
const NON_LIST_ACTIVITY_PAGE_SIZE = 5000
const ACTIVITY_CALENDAR_WEEKDAY_LABELS = ['一', '二', '三', '四', '五', '六', '日']

type SortMode = 'default' | 'time_asc' | 'time_desc'
type ActivityViewMode = 'list' | 'document' | 'period'
type StaticAssetCatalogView = 'semantic'
type SortOrder = 'asc' | 'desc'
const ACTIVITY_VIEW_MODE_OPTIONS: Array<{ value: ActivityViewMode, label: string }> = [
  { value: 'list', label: '列表' },
  { value: 'period', label: '日程' },
  { value: 'document', label: '文档' },
]
const ACTIVITY_PERIOD_SIDE_DAYS = 60
const ACTIVITY_PERIOD_INITIAL_LEAD_DAYS = 3
const ACTIVITY_PERIOD_LABEL_MIN_DAYS = 2.4
const ACTIVITY_PERIOD_LABEL_MAX_DAYS = 4.8
const ACTIVITY_PERIOD_LANE_HEIGHT = 42
const SORT_MODE_ORDER: SortMode[] = ['default', 'time_asc', 'time_desc']
const SORT_MODE_LABELS: Record<SortMode, string> = {
  default: '默认',
  time_asc: '时间↑',
  time_desc: '时间↓',
}
const PROGRESSION_ORDER = ['special_jie', 'renjie_jie', 'star', 'upgrade', 'gongfa_jie', 'lingjie_jie']
const GONGFA_QUALITY_GRADE_ORDER = ['上品', '珍品', '绝品', '仙品', '神品', '圣品']
const AUDIO_KIND_FILTER_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'bgm', label: 'BGM' },
  { value: 'ambient', label: 'AMB' },
  { value: 'ui', label: 'UI' },
  { value: 'audio', label: '音效' },
] as const
const ACTIVITY_SERVER_SCOPE_OPTIONS = [
  { value: '', label: '全部区服' },
  { value: 'current', label: '当前服：岁序更替' },
] as const
const PROGRESSION_LABELS: Record<string, string> = {
  gongfa_jie: '功法进阶',
  lingjie_jie: '灵界进阶',
  renjie_jie: '人界重数',
  special_jie: '特殊进阶',
  star: '升星',
  upgrade: '升级',
}
const richColorMap: Record<string, string> = {
  '#017077': '#18e5e3',
  '#193970': '#9dc8ff',
  '#2a4b10': '#b9f08f',
  '#3e147d': '#caa7ff',
  '#73123a': '#ff8ac7',
  '#864c00': '#ffd45f',
  '#9e1e09': '#ff9f8b',
}

const lightRichColorMap: Record<string, string> = {
  '#017077': '#007f86',
  '#193970': '#245da8',
  '#2a4b10': '#2f8f1d',
  '#3e147d': '#6a3eb1',
  '#73123a': '#b22666',
  '#864c00': '#b16a00',
  '#9e1e09': '#c83b22',
}

const WIKI_LINK_ALIAS_BLACKLIST = new Set(['攻击'])

type PageConfig = {
  activeTab?: WikiTab
  query?: string
  gongfaQualityFilter?: string
  gongfaQualityGradeFilter?: string
  gongfaQualityFamilyFilter?: string
  gongfaSkillTypeFilter?: string
  itemQualityFilter?: string
  itemTypeFilter?: string
  itemSubTypeFilter?: string
  itemIconQualityFilter?: string
  itemIconNameFilter?: string
  itemSmallIconQualityFilter?: string
  itemSmallIconNameFilter?: string
  activityKindFilter?: string
  activityTimeFilter?: string
  activityTypeFilter?: string
  activityServerScope?: string
  activityViewMode?: ActivityViewMode
  activityHideOver30Days?: boolean
  visualAssetGroupFilter?: string
  staticAssetCatalogView?: StaticAssetCatalogView
  staticAssetGroupFilter?: string
  audioKindFilter?: string
  digitDoorStageFilter?: string
  protocolFeature?: string
  protocolRoleFilter?: string
  protocolOperationFilter?: string
  qualityFilter?: string
  sortMode?: SortMode
  page?: number
  pageSize?: number
  selectedId?: string
  expandedFacetRows?: Record<string, boolean>
}

type WikiLinkedItem = FanxiuGongfaLinkedItem
type WikiLinkTarget = FanxiuResourceLinkTarget
type ActivityScheduleEntry = {
  id: string
  selectId: string
  item: FanxiuActivitySearchItem
  dateText: string
  dateValue: string
  endDateText: string
  endDateValue: string
  dateLabel: string
  timeText: string
  endTimeText: string
  startMs: number
  endMs: number
  monthKey: string
  monthLabel: string
  periodStartMs: number
  periodEndMs: number
  periodStagePoints: ActivityPeriodStagePoint[]
  runtime?: FanxiuWorldlineActivityItem
}

type ActivityPeriodStageKind = 'prepare' | 'active' | 'reward' | 'close' | 'fallback'

type ActivityPeriodStagePoint = {
  kind: ActivityPeriodStageKind
  source: string
  label: string
  ms: number
  dateValue: string
  timeText: string
}

type ActivityPeriodSegment = {
  key: string
  kind: ActivityPeriodStageKind
  label: string
  left: number
  width: number
}

type ActivityPeriodDay = {
  key: string
  dayLabel: string
  weekdayLabel: string
  isToday: boolean
}

type ActivityPeriodRow = {
  entry: ActivityScheduleEntry
  lane: number
  left: number
  width: number
  labelLeft: number
  labelTop: number
  labelWidth: number
  rangeLabel: string
  segments: ActivityPeriodSegment[]
}

const activeTab = ref<WikiTab>('item')
const noteStore = useNoteStore()
const selectedAuxiliaryTab = ref<WikiTab>('visual')
const query = ref('')
const searchHistory = ref<Record<WikiTab, string[]>>({
  storage_bag: [],
  mail: [],
  player_profile: [],
  lingquan_quiz: [],
  item: [],
  visual: [],
  asset: [],
  audio: [],
  activity: [],
  gongfa: [],
  xianyuan: [],
  guide_video: [],
  lingjie: [],
  digitdoor: [],
  digitdoor_level: [],
  digitdoor_enhance: [],
  doupotd: [],
  doupotd_reward: [],
  protocol: [],
})
const gongfaQualityGradeFilter = ref('')
const gongfaQualityFamilyFilter = ref('')
const gongfaSkillTypeFilter = ref('')
const itemQualityFilter = ref('')
const itemTypeFilter = ref('')
const itemSubTypeFilter = ref('')
const itemIconQualityFilter = ref('')
const itemIconNameFilter = ref('')
const itemSmallIconQualityFilter = ref('')
const itemSmallIconNameFilter = ref('')
const activityKindFilter = ref('')
const activityTimeFilter = ref('')
const activityTypeFilter = ref('')
const activityServerScope = ref('')
const activityViewMode = ref<ActivityViewMode>('list')
const activityHideOver30Days = ref(true)
const activityWorldlineSchedule = ref<FanxiuWorldlineActivityScheduleResponse | null>(null)
const loadingActivityWorldlineSchedule = ref(false)
const activityPeriodScrollRef = ref<HTMLElement | null>(null)
const activityWorkspaceRef = ref<HTMLElement | null>(null)
const activityPeriodListRef = ref<HTMLElement | null>(null)
const activityPeriodInitialScrollDone = ref(false)
let activityPeriodScrollTimer: number | null = null
const visualAssetGroupFilter = ref('')
const staticAssetCatalogView = ref<StaticAssetCatalogView>('semantic')
const staticAssetGroupFilter = ref('')
const audioKindFilter = ref('')
const digitDoorStageFilter = ref('')
const protocolFeature = ref('bluestarsea')
const protocolRoleFilter = ref('')
const protocolOperationFilter = ref('')
const expandedFacetRows = ref<Record<string, boolean>>({})
const sortMode = ref<SortMode>('default')
const page = ref(1)
const pageSize = ref(50)
const total = ref(0)
const stats = ref<FanxiuGongfaStats>({})
const itemStats = ref<FanxiuItemStats>({})
const activityStats = ref<FanxiuActivityStats>({})
const catalogPath = ref('')
const gongfaQualityGradeOptions = ref<FanxiuGongfaQualityPartOption[]>([])
const gongfaQualityFamilyOptions = ref<FanxiuGongfaQualityPartOption[]>([])
const gongfaSkillTypeOptions = ref<FanxiuGongfaSkillTypeOption[]>([])
const itemQualityOptions = ref<FanxiuItemQualityOption[]>([])
const itemTypeOptions = ref<FanxiuItemTypeOption[]>([])
const itemSubTypeOptions = ref<FanxiuItemTypeOption[]>([])
const itemIconQualityOptions = ref<FanxiuItemIconQualityOption[]>([])
const itemHighReuseIconOptions = ref<FanxiuItemIconOption[]>([])
const itemSmallIconQualityOptions = ref<FanxiuItemIconQualityOption[]>([])
const itemHighReuseSmallIconOptions = ref<FanxiuItemIconOption[]>([])
const activityKindOptions = ref<FanxiuActivityOption[]>([])
const activityTimeOptions = ref<FanxiuActivityOption[]>([])
const activityTypeOptions = ref<FanxiuActivityOption[]>([])
const gongfaFacetIndex = ref<FanxiuFacetIndex | null>(null)
const itemFacetIndex = ref<FanxiuFacetIndex | null>(null)
const activityFacetIndex = ref<FanxiuFacetIndex | null>(null)
const gongfaItems = ref<FanxiuGongfaSearchItem[]>([])
const itemItems = ref<FanxiuItemSearchItem[]>([])
const activityItems = ref<FanxiuActivitySearchItem[]>([])
const selectedId = ref('')
const selectedCard = ref<FanxiuGongfaCard | null>(null)
const selectedItem = ref<FanxiuItemCard | null>(null)
const selectedActivity = ref<FanxiuActivityCard | null>(null)
const selectedActivityNote = ref<NoteNode | undefined>(undefined)
const loadingActivityNote = ref(false)
const activityChallengeThresholdRanks = ref<Record<string, number>>({})
const selectedHomeMakeStaticDetail = ref<FanxiuGongfaHomeMakeStaticDetailResponse | null>(null)
const selectedHomeMakeBuffParameterSemantics = ref<FanxiuGongfaHomeMakeBuffParameterSemanticsResponse | null>(null)
const selectedHomeMakeXianShuFormulaCatalog = ref<FanxiuGongfaHomeMakeXianShuFormulaCatalogResponse | null>(null)
const selectedSpecialFazeCatalog = ref<FanxiuGongfaSpecialFazeCatalogResponse | null>(null)
const homeMakeBuffOverview = ref<FanxiuGongfaHomeMakeBuffParameterSemanticsResponse | null>(null)
const homeMakeBuffParameterQuery = ref('')
const homeMakeFormulaQuery = ref('')
const homeMakeBuffOverviewQuery = ref('')
const selectedProgressionType = ref('')
const wikiLinkIndexItems = ref<WikiLinkTarget[]>([])
const objectDetailRef = ref<HTMLElement | null>(null)
const contextMenu = ref({
  visible: false,
  x: 0,
  y: 0,
  href: '',
})
const loadingList = ref(false)
const loadingDetail = ref(false)
const loadingHomeMakeStaticDetail = ref(false)
const loadingHomeMakeBuffParameterSemantics = ref(false)
const loadingHomeMakeFormulaCatalog = ref(false)
const loadingSpecialFazeCatalog = ref(false)
const loadingHomeMakeBuffOverview = ref(false)
const gongfaDetailCache = new Map<string, FanxiuGongfaCard>()
const gongfaHomeMakeStaticDetailCache = new Map<string, FanxiuGongfaHomeMakeStaticDetailResponse | null>()
const gongfaHomeMakeBuffParameterSemanticsCache = new Map<string, FanxiuGongfaHomeMakeBuffParameterSemanticsResponse | null>()
const gongfaHomeMakeFormulaCatalogCache = new Map<string, FanxiuGongfaHomeMakeXianShuFormulaCatalogResponse | null>()
const gongfaSpecialFazeCatalogCache = new Map<string, FanxiuGongfaSpecialFazeCatalogResponse | null>()
const itemDetailCache = new Map<string, FanxiuItemCard>()
const itemDetailRefreshAttempts = new Map<string, string>()
const activityDetailCache = new Map<string, FanxiuActivityCard>()
const activityNoteCache = new Map<string, NoteNode | null>()
const activityDocumentNotes = ref<Record<string, NoteNode>>({})
let listRequestSeq = 0
let detailRequestSeq = 0
let activityNoteRequestSeq = 0
let activityDocumentRequestSeq = 0
let homeMakeStaticDetailRequestSeq = 0
let homeMakeBuffParameterSemanticsRequestSeq = 0
let homeMakeFormulaCatalogRequestSeq = 0
let specialFazeCatalogRequestSeq = 0
let homeMakeBuffOverviewRequestSeq = 0
let wikiLinkTargetRequestSeq = 0
let resolvedWikiLinkTargetSignature = ''
let applyingRouteState = false
let internalTabNavigation = false

function queryValue(value: unknown) {
  if (Array.isArray(value)) return String(value[0] ?? '').trim()
  return String(value ?? '').trim()
}

function setRouteQueryValue(query: Record<string, unknown>, key: string, value: string) {
  const text = value.trim()
  if (text) {
    query[key] = text
  } else {
    delete query[key]
  }
}

function normalizeRouteObjectId(tab: WikiTab | null, value: unknown) {
  const text = queryValue(value)
  if (tab === 'activity' && text && !/^\d+$/.test(text)) return ''
  return text
}

function applyRouteState() {
  const routeTab = normalizeWikiTab(props.route.query.tab, selectedAuxiliaryTab.value)
  const hasRouteId = Object.prototype.hasOwnProperty.call(props.route.query, 'id')
  const routeId = normalizeRouteObjectId(routeTab, props.route.query.id)
  const routeSearch = queryValue(props.route.query.q)
  const routeItemQualityFilter = queryValue(props.route.query.quality_name)
  const routeItemTypeFilter = queryValue(props.route.query.type_key)
  const routeItemSubTypeFilter = queryValue(props.route.query.sub_type_key)
  const routeItemIconQualityFilter = queryValue(props.route.query.icon_quality)
  const routeItemIconNameFilter = queryValue(props.route.query.icon_name)
  const routeItemSmallIconQualityFilter = queryValue(props.route.query.small_icon_quality)
  const routeItemSmallIconNameFilter = queryValue(props.route.query.small_icon_name)
  let changed = false
  applyingRouteState = true
  try {
    if (routeTab && isAuxiliaryWikiTab(routeTab)) {
      selectedAuxiliaryTab.value = routeTab
    }
    if (routeTab && activeTab.value !== routeTab) {
      activeTab.value = routeTab
      changed = true
    }
    if (routeTab && query.value !== routeSearch) {
      query.value = routeSearch
      changed = true
    }
    if (routeTab === 'item') {
      if (itemQualityFilter.value !== routeItemQualityFilter) {
        itemQualityFilter.value = routeItemQualityFilter
        changed = true
      }
      if (itemTypeFilter.value !== routeItemTypeFilter) {
        itemTypeFilter.value = routeItemTypeFilter
        changed = true
      }
      if (itemSubTypeFilter.value !== routeItemSubTypeFilter) {
        itemSubTypeFilter.value = routeItemSubTypeFilter
        changed = true
      }
      if (itemIconQualityFilter.value !== routeItemIconQualityFilter) {
        itemIconQualityFilter.value = routeItemIconQualityFilter
        changed = true
      }
      if (itemIconNameFilter.value !== routeItemIconNameFilter) {
        itemIconNameFilter.value = routeItemIconNameFilter
        changed = true
      }
      if (itemSmallIconQualityFilter.value !== routeItemSmallIconQualityFilter) {
        itemSmallIconQualityFilter.value = routeItemSmallIconQualityFilter
        changed = true
      }
      if (itemSmallIconNameFilter.value !== routeItemSmallIconNameFilter) {
        itemSmallIconNameFilter.value = routeItemSmallIconNameFilter
        changed = true
      }
    }
    if (hasRouteId && selectedId.value !== routeId) {
      selectedId.value = routeId
      changed = true
    } else if (routeTab && !hasRouteId && selectedId.value) {
      selectedId.value = ''
      changed = true
    }
  } finally {
    applyingRouteState = false
  }
  return changed
}

function syncRouteState() {
  if (applyingRouteState) return
  const nextQuery = { ...props.route.query }
  nextQuery.tab = activeTab.value
  if (selectedId.value) {
    nextQuery.id = selectedId.value
  } else {
    delete nextQuery.id
  }
  if (queryValue(props.route.query.q) && query.value) {
    nextQuery.q = query.value
  } else {
    delete nextQuery.q
  }
  if (activeTab.value === 'item') {
    setRouteQueryValue(nextQuery, 'quality_name', itemQualityFilter.value)
    setRouteQueryValue(nextQuery, 'type_key', itemTypeFilter.value)
    setRouteQueryValue(nextQuery, 'sub_type_key', itemSubTypeFilter.value)
    setRouteQueryValue(nextQuery, 'icon_quality', itemIconQualityFilter.value)
    setRouteQueryValue(nextQuery, 'icon_name', itemIconNameFilter.value)
    setRouteQueryValue(nextQuery, 'small_icon_quality', itemSmallIconQualityFilter.value)
    setRouteQueryValue(nextQuery, 'small_icon_name', itemSmallIconNameFilter.value)
  } else {
    delete nextQuery.quality_name
    delete nextQuery.type_key
    delete nextQuery.sub_type_key
    delete nextQuery.icon_quality
    delete nextQuery.icon_name
    delete nextQuery.small_icon_quality
    delete nextQuery.small_icon_name
  }
  const routeMatches = queryValue(props.route.query.tab) === activeTab.value
    && queryValue(props.route.query.id) === selectedId.value
    && queryValue(props.route.query.quality_name) === queryValue(nextQuery.quality_name)
    && queryValue(props.route.query.type_key) === queryValue(nextQuery.type_key)
    && queryValue(props.route.query.sub_type_key) === queryValue(nextQuery.sub_type_key)
    && queryValue(props.route.query.icon_quality) === queryValue(nextQuery.icon_quality)
    && queryValue(props.route.query.icon_name) === queryValue(nextQuery.icon_name)
    && queryValue(props.route.query.small_icon_quality) === queryValue(nextQuery.small_icon_quality)
    && queryValue(props.route.query.small_icon_name) === queryValue(nextQuery.small_icon_name)
  if (routeMatches) return
  props.replaceQuery(nextQuery)
}

function canUseLocalStorage() {
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined'
}

function normalizePage(value: unknown, fallback = 1) {
  const numeric = Math.floor(Number(value))
  return Number.isFinite(numeric) && numeric > 0 ? numeric : fallback
}

function normalizePageSize(value: unknown, fallback = 50) {
  const numeric = Math.floor(Number(value))
  return PAGE_SIZE_OPTIONS.includes(numeric) ? numeric : fallback
}

function normalizeSortMode(value: unknown): SortMode {
  const text = String(value ?? '').trim()
  return text === 'time_asc' || text === 'time_desc' ? text : 'default'
}

function normalizeActivityViewMode(value: unknown): ActivityViewMode {
  const text = String(value ?? '').trim().toLowerCase()
  if (text === 'document') return text
  if (text === 'period') return text
  return 'list'
}

function normalizeAudioKindFilter(value: unknown) {
  const text = String(value ?? '').trim().toLowerCase()
  if (text === 'amb') return 'ambient'
  return AUDIO_KIND_FILTER_OPTIONS.some(option => option.value === text) ? text : ''
}

function createEmptySearchHistory(): Record<WikiTab, string[]> {
  return Object.fromEntries(WIKI_TABS.map(tab => [tab.key, [] as string[]])) as Record<WikiTab, string[]>
}

function normalizeSearchQuery(value: unknown) {
  return String(value ?? '').replace(/\s+/g, ' ').trim()
}

function normalizeSearchHistoryList(value: unknown) {
  if (!Array.isArray(value)) return []
  const seen = new Set<string>()
  const list: string[] = []
  for (const item of value) {
    const text = normalizeSearchQuery(item)
    if (!text || seen.has(text)) continue
    seen.add(text)
    list.push(text)
    if (list.length >= SEARCH_HISTORY_LIMIT) break
  }
  return list
}

function loadSearchHistory() {
  if (!canUseLocalStorage()) return
  try {
    const raw = window.localStorage.getItem(SEARCH_HISTORY_STORAGE_KEY)
    if (!raw) return
    const data = JSON.parse(raw) as Partial<Record<WikiTab, unknown>>
    const next = createEmptySearchHistory()
    for (const tab of WIKI_TABS) {
      next[tab.key] = normalizeSearchHistoryList(data?.[tab.key])
    }
    searchHistory.value = next
  } catch (error) {
    console.warn('Failed to load Fanxiu wiki search history:', error)
    window.localStorage.removeItem(SEARCH_HISTORY_STORAGE_KEY)
  }
}

function persistSearchHistory() {
  if (!canUseLocalStorage()) return
  try {
    window.localStorage.setItem(SEARCH_HISTORY_STORAGE_KEY, JSON.stringify(searchHistory.value))
  } catch (error) {
    console.warn('Failed to persist Fanxiu wiki search history:', error)
  }
}

function recordSearchHistory(value = query.value) {
  const text = normalizeSearchQuery(value)
  if (!text) return
  const current = searchHistory.value[activeTab.value] ?? []
  searchHistory.value = {
    ...searchHistory.value,
    [activeTab.value]: [
      text,
      ...current.filter(item => item !== text),
    ].slice(0, SEARCH_HISTORY_LIMIT),
  }
  persistSearchHistory()
}

function clearCurrentSearchHistory() {
  searchHistory.value = {
    ...searchHistory.value,
    [activeTab.value]: [],
  }
  persistSearchHistory()
}

function loadPageConfig() {
  if (!canUseLocalStorage()) return
  try {
    const raw = window.localStorage.getItem(PAGE_CONFIG_STORAGE_KEY)
    if (!raw) return
    const config = JSON.parse(raw) as PageConfig
    const configTab = normalizeWikiTab(config.activeTab)
    if (configTab) {
      activeTab.value = configTab
      if (isAuxiliaryWikiTab(configTab)) selectedAuxiliaryTab.value = configTab
    }
    query.value = String(config.query ?? '')
    gongfaQualityGradeFilter.value = String(config.gongfaQualityGradeFilter ?? '')
    gongfaQualityFamilyFilter.value = String(config.gongfaQualityFamilyFilter ?? '')
    gongfaSkillTypeFilter.value = String(config.gongfaSkillTypeFilter ?? '')
    itemQualityFilter.value = String(config.itemQualityFilter ?? '')
    itemTypeFilter.value = String(config.itemTypeFilter ?? '')
    itemSubTypeFilter.value = String(config.itemSubTypeFilter ?? '')
    itemIconQualityFilter.value = String(config.itemIconQualityFilter ?? '')
    itemIconNameFilter.value = String(config.itemIconNameFilter ?? '')
    itemSmallIconQualityFilter.value = String(config.itemSmallIconQualityFilter ?? '')
    itemSmallIconNameFilter.value = String(config.itemSmallIconNameFilter ?? '')
    activityKindFilter.value = String(config.activityKindFilter ?? '')
    activityTimeFilter.value = String(config.activityTimeFilter ?? '')
    activityTypeFilter.value = String(config.activityTypeFilter ?? '')
    activityServerScope.value = String(config.activityServerScope ?? '')
    activityViewMode.value = normalizeActivityViewMode(config.activityViewMode)
    activityHideOver30Days.value = config.activityHideOver30Days !== false
    visualAssetGroupFilter.value = String(config.visualAssetGroupFilter ?? '')
    staticAssetGroupFilter.value = String(config.staticAssetGroupFilter ?? '')
    audioKindFilter.value = normalizeAudioKindFilter(config.audioKindFilter)
    digitDoorStageFilter.value = String(config.digitDoorStageFilter ?? '')
    protocolFeature.value = String(config.protocolFeature ?? 'bluestarsea') || 'bluestarsea'
    protocolRoleFilter.value = String(config.protocolRoleFilter ?? '')
    protocolOperationFilter.value = String(config.protocolOperationFilter ?? '')
    sortMode.value = normalizeSortMode(config.sortMode)
    page.value = normalizePage(config.page, 1)
    pageSize.value = normalizePageSize(config.pageSize, 50)
    selectedId.value = String(config.selectedId ?? '')
    expandedFacetRows.value = config.expandedFacetRows && typeof config.expandedFacetRows === 'object'
      ? { ...config.expandedFacetRows }
      : {}
  } catch (error) {
    console.warn('Failed to load persisted Fanxiu wiki object page config:', error)
    window.localStorage.removeItem(PAGE_CONFIG_STORAGE_KEY)
  }
}

function persistPageConfig() {
  if (!canUseLocalStorage()) return
  try {
    const saved = JSON.parse(window.localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) || '{}') ?? {}
    window.localStorage.setItem(PAGE_CONFIG_STORAGE_KEY, JSON.stringify({
      ...saved,
      activeTab: activeTab.value,
      query: query.value,
      gongfaQualityGradeFilter: gongfaQualityGradeFilter.value,
      gongfaQualityFamilyFilter: gongfaQualityFamilyFilter.value,
      gongfaSkillTypeFilter: gongfaSkillTypeFilter.value,
      itemQualityFilter: itemQualityFilter.value,
      itemTypeFilter: itemTypeFilter.value,
      itemSubTypeFilter: itemSubTypeFilter.value,
      itemIconQualityFilter: itemIconQualityFilter.value,
      itemIconNameFilter: itemIconNameFilter.value,
      itemSmallIconQualityFilter: itemSmallIconQualityFilter.value,
      itemSmallIconNameFilter: itemSmallIconNameFilter.value,
      activityKindFilter: activityKindFilter.value,
      activityTimeFilter: activityTimeFilter.value,
      activityTypeFilter: activityTypeFilter.value,
      activityServerScope: activityServerScope.value,
      activityViewMode: activityViewMode.value,
      activityHideOver30Days: activityHideOver30Days.value,
      visualAssetGroupFilter: visualAssetGroupFilter.value,
      staticAssetCatalogView: staticAssetCatalogView.value,
      staticAssetGroupFilter: staticAssetGroupFilter.value,
      audioKindFilter: audioKindFilter.value,
      digitDoorStageFilter: digitDoorStageFilter.value,
      protocolFeature: protocolFeature.value,
      protocolRoleFilter: protocolRoleFilter.value,
      protocolOperationFilter: protocolOperationFilter.value,
      sortMode: sortMode.value,
      page: page.value,
      pageSize: pageSize.value,
      selectedId: selectedId.value,
      expandedFacetRows: expandedFacetRows.value,
    }))
  } catch (error) {
    console.warn('Failed to persist Fanxiu wiki object page config:', error)
  }
}

const pageCount = computed(() => {
  if (activeTab.value === 'activity' && activityViewMode.value !== 'list') return 1
  return Math.max(1, Math.ceil(Math.max(total.value, 0) / Math.max(pageSize.value, 1)))
})

const activeSearchHistory = computed(() => searchHistory.value[activeTab.value] ?? [])

const visibleSearchHistory = computed(() => {
  const needle = normalizeSearchQuery(query.value)
  const list = activeSearchHistory.value
  return needle ? list.filter(item => item.includes(needle)) : list
})

type FacetFilterMap = Record<string, string>
type FacetCountOption = { value: string; count: number }

function getFacetCandidateIds(index: FanxiuFacetIndex | null, filters: FacetFilterMap, excludedRow: string) {
  if (!index) return null
  let candidate: Set<string> | null = null
  for (const [rowKey, value] of Object.entries(filters)) {
    if (!value || rowKey === excludedRow) continue
    const ids = index.rows?.[rowKey]?.[value] ?? []
    const idSet = new Set(ids.map(String))
    if (candidate === null) {
      candidate = idSet
      continue
    }
    candidate = new Set([...candidate].filter(id => idSet.has(id)))
  }
  return candidate ?? new Set((index.object_ids ?? []).map(String))
}

function getFacetOptionCount(index: FanxiuFacetIndex | null, rowKey: string, value: string, filters: FacetFilterMap, fallback: number) {
  const candidate = getFacetCandidateIds(index, filters, rowKey)
  if (!candidate) return fallback
  const optionIds = index?.rows?.[rowKey]?.[value] ?? []
  let count = 0
  for (const id of optionIds) {
    if (candidate.has(String(id))) count += 1
  }
  return count
}

function withDynamicFacetCounts<T extends FacetCountOption>(
  options: T[],
  index: FanxiuFacetIndex | null,
  rowKey: string,
  filters: FacetFilterMap,
) {
  return options.map(option => ({
    ...option,
    count: getFacetOptionCount(index, rowKey, option.value, filters, option.count),
  }))
}

const gongfaFacetFilters = computed<FacetFilterMap>(() => ({
  quality_grade_name: gongfaQualityGradeFilter.value,
  quality_family_name: gongfaQualityFamilyFilter.value,
  skill_type_name: gongfaSkillTypeFilter.value,
}))

const itemFacetFilters = computed<FacetFilterMap>(() => ({
  quality_name: itemQualityFilter.value,
  type_key: itemTypeFilter.value,
  sub_type_key: itemSubTypeFilter.value,
  icon_quality: itemIconQualityFilter.value,
  icon_name: itemIconNameFilter.value,
  small_icon_quality: itemSmallIconQualityFilter.value,
  small_icon_name: itemSmallIconNameFilter.value,
}))

const activityFacetFilters = computed<FacetFilterMap>(() => ({
  kind_key: activityKindFilter.value,
  time_kind: activityTimeFilter.value,
  activity_type: activityTypeFilter.value,
}))

const shouldLoadGongfaFacetIndex = computed(() => Boolean(
  normalizeSearchQuery(query.value)
  || gongfaQualityGradeFilter.value
  || gongfaQualityFamilyFilter.value
  || gongfaSkillTypeFilter.value
))

const shouldLoadItemFacetIndex = computed(() => Boolean(
  normalizeSearchQuery(query.value)
  || itemQualityFilter.value
  || itemTypeFilter.value
  || itemSubTypeFilter.value
  || itemIconQualityFilter.value
  || itemIconNameFilter.value
  || itemSmallIconQualityFilter.value
  || itemSmallIconNameFilter.value
))

const shouldLoadActivityFacetIndex = computed(() => Boolean(
  normalizeSearchQuery(query.value)
  || activityKindFilter.value
  || activityTimeFilter.value
  || activityTypeFilter.value
  || activityServerScope.value,
))

const selectedListItem = computed(() => {
  if (activeTab.value === 'item') {
    return itemItems.value.find(item => String(item.id) === selectedId.value) ?? null
  }
  if (activeTab.value === 'activity') {
    return activityDisplayItems.value.find(item => String(item.id) === selectedId.value) ?? null
  }
  return gongfaItems.value.find(item => String(item.id) === selectedId.value) ?? null
})

const activityBaseDisplayItems = computed(() => dedupeActivitySearchItems(activityItems.value))

const activityBaseItemsById = computed(() => {
  const map = new Map<string, FanxiuActivitySearchItem>()
  for (const item of activityBaseDisplayItems.value) {
    map.set(String(item.id), item)
  }
  return map
})

function buildWorldlineSyntheticActivityItem(row: FanxiuWorldlineActivityItem): FanxiuActivitySearchItem {
  const activityId = String(row.activityId ?? row.id ?? row.key)
  return {
    id: activityId,
    name: getWorldlineActivityDisplayName(row, String(row.name || activityId)),
    activity_type: row.activityType,
    kind_names: ['运行日程'],
    time_kind_name: '服务端日程',
    source_table: 'SM_WorldLineActivitySync',
    description_preview: '',
    reward_preview: '',
  }
}

function getWorldlineActivityServerCount(row: FanxiuWorldlineActivityItem) {
  const explicitCount = Number(row.serverCount ?? 0)
  if (Number.isFinite(explicitCount) && explicitCount > 0) return explicitCount
  if (Array.isArray(row.serverIds) && row.serverIds.length > 0) return row.serverIds.length
  const encodedCount = inferWorldlineActivityServerCountFromId(row)
  if (encodedCount > 0) return encodedCount
  const name = String(row.name || '')
  if (/预赛|服内|本服|常规/.test(name)) return 1
  return 0
}

function inferWorldlineActivityServerCountFromId(row: FanxiuWorldlineActivityItem) {
  const activityId = String(row.activityId ?? row.id ?? '').replace(/\D/g, '')
  if (!activityId || activityId.length < 7) return 0
  const candidates = [16, 8, 4, 2, 1]
  for (const count of candidates) {
    if (activityId.startsWith(String(count)) && activityId.length > String(count).length + 4) {
      return count
    }
  }
  return 0
}

function cleanWorldlineActivityName(value: unknown) {
  return String(value ?? '')
    .replace(/\s*跨服\s*/g, '')
    .replace(/[（(]\s*预赛\s*[）)]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

function getWorldlineActivityDisplayName(row: FanxiuWorldlineActivityItem, fallbackName?: string) {
  const baseName = cleanWorldlineActivityName(row.name || fallbackName || row.activityId || row.id || row.key)
  const serverCount = getWorldlineActivityServerCount(row)
  if (!serverCount) return baseName
  return `${baseName}[${serverCount}]`
}

function getWorldlineActivityDisplayItem(row: FanxiuWorldlineActivityItem) {
  const activityId = String(row.activityId ?? '').trim()
  const runtimeId = String(row.id ?? '').trim()
  const item = activityBaseItemsById.value.get(activityId)
    ?? activityBaseItemsById.value.get(runtimeId)
    ?? buildWorldlineSyntheticActivityItem(row)
  return {
    ...item,
    name: getWorldlineActivityDisplayName(row, item.name),
  }
}

const hasActivityListFilter = computed(() => Boolean(
  normalizeSearchQuery(query.value)
  || activityKindFilter.value
  || activityTimeFilter.value
  || activityTypeFilter.value
))

function getActivityWorldlineRows(activity: FanxiuActivitySearchItem | FanxiuActivityCard | null | undefined) {
  const activityId = String(activity?.id ?? '').trim()
  if (!activityId) return []
  return (activityWorldlineSchedule.value?.items ?? []).filter(row => {
    return String(row.activityId ?? '').trim() === activityId || String(row.id ?? '').trim() === activityId
  })
}

const activityUsesRuntimeSchedule = computed(() => (
  activityViewMode.value === 'period' && Boolean(activityWorldlineSchedule.value?.available)
))

function formatWorldlineActivityRange(row: FanxiuWorldlineActivityItem) {
  const start = String(row.startTimeText || '').trim()
  const end = String(row.endTimeText || '').trim()
  if (start && end) return `${start} - ${end}`
  return start || end || ''
}

function getWorldlineActivityMeta(row: FanxiuWorldlineActivityItem) {
  return [
    row.prepareEndTimeText ? `准备 ${row.prepareEndTimeText}` : '',
    row.closePanelTimeText ? `关闭 ${row.closePanelTimeText}` : '',
    row.scheduleId ? `schedule ${row.scheduleId}` : '',
    getWorldlineActivityServerCount(row) ? `${getWorldlineActivityServerCount(row)}服` : '',
  ].filter(Boolean).join(' · ')
}

function getActivityDocumentNote(activityId: string | number | null | undefined) {
  const id = String(activityId ?? '').trim()
  return id ? activityDocumentNotes.value[id] : undefined
}

function getNoteCustomFieldValue(note: NoteNode | null | undefined, fieldName: string) {
  const fields = note?.custom_fields
  if (!Array.isArray(fields)) return ''
  for (const item of fields) {
    if (!Array.isArray(item) || String(item[0] ?? '') !== fieldName) continue
    return String(item[2] ?? item[1] ?? '').trim()
  }
  return ''
}

function getActivityDocumentTimeMs(item: FanxiuActivitySearchItem) {
  const parsedHints = buildParsedActivityHints(item)
  const range = pickActivityScheduleRange(parsedHints)
  if (range?.startHint.ms) return range.startHint.ms
  const note = getActivityDocumentNote(item.id)
  return Number(note?.start_at || note?.updated_at || 0)
}

const activityDocumentItems = computed(() => activityBaseDisplayItems.value
  .filter(item => Boolean(getActivityDocumentNote(item.id)))
  .sort((left, right) => {
    const timeDelta = getActivityDocumentTimeMs(right) - getActivityDocumentTimeMs(left)
    if (timeDelta) return timeDelta
    const leftNote = getActivityDocumentNote(left.id)
    const rightNote = getActivityDocumentNote(right.id)
    return Number(rightNote?.updated_at || 0) - Number(leftNote?.updated_at || 0)
      || String(left.name || '').localeCompare(String(right.name || ''))
  }))

function isActivityTemplateSearchItem(item: FanxiuActivitySearchItem | FanxiuActivityCard | null | undefined) {
  const scheduleHints = getTimelineHints(item).filter(hint => [
    'Activity.prepareTime',
    'Activity.startTime',
    'Activity.endTime',
    'Activity.rewardTime',
    'Activity.closePanelTime',
  ].includes(String(hint.source || '')) || hint.kind === 'activity_start')
  if (!scheduleHints.length) return false
  return scheduleHints.every(hint => {
    const kind = String(hint.kind || '')
    const confidence = String(hint.confidence || '').toLowerCase()
    const hasConcreteDate = Boolean(String(hint.date || '').trim())
    return kind === 'relative_schedule' && confidence !== 'high' && !hasConcreteDate
  })
}

const activityReverseRuntimeItems = computed(() => activityBaseDisplayItems.value
  .filter(item => !isActivityTemplateSearchItem(item)))

const activityRuntimeScheduleItems = computed(() => {
  const seen = new Set<string>()
  const rows: FanxiuActivitySearchItem[] = []
  for (const entry of activityWorldlineScheduledEntries.value) {
    const id = String(entry.item?.id ?? '').trim()
    if (!id || seen.has(id)) continue
    seen.add(id)
    rows.push(entry.item)
  }
  return rows
})

const activityDisplayItems = computed(() => {
  if (activityViewMode.value === 'document') return activityDocumentItems.value
  if (activityViewMode.value === 'period') {
    return dedupeActivitySearchItems([
      ...activityReverseRuntimeItems.value,
      ...activityRuntimeScheduleItems.value,
    ])
  }
  return activityBaseDisplayItems.value
})

const displayTotal = computed(() => {
  if (activeTab.value === 'activity' && activityViewMode.value === 'document') return activityDocumentItems.value.length
  if (activeTab.value === 'activity' && activityViewMode.value === 'period') return activityDisplayItems.value.length
  return total.value
})

const resultCountUnit = computed(() => {
  if (activeTab.value === 'player_profile') return '条面板'
  return '个对象'
})

function dedupeActivitySearchItems(items: FanxiuActivitySearchItem[]) {
  const seen = new Set<string>()
  const rows: FanxiuActivitySearchItem[] = []
  for (const item of items) {
    const id = String(item?.id ?? '').trim()
    if (!id || seen.has(id)) continue
    seen.add(id)
    rows.push(item)
  }
  return rows
}

function parseActivityDateFromHint(hint: FanxiuTimelineHint | null | undefined) {
  const raw = String(hint?.date || '').trim()
  if (!raw) return { dateText: '', dateValue: '' }
  const compact = raw.replace(/\//g, '-')
  const withYear = compact.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/)
  if (withYear) {
    const year = String(withYear[1]).padStart(4, '0')
    const month = String(withYear[2]).padStart(2, '0')
    const day = String(withYear[3]).padStart(2, '0')
    return { dateText: compact, dateValue: `${year}-${month}-${day}` }
  }
  const onlyMonthDay = compact.match(/^(\d{1,2})-(\d{1,2})$/)
  if (onlyMonthDay) {
    const year = String(new Date().getFullYear())
    const month = String(onlyMonthDay[1]).padStart(2, '0')
    const day = String(onlyMonthDay[2]).padStart(2, '0')
    return { dateText: compact, dateValue: `${year}-${month}-${day}` }
  }
  const fallback = new Date(`${compact}T00:00:00`)
  if (Number.isNaN(fallback.getTime())) {
    return { dateText: compact, dateValue: '' }
  }
  const value = getLocalDateKey(fallback)
  return { dateText: compact, dateValue: value }
}

function parseActivityTimeMinutes(value: unknown) {
  const text = String(value ?? '').trim()
  const match = text.match(/^(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?/)
  if (!match) return null
  const hour = Number(match[1])
  const minute = Number(match[2])
  const second = Number(match[3] ?? 0)
  if (!Number.isFinite(hour) || !Number.isFinite(minute) || !Number.isFinite(second)) return null
  return Math.max(0, Math.min(24 * 60, hour * 60 + minute + second / 60))
}

function parseCalendarKey(dateValue: string) {
  const match = dateValue.match(/^(\d{4})-(\d{2})-(\d{2})$/)
  if (!match) return null
  return {
    year: Number(match[1]),
    month: Number(match[2]),
    day: Number(match[3]),
    date: `${match[1]}-${match[2]}-${match[3]}`,
  }
}

function makeLocalDate(dateValue: string) {
  const parsed = parseCalendarKey(dateValue)
  if (!parsed) return null
  return new Date(parsed.year, parsed.month - 1, parsed.day)
}

function makeActivityDateTimeMs(dateValue: string, timeText: string, fallbackToEndOfDay = false) {
  const date = makeLocalDate(dateValue)
  if (!date) return null
  const minutes = parseActivityTimeMinutes(timeText)
  if (minutes === null) return date.getTime() + (fallbackToEndOfDay ? 24 * 60 * 60 * 1000 : 0)
  return date.getTime() + minutes * 60 * 1000
}

function formatActivityDateSlash(dateValue: string | null | undefined) {
  const parsed = parseCalendarKey(String(dateValue || ''))
  if (!parsed) return String(dateValue || '')
  return `${parsed.year}/${parsed.month}/${parsed.day}`
}

function formatActivityMonthDaySlash(dateValue: string | null | undefined) {
  const parsed = parseCalendarKey(String(dateValue || ''))
  if (!parsed) return String(dateValue || '')
  return `${parsed.month}/${parsed.day}`
}

function getLocalDateKey(date = new Date()) {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function getLocalDateTimeParts(ms: number) {
  const date = new Date(ms)
  if (!Number.isFinite(date.getTime())) return null
  const dateValue = getLocalDateKey(date)
  const timeText = [
    String(date.getHours()).padStart(2, '0'),
    String(date.getMinutes()).padStart(2, '0'),
    String(date.getSeconds()).padStart(2, '0'),
  ].join(':')
  return {
    dateText: dateValue,
    dateValue,
    timeText,
  }
}

function formatCompactClockTime(value: string | null | undefined) {
  const text = String(value || '').trim()
  return text.replace(/^(\d{1,2}:\d{2}):00$/, '$1')
}

function normalizeWorldlineMs(value: unknown) {
  const ms = Number(value)
  return Number.isFinite(ms) && ms > 0 ? ms : null
}

function getActivityPeriodDayWidth(scroller: HTMLElement, dayCount: number) {
  const dayCell = scroller.querySelector<HTMLElement>('.activity-period-day')
  if (dayCell) {
    const width = dayCell.getBoundingClientRect().width
    if (width > 0) return width
  }
  return scroller.scrollWidth / Math.max(1, dayCount)
}

function scrollActivityPeriodToInitialRange() {
  if (activeTab.value !== 'activity' || activityViewMode.value !== 'period') return
  const scroller = activityPeriodScrollRef.value
  if (!scroller) return
  const todayIndex = activityPeriodDays.value.findIndex(day => day.isToday)
  if (todayIndex < 0) return
  const dayCount = Math.max(1, activityPeriodDays.value.length)
  const dayWidth = getActivityPeriodDayWidth(scroller, dayCount)
  const leadDays = Math.max(0, Math.min(ACTIVITY_PERIOD_INITIAL_LEAD_DAYS, todayIndex))
  const targetIndex = todayIndex - leadDays
  const targetDay = scroller.querySelector<HTMLElement>(`.activity-period-day:nth-child(${targetIndex + 1})`)
  const targetLeft = targetDay ? targetDay.offsetLeft : targetIndex * dayWidth
  const maxLeft = Math.max(0, scroller.scrollWidth - scroller.clientWidth)
  scroller.scrollLeft = Math.min(maxLeft, Math.max(0, targetLeft))
  activityPeriodInitialScrollDone.value = Math.abs(scroller.scrollLeft - Math.min(maxLeft, Math.max(0, targetLeft))) <= 2
}

function scheduleActivityPeriodInitialScroll(force = false, attempt = 0) {
  if (force) {
    activityPeriodInitialScrollDone.value = false
  } else if (activityPeriodInitialScrollDone.value) {
    return
  }
  if (activityPeriodScrollTimer !== null && typeof window !== 'undefined') {
    window.clearTimeout(activityPeriodScrollTimer)
    activityPeriodScrollTimer = null
  }
  void nextTick(() => {
    if (typeof window === 'undefined') {
      scrollActivityPeriodToInitialRange()
      return
    }
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        scrollActivityPeriodToInitialRange()
        if (!activityPeriodInitialScrollDone.value && attempt < 8) {
          activityPeriodScrollTimer = window.setTimeout(() => {
            scheduleActivityPeriodInitialScroll(false, attempt + 1)
          }, 60)
        }
      })
    })
  })
}

function setActivityPeriodScrollRef(element: Element | null) {
  activityPeriodScrollRef.value = element instanceof HTMLElement ? element : null
  if (activityPeriodScrollRef.value) {
    scheduleActivityPeriodInitialScroll()
  }
}

function calculateActivityPeriodPaneBounds() {
  if (typeof window === 'undefined') {
    return {
      adaptiveHeight: 520,
      maxHeight: 720,
    }
  }
  const viewportHeight = window.innerHeight
  const isNarrow = window.innerWidth < 960
  const reservedHeight = isNarrow ? 210 : 180
  const availableHeight = Math.max(520, viewportHeight - reservedHeight)
  const minDetailHeight = isNarrow ? 360 : 420
  const maxHeight = Math.max(300, availableHeight - minDetailHeight)
  const adaptiveHeight = Math.min(
    maxHeight,
    Math.max(isNarrow ? 320 : 380, Math.floor(availableHeight * 0.58)),
  )
  return { adaptiveHeight, maxHeight }
}

const activityPeriodPaneHeight = ref(520)
const isActivityPeriodPaneResizing = ref(false)
const isActivityPeriodPaneManual = ref(false)
let activityPeriodResizeStartY = 0
let activityPeriodResizeStartHeight = 0
let activityPeriodResizePendingHeight: number | null = null
let activityPeriodResizeFrameId: number | null = null

function canUseActivityPeriodStorage() {
  return typeof window !== 'undefined' && typeof window.localStorage !== 'undefined'
}

function clampActivityPeriodPaneHeight(value: number) {
  const bounds = calculateActivityPeriodPaneBounds()
  return Math.max(260, Math.min(bounds.maxHeight, Math.round(value)))
}

function persistActivityPeriodPaneHeight(value: number | null) {
  if (!canUseActivityPeriodStorage()) return
  if (value === null) {
    window.localStorage.removeItem(ACTIVITY_PERIOD_PANE_HEIGHT_STORAGE_KEY)
    return
  }
  window.localStorage.setItem(ACTIVITY_PERIOD_PANE_HEIGHT_STORAGE_KEY, String(Math.round(value)))
}

function applyActivityPeriodPaneDomHeight(height: number) {
  const normalizedHeight = clampActivityPeriodPaneHeight(height)
  activityWorkspaceRef.value?.style.setProperty('--activity-period-pane-height', `${normalizedHeight}px`)
  if (activityPeriodListRef.value) {
    activityPeriodListRef.value.style.height = `${normalizedHeight}px`
  }
  return normalizedHeight
}

function cancelActivityPeriodResizeFrame() {
  if (activityPeriodResizeFrameId === null || typeof window === 'undefined') return
  window.cancelAnimationFrame(activityPeriodResizeFrameId)
  activityPeriodResizeFrameId = null
}

function scheduleActivityPeriodPaneDomHeight(height: number) {
  activityPeriodResizePendingHeight = height
  if (typeof window === 'undefined') {
    activityPeriodPaneHeight.value = applyActivityPeriodPaneDomHeight(height)
    activityPeriodResizePendingHeight = null
    return
  }
  if (activityPeriodResizeFrameId !== null) return
  activityPeriodResizeFrameId = window.requestAnimationFrame(() => {
    activityPeriodResizeFrameId = null
    if (activityPeriodResizePendingHeight === null) return
    applyActivityPeriodPaneDomHeight(activityPeriodResizePendingHeight)
  })
}

function restoreActivityPeriodPaneHeight() {
  if (!canUseActivityPeriodStorage()) return false
  const rawHeight = window.localStorage.getItem(ACTIVITY_PERIOD_PANE_HEIGHT_STORAGE_KEY)
  if (!rawHeight) return false
  const parsedHeight = Number(rawHeight)
  if (!Number.isFinite(parsedHeight)) {
    window.localStorage.removeItem(ACTIVITY_PERIOD_PANE_HEIGHT_STORAGE_KEY)
    return false
  }
  activityPeriodPaneHeight.value = clampActivityPeriodPaneHeight(parsedHeight)
  isActivityPeriodPaneManual.value = true
  void nextTick(() => applyActivityPeriodPaneDomHeight(activityPeriodPaneHeight.value))
  return true
}

function updateActivityPeriodPaneHeight() {
  cancelActivityPeriodResizeFrame()
  activityPeriodResizePendingHeight = null

  if (isActivityPeriodPaneManual.value) {
    activityPeriodPaneHeight.value = clampActivityPeriodPaneHeight(activityPeriodPaneHeight.value)
    persistActivityPeriodPaneHeight(activityPeriodPaneHeight.value)
  } else {
    activityPeriodPaneHeight.value = clampActivityPeriodPaneHeight(
      calculateActivityPeriodPaneBounds().adaptiveHeight,
    )
  }
  void nextTick(() => applyActivityPeriodPaneDomHeight(activityPeriodPaneHeight.value))
}

function stopActivityPeriodPaneResizing() {
  if (!isActivityPeriodPaneResizing.value) return
  cancelActivityPeriodResizeFrame()
  if (activityPeriodResizePendingHeight !== null) {
    activityPeriodPaneHeight.value = applyActivityPeriodPaneDomHeight(activityPeriodResizePendingHeight)
  } else {
    activityPeriodPaneHeight.value = clampActivityPeriodPaneHeight(activityPeriodPaneHeight.value)
  }
  activityPeriodResizePendingHeight = null
  isActivityPeriodPaneResizing.value = false
  persistActivityPeriodPaneHeight(activityPeriodPaneHeight.value)
  window.removeEventListener('mousemove', handleActivityPeriodPaneResizing)
  window.removeEventListener('mouseup', stopActivityPeriodPaneResizing)
  document.body.style.userSelect = ''
}

function handleActivityPeriodPaneResizing(event: MouseEvent) {
  if (!isActivityPeriodPaneResizing.value) return
  scheduleActivityPeriodPaneDomHeight(
    activityPeriodResizeStartHeight + event.clientY - activityPeriodResizeStartY,
  )
}

function startActivityPeriodPaneResizing(event: MouseEvent) {
  event.preventDefault()
  isActivityPeriodPaneResizing.value = true
  isActivityPeriodPaneManual.value = true
  activityPeriodResizeStartY = event.clientY
  activityPeriodResizeStartHeight = activityPeriodPaneHeight.value
  window.addEventListener('mousemove', handleActivityPeriodPaneResizing)
  window.addEventListener('mouseup', stopActivityPeriodPaneResizing)
  document.body.style.userSelect = 'none'
}

const activityPeriodListPaneStyle = computed(() => (
  activeTab.value === 'activity' && activityViewMode.value === 'period'
    ? { height: `${activityPeriodPaneHeight.value}px` }
    : undefined
))

const activityWorkspaceStyle = computed(() => (
  activeTab.value === 'activity' && activityViewMode.value === 'period'
    ? { '--activity-period-pane-height': `${activityPeriodPaneHeight.value}px` }
    : undefined
))

type ParsedActivityHint = {
  hint: FanxiuTimelineHint
  parsed: ReturnType<typeof parseActivityDateFromHint>
  key: string
  ms: number
}

type ParsedActivityRelativeTime = {
  day: number
  timeText: string
}

function parseActivityRelativeTime(value: unknown): ParsedActivityRelativeTime | null {
  const text = String(value ?? '').trim()
  const match = text.match(/^ARIT\|(\d+)_(\d{1,2})\s+(\d{1,2})\s+(\d{1,2})$/i)
  if (!match) return null
  const day = Number(match[1])
  const hour = Number(match[2])
  const minute = Number(match[3])
  const second = Number(match[4])
  if (!Number.isFinite(day) || day <= 0) return null
  if (hour < 0 || hour > 23 || minute < 0 || minute > 59 || second < 0 || second > 59) return null
  return {
    day,
    timeText: `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}:${String(second).padStart(2, '0')}`,
  }
}

function getActivityRelativeBaseDate(hints: FanxiuTimelineHint[]) {
  const relativeDays = hints
    .map(hint => parseActivityRelativeTime(hint.evidence) ?? parseActivityRelativeTime(hint.time_code))
    .filter((item): item is ParsedActivityRelativeTime => Boolean(item))
    .map(item => item.day)
  const today = makeLocalDate(getLocalDateKey()) ?? new Date()
  if (!relativeDays.length) return today
  const activeDay = relativeDays.includes(2) ? 2 : Math.min(...relativeDays)
  return new Date(today.getTime() - (activeDay - 1) * 24 * 60 * 60 * 1000)
}

function parseActivityRelativeDateFromHint(hint: FanxiuTimelineHint, baseDate: Date) {
  const relative = parseActivityRelativeTime(hint.evidence) ?? parseActivityRelativeTime(hint.time_code)
  if (!relative) return null
  const date = new Date(baseDate.getTime() + (relative.day - 1) * 24 * 60 * 60 * 1000)
  const dateValue = getLocalDateKey(date)
  return {
    parsed: { dateText: dateValue, dateValue },
    timeText: relative.timeText,
    ms: makeActivityDateTimeMs(dateValue, relative.timeText) ?? date.getTime(),
  }
}

function isActivityStartHint(hint: FanxiuTimelineHint) {
  return hint.source === 'Activity.startTime' || hint.kind === 'activity_start'
}

function isActivityEndHint(hint: FanxiuTimelineHint) {
  return hint.source === 'Activity.endTime'
}

function getActivityPeriodStageKind(hint: FanxiuTimelineHint): ActivityPeriodStageKind | null {
  if (hint.source === 'Activity.prepareTime') return 'prepare'
  if (isActivityStartHint(hint)) return 'active'
  if (isActivityEndHint(hint)) return 'active'
  if (hint.source === 'Activity.rewardTime') return 'reward'
  if (hint.source === 'Activity.closePanelTime') return 'close'
  return null
}

function buildParsedActivityHints(item: FanxiuActivitySearchItem) {
  const hints = getTimelineHints(item)
  const relativeBaseDate = getActivityRelativeBaseDate(hints)
  return hints
    .map(hint => {
      const parsed = parseActivityDateFromHint(hint)
      if (parsed.dateValue) {
        const ms = makeActivityDateTimeMs(parsed.dateValue, String(hint.time || ''))
        return {
          hint,
          parsed,
          key: parsed.dateValue,
          ms: ms ?? 0,
        }
      }
      const relative = parseActivityRelativeDateFromHint(hint, relativeBaseDate)
      if (relative) {
        const normalizedHint = { ...hint, time: relative.timeText }
        return {
          hint: normalizedHint,
          parsed: relative.parsed,
          key: relative.parsed.dateValue,
          ms: relative.ms,
        }
      }
      return {
        hint,
        parsed,
        key: parsed.dateValue,
        ms: 0,
      }
    })
    .filter((row): row is ParsedActivityHint => Boolean(row.key))
    .sort((left, right) => left.ms - right.ms || left.key.localeCompare(right.key))
}

function buildActivityPeriodStagePoints(hints: ParsedActivityHint[]) {
  const sourceOrder = [
    'Activity.prepareTime',
    'Activity.startTime',
    'Activity.endTime',
    'Activity.rewardTime',
    'Activity.closePanelTime',
  ]
  const rows: ActivityPeriodStagePoint[] = []
  for (const source of sourceOrder) {
    const row = hints.find(item => item.hint.source === source || (source === 'Activity.startTime' && isActivityStartHint(item.hint)))
    if (!row) continue
    const kind = getActivityPeriodStageKind(row.hint)
    if (!kind) continue
    rows.push({
      kind,
      source,
      label: row.hint.label || row.hint.source || '',
      ms: row.ms,
      dateValue: row.parsed.dateValue,
      timeText: String(row.hint.time || '').trim(),
    })
  }
  return rows.sort((left, right) => left.ms - right.ms)
}

function pickActivityScheduleRange(hints: ParsedActivityHint[]) {
  if (!hints.length) return null
  const startHint = hints.find(row => isActivityStartHint(row.hint)) ?? hints[0]
  const endCandidates = hints.filter(row => isActivityEndHint(row.hint))
  let endHint = endCandidates.length ? endCandidates[endCandidates.length - 1] : hints[hints.length - 1]
  if (endHint.ms < startHint.ms) {
    endHint = startHint
  }
  return { startHint, endHint }
}

function getActivityScheduleDedupeKey(entry: ActivityScheduleEntry) {
  const stageKey = entry.periodStagePoints
    .map(point => `${point.source}:${point.ms}`)
    .join('|')
  return [
    String(entry.item.name || '').trim(),
    entry.startMs,
    entry.endMs,
    entry.periodStartMs,
    entry.periodEndMs,
    stageKey,
  ].join('::')
}

function dedupeActivityScheduleEntries(entries: ActivityScheduleEntry[]) {
  const seen = new Set<string>()
  const rows: ActivityScheduleEntry[] = []
  for (const entry of entries) {
    const key = getActivityScheduleDedupeKey(entry)
    if (seen.has(key)) continue
    seen.add(key)
    rows.push(entry)
  }
  return rows
}

const activityScheduledEntries = computed<ActivityScheduleEntry[]>(() => {
  const rows: ActivityScheduleEntry[] = []
  for (const item of activityBaseDisplayItems.value) {
    const parsedHints = buildParsedActivityHints(item)
    const range = pickActivityScheduleRange(parsedHints)
    if (!range) continue
    const periodStagePoints = buildActivityPeriodStagePoints(parsedHints)
    const start = range.startHint.parsed
    const end = range.endHint.parsed
    const monthKey = start.dateValue.slice(0, 7)
    const [year, month] = monthKey.split('-')
    const startTimeText = String(range.startHint.hint.time || '').trim()
    const endTimeText = String(range.endHint.hint.time || '').trim()
    const startMs = makeActivityDateTimeMs(start.dateValue, startTimeText) ?? range.startHint.ms
    const endMs = Math.max(startMs, makeActivityDateTimeMs(end.dateValue, endTimeText, true) ?? range.endHint.ms)
    const stageTimes = periodStagePoints.map(point => point.ms).filter(ms => Number.isFinite(ms))
    const periodStartMs = Math.min(startMs, ...stageTimes)
    const periodEndMs = Math.max(endMs, ...stageTimes)
    rows.push({
      id: String(item.id),
      selectId: String(item.id),
      item,
      dateText: start.dateText || start.dateValue,
      dateValue: start.dateValue,
      endDateText: end.dateText || end.dateValue,
      endDateValue: end.dateValue,
      dateLabel: `${year}-${month}`,
      timeText: startTimeText,
      endTimeText,
      startMs,
      endMs,
      monthKey,
      monthLabel: `${year}年${Number(month)}月`,
      periodStartMs,
      periodEndMs,
      periodStagePoints,
    })
  }
  const sortedRows = rows.sort((left, right) => {
    if (left.startMs === right.startMs) {
      return left.timeText.localeCompare(right.timeText) || left.item.name.localeCompare(right.item.name)
    }
    return left.startMs - right.startMs
  })
  return sortedRows
})

function buildWorldlineStagePoint(
  row: FanxiuWorldlineActivityItem,
  field: keyof FanxiuWorldlineActivityItem,
  source: string,
  kind: ActivityPeriodStageKind,
  label: string,
) {
  const ms = normalizeWorldlineMs(row[field])
  const parts = ms === null ? null : getLocalDateTimeParts(ms)
  return ms !== null && parts ? {
    kind,
    source,
    label,
    ms,
    dateValue: parts.dateValue,
    timeText: parts.timeText,
  } satisfies ActivityPeriodStagePoint : null
}

const activityWorldlineScheduledEntries = computed<ActivityScheduleEntry[]>(() => {
  const rows: ActivityScheduleEntry[] = []
  const seen = new Set<string>()
  for (const row of activityWorldlineSchedule.value?.items ?? []) {
    const startMs = normalizeWorldlineMs(row.startTime)
    const endMs = normalizeWorldlineMs(row.endTime)
    if (startMs === null || endMs === null) continue
    const start = getLocalDateTimeParts(startMs)
    const end = getLocalDateTimeParts(endMs)
    if (!start || !end) continue
    const activityId = String(row.activityId ?? '').trim()
    const runtimeId = String(row.id ?? '').trim()
    if (
      hasActivityListFilter.value
      && !activityBaseItemsById.value.has(activityId)
      && !activityBaseItemsById.value.has(runtimeId)
    ) {
      continue
    }
    const item = getWorldlineActivityDisplayItem(row)
    const detailId = String(item.id ?? row.activityId ?? row.id ?? '').trim()
    const key = [
      String(row.activityId ?? row.id ?? row.name),
      startMs,
      endMs,
      row.scheduleId ?? '',
      row.loopDay ?? '',
    ].join('::')
    if (seen.has(key)) continue
    seen.add(key)
    const periodStagePoints = [
      buildWorldlineStagePoint(row, 'prepareEndTime', 'Activity.prepareTime', 'prepare', '准备'),
      buildWorldlineStagePoint(row, 'startTime', 'Activity.startTime', 'active', '开始'),
      buildWorldlineStagePoint(row, 'endTime', 'Activity.endTime', 'active', '结束'),
      buildWorldlineStagePoint(row, 'closePanelTime', 'Activity.closePanelTime', 'close', '关闭面板'),
    ].filter((point): point is ActivityPeriodStagePoint => Boolean(point))
    const stageTimes = periodStagePoints.map(point => point.ms).filter(ms => Number.isFinite(ms))
    const periodStartMs = Math.min(startMs, ...stageTimes)
    const periodEndMs = Math.max(endMs, ...stageTimes)
    rows.push({
      id: `worldline:${key}`,
      selectId: detailId,
      item: { ...item, name: getWorldlineActivityDisplayName(row, item.name || row.activityId) },
      dateText: start.dateText,
      dateValue: start.dateValue,
      endDateText: end.dateText,
      endDateValue: end.dateValue,
      dateLabel: start.dateValue.slice(0, 7),
      timeText: start.timeText,
      endTimeText: end.timeText,
      startMs,
      endMs: Math.max(startMs, endMs),
      monthKey: start.dateValue.slice(0, 7),
      monthLabel: `${start.dateValue.slice(0, 4)}年${Number(start.dateValue.slice(5, 7))}月`,
      periodStartMs,
      periodEndMs,
      periodStagePoints,
      runtime: row,
    })
  }
  return rows.sort((left, right) => left.startMs - right.startMs || left.item.name.localeCompare(right.item.name))
})

function isActivityEntryOverDays(entry: ActivityScheduleEntry, days: number) {
  return entry.endMs - entry.startMs > days * 24 * 60 * 60 * 1000
}

function isActivityTemplateScheduleEntry(entry: ActivityScheduleEntry) {
  return !entry.runtime && isActivityTemplateSearchItem(entry.item)
}

const activityVisibleScheduledEntries = computed(() => {
  let entries = [
    ...activityScheduledEntries.value.filter(entry => !isActivityTemplateScheduleEntry(entry)),
    ...(activityUsesRuntimeSchedule.value ? activityWorldlineScheduledEntries.value : []),
  ]
  if (activityHideOver30Days.value) {
    entries = entries.filter(entry => !isActivityEntryOverDays(entry, 30))
  }
  return dedupeActivityScheduleEntries(entries)
})

const activityPeriodCenterKey = computed(() => getLocalDateKey())

const activityPeriodTitle = computed(() => {
  const parsed = parseCalendarKey(activityPeriodCenterKey.value)
  if (!parsed) return activityPeriodCenterKey.value
  return `今日 ${parsed.year}年${parsed.month}月${parsed.day}日`
})

const activityPeriodDays = computed<ActivityPeriodDay[]>(() => {
  const todayKey = activityPeriodCenterKey.value
  const center = makeLocalDate(todayKey)
  if (!center) return []
  const days: ActivityPeriodDay[] = []
  for (let offset = -ACTIVITY_PERIOD_SIDE_DAYS; offset <= ACTIVITY_PERIOD_SIDE_DAYS; offset++) {
    const date = new Date(center.getTime() + offset * 86400000)
    const key = getLocalDateKey(date)
    const weekdayIndex = (date.getDay() + 6) % 7
    days.push({
      key,
      dayLabel: formatActivityMonthDaySlash(key),
      weekdayLabel: ACTIVITY_CALENDAR_WEEKDAY_LABELS[weekdayIndex] ?? '',
      isToday: key === todayKey,
    })
  }
  return days
})

function getActivityPeriodStagePoint(entry: ActivityScheduleEntry, source: string) {
  return entry.periodStagePoints.find(point => point.source === source) ?? null
}

function buildFallbackActivityPeriodStagePoint(
  entry: ActivityScheduleEntry,
  source: string,
  kind: ActivityPeriodStageKind,
  label: string,
  ms: number,
  dateValue: string,
  timeText: string,
): ActivityPeriodStagePoint {
  return { source, kind, label, ms, dateValue, timeText }
}

function buildActivityPeriodSegments(entry: ActivityScheduleEntry, blockStartMs: number, blockEndMs: number) {
  const blockDuration = Math.max(1, blockEndMs - blockStartMs)
  const startPoint = getActivityPeriodStagePoint(entry, 'Activity.startTime')
    ?? buildFallbackActivityPeriodStagePoint(entry, 'Activity.startTime', 'active', '开始', entry.startMs, entry.dateValue, entry.timeText)
  const endPoint = getActivityPeriodStagePoint(entry, 'Activity.endTime')
    ?? buildFallbackActivityPeriodStagePoint(entry, 'Activity.endTime', 'active', '结束', entry.endMs, entry.endDateValue, entry.endTimeText)
  const preparePoint = getActivityPeriodStagePoint(entry, 'Activity.prepareTime')
  const rewardPoint = getActivityPeriodStagePoint(entry, 'Activity.rewardTime')
  const closePoint = getActivityPeriodStagePoint(entry, 'Activity.closePanelTime')
  const ranges = [
    preparePoint ? { kind: 'prepare' as const, label: '准备', start: preparePoint, end: startPoint } : null,
    { kind: 'active' as const, label: '进行', start: startPoint, end: endPoint },
    rewardPoint ? { kind: 'reward' as const, label: '领奖', start: endPoint, end: rewardPoint } : null,
    closePoint ? { kind: 'close' as const, label: '关闭面板', start: rewardPoint ?? endPoint, end: closePoint } : null,
  ].filter((range): range is { kind: ActivityPeriodStageKind; label: string; start: ActivityPeriodStagePoint; end: ActivityPeriodStagePoint } => Boolean(range))

  const segments = ranges
    .map(range => {
      if (range.end.ms <= range.start.ms) return null
      const startMs = Math.max(blockStartMs, range.start.ms)
      const endMs = Math.min(blockEndMs, range.end.ms)
      if (endMs <= startMs) return null
      return {
        key: `${range.kind}-${range.start.ms}-${range.end.ms}`,
        kind: range.kind,
        label: `${range.label}：${range.start.label || range.start.timeText || ''} → ${range.end.label || range.end.timeText || ''}`,
        left: (startMs - blockStartMs) / blockDuration * 100,
        width: (endMs - startMs) / blockDuration * 100,
      }
    })
    .filter((segment): segment is ActivityPeriodSegment => Boolean(segment))

  if (segments.length) return segments
  return [{
    key: 'fallback',
    kind: 'fallback' as const,
    label: '活动时间',
    left: 0,
    width: 100,
  }]
}

function getActivityPeriodActiveRange(entry: ActivityScheduleEntry, blockStartMs: number, blockEndMs: number) {
  const startPoint = getActivityPeriodStagePoint(entry, 'Activity.startTime')
  const endPoint = getActivityPeriodStagePoint(entry, 'Activity.endTime')
  const startMs = Math.max(blockStartMs, startPoint?.ms ?? entry.startMs)
  const endMs = Math.min(blockEndMs, endPoint?.ms ?? entry.endMs)
  if (endMs <= startMs) return { startMs: blockStartMs, endMs: blockEndMs }
  return { startMs, endMs }
}

const activityPeriodRows = computed<ActivityPeriodRow[]>(() => {
  const days = activityPeriodDays.value
  if (!days.length) return []
  const first = makeLocalDate(days[0].key)
  const last = makeLocalDate(days[days.length - 1].key)
  const today = makeLocalDate(activityPeriodCenterKey.value)
  if (!first || !last) return []
  const monthStart = first.getTime()
  const monthEnd = last.getTime() + 24 * 60 * 60 * 1000
  const labelAnchorMs = (today?.getTime() ?? Date.now()) - ACTIVITY_PERIOD_INITIAL_LEAD_DAYS * 86400000
  const entries = activityVisibleScheduledEntries.value
    .map(entry => {
      const periodStartMs = Number.isFinite(entry.periodStartMs) ? entry.periodStartMs : entry.startMs
      const periodEndMs = Number.isFinite(entry.periodEndMs) ? Math.max(entry.periodEndMs, periodStartMs) : entry.endMs
      if (periodEndMs <= monthStart || periodStartMs >= monthEnd) return null
      const clippedStartMs = Math.max(monthStart, periodStartMs)
      const clippedEndMs = Math.min(monthEnd, Math.max(periodEndMs, periodStartMs + 60 * 60 * 1000))
      const clippedStart = (clippedStartMs - monthStart) / 86400000
      const clippedEnd = (clippedEndMs - monthStart) / 86400000
      return {
        entry,
        clippedStart,
        clippedEnd,
        clippedStartMs,
        clippedEndMs,
        duration: clippedEnd - clippedStart,
        rangeLabel: formatActivityPeriodRange(entry),
      }
    })
    .filter((row): row is { entry: ActivityScheduleEntry; clippedStart: number; clippedEnd: number; clippedStartMs: number; clippedEndMs: number; duration: number; rangeLabel: string } => Boolean(row))
    .sort((left, right) => left.clippedStart - right.clippedStart || right.duration - left.duration || left.entry.item.name.localeCompare(right.entry.item.name))
  const laneEnds: number[] = []
  return entries.map(row => {
    const labelLayout = getActivityPeriodLabelLayout(
      row.clippedStartMs,
      row.clippedEndMs,
      row.clippedStart,
      row.clippedEnd,
      days.length,
      labelAnchorMs,
    )
    const reserveStart = Math.min(row.clippedStart, labelLayout.slot.left)
    const reserveEnd = Math.max(row.clippedEnd, labelLayout.slot.right)
    let lane = laneEnds.findIndex(end => end <= reserveStart)
    if (lane < 0) {
      lane = laneEnds.length
      laneEnds.push(reserveEnd)
    } else {
      laneEnds[lane] = reserveEnd
    }
    return {
      entry: row.entry,
      lane,
      left: row.clippedStart / days.length * 100,
      width: Math.max(0, (row.clippedEnd - row.clippedStart) / days.length * 100),
      labelLeft: labelLayout.left,
      labelTop: labelLayout.top,
      labelWidth: labelLayout.width,
      rangeLabel: row.rangeLabel,
      segments: buildActivityPeriodSegments(row.entry, row.clippedStartMs, row.clippedEndMs),
    }
  })
})

function getActivityPeriodLabelLeft(blockStartMs: number, blockEndMs: number, targetMs: number) {
  const duration = Math.max(1, blockEndMs - blockStartMs)
  const clampedTarget = Math.max(blockStartMs, Math.min(blockEndMs, targetMs))
  return (clampedTarget - blockStartMs) / duration * 100
}

function getActivityPeriodLabelLayout(
  blockStartMs: number,
  blockEndMs: number,
  blockStartDay: number,
  blockEndDay: number,
  timelineEndDay: number,
  targetMs: number,
) {
  const duration = Math.max(1, blockEndMs - blockStartMs)
  const desiredLeft = getActivityPeriodLabelLeft(blockStartMs, blockEndMs, targetMs)
  const blockWidthDay = Math.max(0.0001, blockEndDay - blockStartDay)
  const rawPreferredDay = blockStartDay + blockWidthDay * (Math.max(0, Math.min(100, desiredLeft)) / 100)
  const targetAtEnd = rawPreferredDay >= blockEndDay - 0.01
  const naturalWidthDay = Math.max(0, blockEndDay - rawPreferredDay)
  const labelWidthDay = Math.min(
    ACTIVITY_PERIOD_LABEL_MAX_DAYS,
    Math.max(ACTIVITY_PERIOD_LABEL_MIN_DAYS, targetAtEnd ? blockWidthDay : naturalWidthDay),
  )
  const labelEndDay = targetAtEnd
    ? blockEndDay
    : Math.min(timelineEndDay, blockEndDay + ACTIVITY_PERIOD_LABEL_MIN_DAYS, rawPreferredDay + labelWidthDay)
  const labelStartDay = Math.max(0, Math.min(rawPreferredDay, labelEndDay - labelWidthDay))
  const left = (labelStartDay - blockStartDay) / blockWidthDay * 100
  const labelWidth = (labelEndDay - labelStartDay) / blockWidthDay * 100
  const slot = {
    left: labelStartDay,
    right: labelEndDay,
    top: 0,
  }
  return {
    left,
    top: 0,
    width: labelWidth,
    slot,
  }
}

const activityPeriodLaneCount = computed(() => {
  if (!activityPeriodRows.value.length) return 0
  return Math.max(...activityPeriodRows.value.map(row => row.lane)) + 1
})

const activityPeriodGridStyle = computed(() => ({
  '--activity-period-days': Math.max(1, activityPeriodDays.value.length).toString(),
  '--activity-period-lanes': Math.max(1, activityPeriodLaneCount.value).toString(),
}))

function formatActivityRangeEndDate(entry: ActivityScheduleEntry) {
  const start = parseCalendarKey(entry.dateValue)
  const end = parseCalendarKey(entry.endDateValue)
  if (start && end && start.year === end.year) {
    return formatActivityMonthDaySlash(entry.endDateValue)
  }
  return formatActivityDateSlash(entry.endDateValue || entry.endDateText)
}

function formatActivityPeriodRange(entry: ActivityScheduleEntry) {
  const startTime = formatCompactClockTime(entry.timeText)
  const endTime = formatCompactClockTime(entry.endTimeText)
  const startSuffix = startTime ? ` ${startTime}` : ''
  const endSuffix = endTime ? ` ${endTime}` : ''
  const startDate = formatActivityDateSlash(entry.dateValue || entry.dateText)
  if (!entry.endDateValue || entry.endDateValue === entry.dateValue) {
    if (endTime && endTime !== startTime) {
      return `${startDate}${startSuffix} - ${endTime}`
    }
    return `${startDate}${startSuffix}`
  }
  return `${startDate}${startSuffix} - ${formatActivityRangeEndDate(entry)}${endSuffix}`
}

function shouldRefetchItemDetail(itemId: string | number, cached: FanxiuItemCard | null | undefined) {
  if (!cached) return true
  const summary = itemItems.value.find(item => String(item.id) === String(itemId))
  return Boolean((summary?.effect_detail_preview || cached.effect_detail_preview) && !cached.effect_details?.length)
}

function getItemDetailRefreshSignature(itemId: string | number, cached: FanxiuItemCard | null | undefined) {
  const summary = itemItems.value.find(item => String(item.id) === String(itemId))
  return [
    summary?.effect_detail_preview || cached?.effect_detail_preview || '',
    itemStats.value?.item_with_effect_detail_count ?? '',
    itemStats.value?.item_with_talisman_detail_count ?? '',
  ].join('|')
}

function ensureSelectedItemDetailFresh() {
  if (activeTab.value !== 'item' || !selectedId.value || loadingDetail.value) return
  const current = selectedItem.value
  if (!current || String(current.id) !== selectedId.value || !shouldRefetchItemDetail(selectedId.value, current)) return
  const signature = getItemDetailRefreshSignature(selectedId.value, current)
  if (itemDetailRefreshAttempts.get(selectedId.value) === signature) return
  itemDetailRefreshAttempts.set(selectedId.value, signature)
  itemDetailCache.delete(selectedId.value)
  void selectItem(selectedId.value)
}

const contextMenuStyle = computed(() => ({
  left: `${contextMenu.value.x}px`,
  top: `${contextMenu.value.y}px`,
}))

const selectedTerms = computed(() => {
  if (activeTab.value === 'item') {
    return selectedItem.value?.terms?.slice(0, 12) ?? selectedListItem.value?.terms?.slice(0, 8) ?? []
  }
  if (activeTab.value === 'activity') {
    return selectedActivity.value?.terms?.slice(0, 12) ?? selectedListItem.value?.terms?.slice(0, 8) ?? []
  }
  return selectedCard.value?.terms?.slice(0, 12) ?? selectedListItem.value?.terms?.slice(0, 8) ?? []
})

const searchPlaceholder = computed(() => {
  if (activeTab.value === 'item') return '搜索道具 / 效果 / 描述 / ID'
  if (activeTab.value === 'player_profile') return '搜索玩家 / 角色ID / 区服 / 日期'
  if (activeTab.value === 'audio') return '搜索音乐 / BGM / WEM / bank / 文件名'
  if (activeTab.value === 'activity') return '搜索活动 / 奖励 / 条件 / ID'
  return '搜索功法 / 技能 / 效果 / 条件'
})

const objectSortParams = computed<{ sort_by?: string; sort_order?: string }>(() => {
  if (
    activeTab.value === 'player_profile'
    || activeTab.value === 'audio'
    || sortMode.value === 'default'
  ) return {}
  if (sortMode.value === 'time_desc') return { sort_by: 'time', sort_order: 'desc' }
  return { sort_by: 'time', sort_order: 'asc' }
})

const activeSortModeLabel = computed(() => SORT_MODE_LABELS[sortMode.value])

const nextSortModeLabel = computed(() => {
  const index = SORT_MODE_ORDER.indexOf(sortMode.value)
  const next = SORT_MODE_ORDER[(index + 1) % SORT_MODE_ORDER.length] ?? 'default'
  return SORT_MODE_LABELS[next]
})

const activeObjectLabel = computed(() => {
  if (activeTab.value === 'item') return '道具'
  if (activeTab.value === 'player_profile') return '面板'
  if (activeTab.value === 'audio') return '音乐'
  if (activeTab.value === 'activity') return '活动'
  return '功法'
})

const selectedProgressionSource = computed(() => {
  if (
    activeTab.value === 'player_profile'
  ) return {}
  return activeTab.value === 'item'
    ? selectedItem.value?.progression ?? {}
    : selectedCard.value?.progression ?? {}
})

const progressionTabs = computed(() => {
  const progression = selectedProgressionSource.value
  return PROGRESSION_ORDER
    .filter(key => Array.isArray(progression[key]) && progression[key].length)
    .map(key => ({
      key,
      label: PROGRESSION_LABELS[key] ?? key,
      count: progression[key].length,
    }))
})

const selectedProgressionRows = computed(() => {
  const key = selectedProgressionType.value || progressionTabs.value[0]?.key || ''
  return selectedProgressionSource.value?.[key] ?? []
})

const homeMakeStaticRows = computed(() => selectedHomeMakeStaticDetail.value?.rows ?? [])

const homeMakeStaticWarnings = computed(() => selectedHomeMakeStaticDetail.value?.warnings ?? [])

const homeMakeBuffParameterRawGroups = computed(() => selectedHomeMakeBuffParameterSemantics.value?.items ?? [])

const homeMakeBuffParameterGroups = computed(() => {
  const text = normalizeSearchQuery(homeMakeBuffParameterQuery.value).toLowerCase()
  if (!text) return homeMakeBuffParameterRawGroups.value
  const tokens = text.split(' ').filter(Boolean)
  return homeMakeBuffParameterRawGroups.value.filter(group => {
    const haystack = getHomeMakeBuffSearchText(group).toLowerCase()
    return tokens.every(token => haystack.includes(token))
  })
})

const homeMakeBuffParameterCounts = computed(() => selectedHomeMakeBuffParameterSemantics.value?.counts ?? null)

const homeMakeBuffParameterCountText = computed(() => {
  if (homeMakeBuffParameterQuery.value.trim()) {
    return `${homeMakeBuffParameterGroups.value.length}/${homeMakeBuffParameterRawGroups.value.length} 组`
  }
  const counts = homeMakeBuffParameterCounts.value
  return counts ? `${counts.groups} 组 · ${counts.candidate_rows} 条` : ''
})

const homeMakeFormulaRawGroups = computed(() => selectedHomeMakeXianShuFormulaCatalog.value?.groups ?? [])

const homeMakeFormulaGroups = computed(() => {
  const text = normalizeSearchQuery(homeMakeFormulaQuery.value).toLowerCase()
  if (!text) return homeMakeFormulaRawGroups.value
  const tokens = text.split(' ').filter(Boolean)
  return homeMakeFormulaRawGroups.value.filter(group => {
    const haystack = getHomeMakeFormulaSearchText(group).toLowerCase()
    return tokens.every(token => haystack.includes(token))
  })
})

const homeMakeFormulaCountText = computed(() => {
  const counts = selectedHomeMakeXianShuFormulaCatalog.value?.counts
  if (homeMakeFormulaQuery.value.trim()) {
    return `${homeMakeFormulaGroups.value.length}/${homeMakeFormulaRawGroups.value.length} 组`
  }
  return counts ? `${counts.feature_groups} 组 · ${counts.rows} 阶` : ''
})

const specialFazeGroup = computed(() => selectedSpecialFazeCatalog.value?.selected.group ?? null)
const specialFazeStages = computed(() => selectedSpecialFazeCatalog.value?.selected.stages ?? [])
const specialFazeEffectTypes = computed(() => selectedSpecialFazeCatalog.value?.selected.effect_types ?? [])
const specialFazeReasons = computed(() => selectedSpecialFazeCatalog.value?.selected.reasons ?? [])
const specialFazeCountText = computed(() => {
  const group = specialFazeGroup.value
  if (!group) return ''
  return `${group.stage_count} 阶 · ${group.faze_count} 法则 · ${group.effect_types || '-'}`
})

const homeMakeBuffOverviewRawGroups = computed(() => homeMakeBuffOverview.value?.items ?? [])

const homeMakeBuffOverviewGroups = computed(() => {
  const text = normalizeSearchQuery(homeMakeBuffOverviewQuery.value).toLowerCase()
  if (!text) return homeMakeBuffOverviewRawGroups.value
  const tokens = text.split(' ').filter(Boolean)
  return homeMakeBuffOverviewRawGroups.value.filter(group => {
    const haystack = getHomeMakeBuffSearchText(group).toLowerCase()
    return tokens.every(token => haystack.includes(token))
  })
})

const homeMakeBuffOverviewCountText = computed(() => {
  const counts = homeMakeBuffOverview.value?.counts
  if (!counts) return ''
  if (homeMakeBuffOverviewQuery.value.trim()) {
    return `${homeMakeBuffOverviewGroups.value.length}/${homeMakeBuffOverviewRawGroups.value.length} 组`
  }
  return `${counts.groups} 组 · ${counts.candidate_rows} 条 · ${counts.unique_buff_ids} Buff`
})

const progressionDisplayGroups = computed(() => buildProgressionDisplayGroups(selectedProgressionRows.value, { consumeSignature: getProgressionConsumeSignature }))
const progressionViewGroups = computed(() => buildProgressionViewGroups(progressionDisplayGroups.value, renderFanxiuText))

const gongfaQualityGradeFacetOptions = computed(() => {
  const order = new Map(GONGFA_QUALITY_GRADE_ORDER.map((name, index) => [name, index]))
  return withDynamicFacetCounts(
    gongfaQualityGradeOptions.value,
    gongfaFacetIndex.value,
    'quality_grade_name',
    gongfaFacetFilters.value,
  ).sort((left, right) => {
    const leftIndex = order.get(String(left.label || left.value || '')) ?? Number.MAX_SAFE_INTEGER
    const rightIndex = order.get(String(right.label || right.value || '')) ?? Number.MAX_SAFE_INTEGER
    if (leftIndex !== rightIndex) return leftIndex - rightIndex
    return String(left.label || left.value || '').localeCompare(String(right.label || right.value || ''), 'zh-Hans-CN')
  })
})

const gongfaQualityFamilyFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    gongfaQualityFamilyOptions.value,
    gongfaFacetIndex.value,
    'quality_family_name',
    gongfaFacetFilters.value,
  )
})

const gongfaSkillTypeFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    gongfaSkillTypeOptions.value,
    gongfaFacetIndex.value,
    'skill_type_name',
    gongfaFacetFilters.value,
  )
})

const itemQualityFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    itemQualityOptions.value,
    itemFacetIndex.value,
    'quality_name',
    itemFacetFilters.value,
  )
})

const itemTypeFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    itemTypeOptions.value,
    itemFacetIndex.value,
    'type_key',
    itemFacetFilters.value,
  )
})

const itemSubTypeFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    itemSubTypeOptions.value,
    itemFacetIndex.value,
    'sub_type_key',
    itemFacetFilters.value,
  ).filter(option => option.count > 0 || itemSubTypeFilter.value === option.value)
})

const itemIconQualityFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    itemIconQualityOptions.value,
    itemFacetIndex.value,
    'icon_quality',
    itemFacetFilters.value,
  )
})

const itemHighReuseIconFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    itemHighReuseIconOptions.value,
    itemFacetIndex.value,
    'icon_name',
    itemFacetFilters.value,
  ).filter(option => option.count > 0 || itemIconNameFilter.value === option.value)
})

const itemSmallIconQualityFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    itemSmallIconQualityOptions.value,
    itemFacetIndex.value,
    'small_icon_quality',
    itemFacetFilters.value,
  )
})

const itemHighReuseSmallIconFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    itemHighReuseSmallIconOptions.value,
    itemFacetIndex.value,
    'small_icon_name',
    itemFacetFilters.value,
  ).filter(option => option.count > 0 || itemSmallIconNameFilter.value === option.value)
})

const activityKindFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    activityKindOptions.value,
    activityFacetIndex.value,
    'kind_key',
    activityFacetFilters.value,
  )
})

const activityTimeFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    activityTimeOptions.value,
    activityFacetIndex.value,
    'time_kind',
    activityFacetFilters.value,
  )
})

const activityTypeFacetOptions = computed(() => {
  return withDynamicFacetCounts(
    activityTypeOptions.value,
    activityFacetIndex.value,
    'activity_type',
    activityFacetFilters.value,
  )
})

const primarySkill = computed(() => {
  return selectedCard.value?.skills?.find(skill => getSkillText(skill)) ?? null
})

const secondarySkills = computed(() => {
  const skills = selectedCard.value?.skills ?? []
  if (!primarySkill.value) return skills
  return skills.filter(skill => skill !== primarySkill.value)
})

type WikiObjectItem =
  FanxiuGongfaSearchItem |
  FanxiuGongfaCard |
  FanxiuItemSearchItem |
  FanxiuItemCard |
  FanxiuActivitySearchItem |
  FanxiuActivityCard

type ItemEffectStageBlock = {
  stage: number;
  title: string;
  body: string;
  tokens: ReturnType<typeof getNumericTokens>;
}

type ItemEffectFormulaGroup = {
  kind: 'formula' | 'raw';
  key: string;
  rangeLabel: string;
  countLabel: string;
  text: string;
}

type ItemEffectCompressedDetail = {
  introParts: string[];
  groups: ItemEffectFormulaGroup[];
}

function getObjectIconText(item: WikiObjectItem | null) {
  const name = String(item?.name || '').replace(/[【】\s]/g, '')
  return Array.from(name || '凡')[0] ?? '凡'
}

function getObjectIconUrl(item: WikiObjectItem | null) {
  return getFanxiuResourceIconUrl(item?.icon || item?.small_icon)
}

function getLinkedItemId(item: WikiLinkedItem | null | undefined) {
  const id = String(item?.id ?? '').trim()
  return id
}

function cleanWikiLinkAlias(value: unknown) {
  return String(value ?? '').replace(/\s+/g, ' ').trim()
}

const cleanWikiLinkPreview = cleanFanxiuPreview
const cleanWikiLinkDisplayText = cleanFanxiuDisplayText
const sameWikiLinkPreview = sameFanxiuPreview
const buildWikiLinkRewardPreview = buildFanxiuRewardPreview

function getGongfaCardLinkPreview(card: FanxiuGongfaCard | null | undefined) {
  if (!card) return ''
  const description = cleanWikiLinkDisplayText(card.description_rich || card.description)
  if (description) return description
  const skill = card.skills?.find(item => item.describe_rich || item.describe || item.effect_describe_rich || item.effect_describe || item.additional_describe_rich || item.additional_describe)
  return cleanWikiLinkDisplayText(skill?.describe_rich || skill?.describe || skill?.effect_describe_rich || skill?.effect_describe || skill?.additional_describe_rich || skill?.additional_describe)
}

function getGongfaCardLinkEffectTextPreview(card: FanxiuGongfaCard | null | undefined) {
  if (!card) return ''
  const skill = card.skills?.find(item => item.describe_rich || item.describe || item.effect_describe_rich || item.effect_describe || item.additional_describe_rich || item.additional_describe)
  const effect = cleanWikiLinkDisplayText(skill?.describe_rich || skill?.describe || skill?.effect_describe_rich || skill?.effect_describe || skill?.additional_describe_rich || skill?.additional_describe)
  return sameWikiLinkPreview(effect, card.description_rich || card.description) ? '' : effect
}

function getItemCardLinkPreview(card: FanxiuItemCard | null | undefined) {
  return cleanWikiLinkDisplayText(card?.description || card?.effect_description)
}

function getItemCardLinkEffectTextPreview(card: FanxiuItemCard | null | undefined) {
  const effect = cleanWikiLinkDisplayText(card?.effect_description)
  return sameWikiLinkPreview(effect, card?.description) ? '' : effect
}

function getItemCardLinkEffectPreview(card: FanxiuItemCard | null | undefined) {
  return cleanWikiLinkPreview(card?.show_effect)
}

function getLinkedItemLinkPreview(item: WikiLinkedItem | null | undefined) {
  return cleanWikiLinkDisplayText(item?.description)
}

function addWikiLinkTarget(
  targets: WikiLinkTarget[],
  seen: Set<string>,
  target: Omit<WikiLinkTarget, 'alias'> & { alias: unknown },
) {
  const alias = cleanWikiLinkAlias(target.alias)
  const id = String(target.id ?? '').trim()
  if (alias.length < 2 || WIKI_LINK_ALIAS_BLACKLIST.has(alias) || !id) return
  const key = `${alias}|${target.tab}|${id}`
  if (seen.has(key)) return
  seen.add(key)
  targets.push({ ...target, alias, id })
}

function addLinkedItemTarget(targets: WikiLinkTarget[], seen: Set<string>, item: WikiLinkedItem | null | undefined) {
  const id = getLinkedItemId(item)
  if (!id) return
  addWikiLinkTarget(targets, seen, {
    alias: item?.name,
    tab: 'item',
    id,
    title: item?.name,
    preview: getLinkedItemLinkPreview(item),
    kind: 'linked_item',
    priority: 120,
  })
}

const wikiLinkTargets = computed(() => {
  const targets: WikiLinkTarget[] = []
  const seen = new Set<string>()
  for (const item of wikiLinkIndexItems.value) {
    addWikiLinkTarget(targets, seen, {
      alias: item.alias,
      tab: item.tab,
      id: item.id,
      title: item.title,
      preview: item.preview,
      effect_text_preview: item.effect_text_preview,
      effect_preview: item.effect_preview,
      reward_preview: item.reward_preview,
      kind: item.kind,
      priority: item.priority ?? 0,
    })
  }

  if (selectedCard.value) {
    addWikiLinkTarget(targets, seen, {
      alias: selectedCard.value.name,
      tab: 'gongfa',
      id: selectedCard.value.id,
      title: selectedCard.value.name,
      preview: getGongfaCardLinkPreview(selectedCard.value),
      effect_text_preview: getGongfaCardLinkEffectTextPreview(selectedCard.value),
      kind: 'current_gongfa',
      priority: 130,
    })
    for (const prefix of [selectedCard.value.quality_family_name, selectedCard.value.quality_grade_name]) {
      const prefixText = cleanWikiLinkAlias(prefix)
      const name = cleanWikiLinkAlias(selectedCard.value.name)
      if (prefixText && name && !name.startsWith(`${prefixText}·`)) {
        addWikiLinkTarget(targets, seen, {
          alias: `${prefixText}·${name}`,
          tab: 'gongfa',
          id: selectedCard.value.id,
          title: selectedCard.value.name,
          preview: getGongfaCardLinkPreview(selectedCard.value),
          effect_text_preview: getGongfaCardLinkEffectTextPreview(selectedCard.value),
          kind: 'current_gongfa_alias',
          priority: 140,
        })
      }
    }
    for (const item of [...(selectedCard.value.consume_items ?? []), ...(selectedCard.value.show_condition_items ?? [])]) {
      addLinkedItemTarget(targets, seen, item)
    }
    for (const rows of Object.values(selectedCard.value.progression ?? {})) {
      for (const row of rows ?? []) {
        for (const item of row.consume_items ?? []) addLinkedItemTarget(targets, seen, item)
        const fazeResource = row.faze_resource
        if (fazeResource) {
          for (const alias of [fazeResource.name, fazeResource.head_name]) {
            addWikiLinkTarget(targets, seen, {
              alias,
              tab: 'gongfa',
              id: selectedCard.value.id,
              title: selectedCard.value.name,
              preview: cleanWikiLinkDisplayText(fazeResource.tip_str) || getGongfaCardLinkPreview(selectedCard.value),
              kind: 'current_faze_resource',
              priority: 150,
            })
          }
        }
      }
    }
  }

  if (selectedItem.value) {
    addWikiLinkTarget(targets, seen, {
      alias: selectedItem.value.name,
      tab: 'item',
      id: selectedItem.value.id,
      title: selectedItem.value.name,
      preview: getItemCardLinkPreview(selectedItem.value),
      effect_text_preview: getItemCardLinkEffectTextPreview(selectedItem.value),
      effect_preview: getItemCardLinkEffectPreview(selectedItem.value),
      reward_preview: buildWikiLinkRewardPreview(selectedItem.value.optional_gift_rewards),
      kind: 'current_item',
      priority: 130,
    })
    for (const item of selectedItem.value.optional_gift_rewards ?? []) addLinkedItemTarget(targets, seen, item)
    for (const rows of Object.values(selectedItem.value.progression ?? {})) {
      for (const row of rows ?? []) {
        for (const item of row.consume_items ?? []) addLinkedItemTarget(targets, seen, item)
      }
    }
  }

  if (selectedActivity.value) {
    for (const item of getActivityLinkedItems(selectedActivity.value)) addLinkedItemTarget(targets, seen, item)
  }

  return targets.sort((left, right) => {
    const lengthDelta = String(right.alias).length - String(left.alias).length
    if (lengthDelta) return lengthDelta
    const priorityDelta = Number(right.priority ?? 0) - Number(left.priority ?? 0)
    if (priorityDelta) return priorityDelta
    return String(left.alias).localeCompare(String(right.alias), 'zh-Hans-CN')
  })
})

const wikiLinkTargetsByFirstChar = computed(() => {
  return buildFanxiuLinkTargetGroups(wikiLinkTargets.value)
})

function normalizeIconName(value: unknown) {
  return String(value ?? '').trim().toLowerCase()
}

function getLinkedItemIconNames(item: FanxiuGongfaLinkedItem | null | undefined) {
  return uniqueLabels([item?.icon, item?.small_icon]).map(normalizeIconName).filter(Boolean)
}

function isSameIconAsSelectedCard(item: FanxiuGongfaLinkedItem | null | undefined) {
  const cardIcons = new Set(uniqueLabels([selectedCard.value?.icon, selectedCard.value?.small_icon]).map(normalizeIconName).filter(Boolean))
  if (!cardIcons.size) return false
  return getLinkedItemIconNames(item).some(icon => cardIcons.has(icon))
}

function getDisplayLinkedItems(items: FanxiuGongfaLinkedItem[] | null | undefined) {
  return (items ?? []).filter(item => !isSameIconAsSelectedCard(item))
}

function hideBrokenIcon(event: Event) {
  const target = event.currentTarget
  if (target instanceof HTMLImageElement) {
    target.parentElement?.classList.remove('icon-loaded')
    target.style.display = 'none'
  }
}

function showLoadedIcon(event: Event) {
  const target = event.currentTarget
  if (target instanceof HTMLImageElement) {
    target.style.display = ''
    target.parentElement?.classList.add('icon-loaded')
  }
}

function getQualityLabel(item: WikiObjectItem | null | undefined) {
  const qualityItem = item as Partial<FanxiuGongfaCard & FanxiuItemCard> | null | undefined
  const richName = String(qualityItem?.quality_rich_name || '').trim()
  if (richName) return richName
  const name = String((item as { quality_name?: unknown } | null | undefined)?.quality_name || '').trim()
  if (name) return name
  const value = item?.quality
  if (value === null || value === undefined || value === '') return '品质未知'
  return `品质 ${value}`
}

function getQualityTitle(item: WikiObjectItem | null | undefined) {
  const qualityItem = item as Partial<FanxiuGongfaCard & FanxiuItemCard> | null | undefined
  const values = [
    item?.quality ? `品质ID ${item.quality}` : '',
    qualityItem?.quality_rank ? `阶级 ${qualityItem.quality_rank}` : '',
    qualityItem?.quality_type_name ? `类型 ${qualityItem.quality_type_name}` : '',
    qualityItem?.quality_tab ? `品质 ${qualityItem.quality_tab}` : '',
  ]
  return values.filter(Boolean).join(' / ')
}

function getItemMeta(item: FanxiuItemSearchItem | FanxiuItemCard | null | undefined) {
  const values = [
    getQualityLabel(item),
    getItemCategoryLabel(item),
    getProgressionSummary(item),
  ]
  return values.filter(Boolean).join(' · ')
}

function getActivityKindText(item: FanxiuActivitySearchItem | FanxiuActivityCard | null | undefined) {
  return uniqueLabels(item?.kind_names ?? []).slice(0, 3).join(' · ')
}

function getActivityTypeText(value: unknown, options: { showCode?: boolean } = {}) {
  const key = String(value ?? '').trim()
  if (!key) return ''
  const option = activityTypeOptions.value.find(item => String(item.value) === key)
  const label = option?.label || `玩法 ${key}`
  if (options.showCode) return label
  const suffix = ` · ${key}`
  return label.endsWith(suffix) ? label.slice(0, -suffix.length) : label
}

function getActivityMeta(item: FanxiuActivitySearchItem | FanxiuActivityCard | null | undefined) {
  return [
    getActivityKindText(item),
    getActivityTypeText(item?.activity_type),
  ].filter(Boolean).join(' · ')
}

function getItemCategoryLabel(item: FanxiuItemSearchItem | FanxiuItemCard | null | undefined) {
  const typeName = String(item?.type_name || '').trim()
  const subTypeName = String(item?.sub_type_name || '').trim()
  if (typeName && subTypeName && !subTypeName.includes(typeName)) return `${typeName} · ${subTypeName}`
  return subTypeName || typeName
}

function getItemTypeDisplay(item: FanxiuItemCard | null | undefined) {
  const name = String(item?.type_name || '').trim()
  const raw = String(item?.type ?? '').trim()
  if (name && raw) return `${name} (${raw})`
  return name || raw
}

function getItemSubTypeDisplay(item: FanxiuItemCard | null | undefined) {
  const name = String(item?.sub_type_name || '').trim()
  const raw = String(item?.sub_type ?? '').trim()
  if (name && raw) return `${name} (${raw})`
  return name || raw
}

function getItemIconSourceDisplay(item: FanxiuItemCard | null | undefined) {
  const table = String(item?.icon_source_table || '').trim()
  const field = String(item?.icon_source_field || '').trim()
  if (table && field) return `${table}.${field}`
  return table || field
}

function getItemIconQualityDisplay(item: FanxiuItemCard | null | undefined) {
  const reuseCount = Number(item?.icon_reuse_count || 0)
  if (reuseCount <= 1) return ''
  return String(item?.icon_quality_note || '').trim() || `主图标共用 ${reuseCount} 项`
}

function getItemSmallIconQualityDisplay(item: FanxiuItemCard | null | undefined) {
  const reuseCount = Number(item?.small_icon_reuse_count || 0)
  if (reuseCount <= 1) return ''
  return String(item?.small_icon_quality_note || '').trim() || `小图标共用 ${reuseCount} 项`
}

function getItemIconGroupTitle(option: FanxiuItemIconOption) {
  const parts = [String(option.value || '')]
  if (option.count) parts.push(`${option.count} 个道具`)
  if (option.type_summary) parts.push(`类型：${option.type_summary}`)
  if (option.review_hint) parts.push(`判断：${option.review_hint}`)
  const sampleText = (option.samples || [])
    .map(sample => `${sample.id ?? ''}:${sample.name ?? ''}`.replace(/^:/, '').trim())
    .filter(Boolean)
    .join(' | ')
  if (sampleText) parts.push(`样本：${sampleText}`)
  return parts.filter(Boolean).join('\n')
}

type TimelineCarrier = {
  time_hints?: FanxiuTimelineHint[];
  schedule_time_hints?: unknown[];
  first_time_hint?: FanxiuTimelineHint | null;
} | null | undefined

function decodeScheduleTimeHint(value: unknown): FanxiuTimelineHint | null {
  if (!Array.isArray(value)) return null
  const [source, label, date, time, kind, confidence, timeCode, evidence] = value
  return {
    source: String(source || ''),
    label: String(label || ''),
    date: String(date || ''),
    time: String(time || ''),
    kind: String(kind || ''),
    confidence: String(confidence || ''),
    time_code: String(timeCode || ''),
    evidence: String(evidence || ''),
  }
}

function getTimelineHints(item: TimelineCarrier) {
  const hints = item?.time_hints?.filter(Boolean) ?? []
  if (hints.length) return hints
  const scheduleHints = item?.schedule_time_hints
    ?.map(decodeScheduleTimeHint)
    .filter((hint): hint is FanxiuTimelineHint => Boolean(hint)) ?? []
  if (scheduleHints.length) return scheduleHints
  return item?.first_time_hint ? [item.first_time_hint] : []
}

function getFirstTimelineHint(item: TimelineCarrier) {
  return item?.first_time_hint ?? getTimelineHints(item)[0] ?? null
}

function getTimelineValueHints(item: TimelineCarrier) {
  const hints = getTimelineHints(item)
  const values: FanxiuTimelineHint[] = []
  const seen = new Set<string>()
  for (const hint of hints) {
    const key = [hint.date || '', hint.time || '', hint.time_code || ''].join('|')
    if (key === '||' || seen.has(key)) continue
    seen.add(key)
    values.push(hint)
  }
  return values.length ? values : hints
}

function getTimelineDateText(hint: FanxiuTimelineHint | null | undefined) {
  if (!hint) return ''
  if (hint.date && hint.time) return `${hint.date} ${hint.time}`
  if (hint.date) return hint.date
  if (hint.time_code) return `相对时程 ${hint.time_code}`
  return ''
}

function getTimelineHintName(hint: FanxiuTimelineHint | null | undefined) {
  if (!hint) return ''
  return String(hint.activity_name || hint.activity_little_name || hint.activity_id || '').trim()
}

function getTimelineHintLabel(hint: FanxiuTimelineHint) {
  const mergedCount = Number(hint.merged_count || 0)
  return [
    getTimelineDateText(hint),
    getTimelineHintName(hint),
    hint.label,
    mergedCount > 1 ? `${mergedCount}条证据` : '',
    hint.via_item_name ? `由 ${hint.via_item_name} 关联` : '',
  ].filter(Boolean).join(' · ')
}

function getTimelineHintTitle(hint: FanxiuTimelineHint) {
  return [
    hint.sources?.length ? `来源 ${hint.sources.join('、')}` : hint.source,
    hint.activity_ids?.length ? `活动ID ${hint.activity_ids.join('、')}` : '',
    hint.evidences?.length ? `证据 ${hint.evidences.join('、')}` : hint.evidence,
    hint.confidence ? `置信度 ${hint.confidence}` : '',
  ].filter(Boolean).join(' / ')
}

function getFirstTimelineLabel(item: TimelineCarrier) {
  const hint = getFirstTimelineHint(item)
  const text = getTimelineDateText(hint)
  return text ? `最早线索 ${text}` : ''
}

function getFirstTimelineShortLabel(item: TimelineCarrier) {
  const hint = getFirstTimelineHint(item)
  return hint?.date || ''
}

function getActivityNoteCacheKey(activity: FanxiuActivityCard | null | undefined) {
  return String(activity?.id ?? '').trim()
}

function getActivityNoteVirtualId(activityId: string) {
  const numericId = Number(activityId)
  if (Number.isFinite(numericId) && numericId > 0) return -Math.trunc(numericId)
  let hash = 0
  for (let index = 0; index < activityId.length; index++) {
    hash = (hash * 31 + activityId.charCodeAt(index)) >>> 0
  }
  return -Math.max(1, hash)
}

function getActivityNoteDraftStorageKey(activity: FanxiuActivityCard | null | undefined) {
  const activityId = getActivityNoteCacheKey(activity)
  return activityId ? `codeyun.fanxiu-activity-note-draft.${activityId}` : null
}

function isVirtualActivityNote(note: NoteNode | null | undefined) {
  const id = Number(note?.id)
  return Number.isFinite(id) && id < 0
}

function getActivityNoteDocRouteRef(note: Pick<NoteNode, 'id' | 'numeric_id'> | null | undefined) {
  if (!note || isVirtualActivityNote(note as NoteNode)) return ''
  return note.numeric_id && note.numeric_id > 0 ? String(note.numeric_id) : noteKey(note.id)
}

function getActivityNoteDocHref(note: Pick<NoteNode, 'id' | 'numeric_id'> | null | undefined) {
  const routeRef = getActivityNoteDocRouteRef(note)
  return routeRef ? props.resolveHref(`/doc/${encodeURIComponent(routeRef)}`) : ''
}

function getActivityNoteStartAt(activity: FanxiuActivityCard) {
  const hint = getFirstTimelineHint(activity)
  const parsed = parseActivityDateFromHint(hint)
  const ms = parsed.dateValue ? makeActivityDateTimeMs(parsed.dateValue, String(hint?.time || '')) : null
  return ms ?? Date.now()
}

function buildActivityNoteCustomFields(activity: FanxiuActivityCard, existing: unknown = []) {
  const fields = Array.isArray(existing)
    ? existing.filter(item => Array.isArray(item) && ![
      ACTIVITY_NOTE_FIELD_SOURCE,
      ACTIVITY_NOTE_FIELD_ACTIVITY_ID,
      ACTIVITY_NOTE_FIELD_ACTIVITY_NAME,
    ].includes(String(item[0] ?? '')))
    : []
  return [
    ...fields,
    [ACTIVITY_NOTE_FIELD_SOURCE, 'string', 'fanxiu_activity'],
    [ACTIVITY_NOTE_FIELD_ACTIVITY_ID, 'string', String(activity.id)],
    [ACTIVITY_NOTE_FIELD_ACTIVITY_NAME, 'string', String(activity.name || '')],
  ]
}

function buildVirtualActivityNote(activity: FanxiuActivityCard): NoteNode {
  const activityId = getActivityNoteCacheKey(activity)
  return {
    id: getActivityNoteVirtualId(activityId),
    title: String(activity.name || `活动 ${activity.id}`),
    content: '',
    weight: 0,
    note_categories: [],
    primary_category: NOTE_CATEGORY_DEFAULT,
    note_form: NOTE_FORM_DOCUMENT,
    note_kind: NOTE_SCENE_DEFAULT,
    note_scene: NOTE_SCENE_DEFAULT,
    private_level: 0,
    custom_fields: buildActivityNoteCustomFields(activity),
    created_at: Date.now(),
    updated_at: Date.now(),
    start_at: getActivityNoteStartAt(activity),
    can_edit: true,
  }
}

function isEmptyActivityNoteContent(value: unknown) {
  const html = String(value ?? '')
    .replace(/<br\s*\/?>/gi, '')
    .replace(/<\/p>\s*<p>/gi, '')
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/gi, ' ')
    .trim()
  return !html && !/(<img\b|<table\b|<ul\b|<ol\b|<li\b)/i.test(String(value ?? ''))
}

function shouldCreateActivityNote(note: NoteNode, patch: EditableNotePatch) {
  const content = 'content' in patch ? patch.content : note.content
  return !isEmptyActivityNoteContent(content)
}

function ensureActivityNoteQueryTab() {
  noteStore.ensureVirtualTab({
    id: ACTIVITY_NOTE_QUERY_TAB_ID,
    label: '凡修活动文档',
    type: 'list',
    closable: false,
  })
}

function ensureActivityNoteIndexQueryTab() {
  noteStore.ensureVirtualTab({
    id: ACTIVITY_NOTE_INDEX_QUERY_TAB_ID,
    label: '凡修活动文档索引',
    type: 'list',
    closable: false,
  })
}

function indexActivityDocumentNotes(notes: NoteNode[]) {
  const rows: Record<string, NoteNode> = {}
  for (const note of notes) {
    const activityId = getNoteCustomFieldValue(note, ACTIVITY_NOTE_FIELD_ACTIVITY_ID)
    if (!activityId) continue
    const current = rows[activityId]
    if (!current || Number(note.updated_at || 0) > Number(current.updated_at || 0)) {
      rows[activityId] = note
    }
  }
  return rows
}

async function loadActivityDocumentNotes() {
  const requestSeq = ++activityDocumentRequestSeq
  try {
    ensureActivityNoteIndexQueryTab()
    const result = await noteStore.queryNotesForTab(ACTIVITY_NOTE_INDEX_QUERY_TAB_ID, {
      scope: { mode: 'all' },
      rules: [
        { field: `custom_fields.${ACTIVITY_NOTE_FIELD_SOURCE}`, op: 'eq', value: 'fanxiu_activity' },
      ],
      order_by: 'updated_at',
      order_desc: true,
      limit: 5000,
      include_edges: false,
    })
    if (requestSeq !== activityDocumentRequestSeq) return
    activityDocumentNotes.value = indexActivityDocumentNotes(result?.nodes ?? [])
  } catch (error: any) {
    if (requestSeq === activityDocumentRequestSeq) {
      console.warn('Failed to load Fanxiu activity document index:', error)
      ElMessage.error(error?.response?.data?.detail || error?.message || '读取活动文档索引失败')
    }
  }
}

async function loadActivityNote(activity: FanxiuActivityCard | null | undefined) {
  const activityId = getActivityNoteCacheKey(activity)
  const requestSeq = ++activityNoteRequestSeq
  if (!activity || !activityId) {
    selectedActivityNote.value = undefined
    loadingActivityNote.value = false
    return
  }

  const cached = activityNoteCache.get(activityId)
  if (cached !== undefined) {
    selectedActivityNote.value = cached ? { ...cached } : buildVirtualActivityNote(activity)
    loadingActivityNote.value = false
    return
  }

  selectedActivityNote.value = undefined
  loadingActivityNote.value = true
  try {
    ensureActivityNoteQueryTab()
    const result = await noteStore.queryNotesForTab(ACTIVITY_NOTE_QUERY_TAB_ID, {
      scope: { mode: 'all' },
      rules: [
        { field: `custom_fields.${ACTIVITY_NOTE_FIELD_SOURCE}`, op: 'eq', value: 'fanxiu_activity' },
        { field: `custom_fields.${ACTIVITY_NOTE_FIELD_ACTIVITY_ID}`, op: 'eq', value: activityId },
      ],
      order_by: 'updated_at',
      order_desc: true,
      limit: 1,
      include_edges: false,
    })
    if (requestSeq !== activityNoteRequestSeq) return
    const summary = result?.nodes?.[0]
    if (!summary) {
      activityNoteCache.set(activityId, null)
      selectedActivityNote.value = buildVirtualActivityNote(activity)
      return
    }
    const detail = await noteStore.fetchNoteDetail(summary.id)
    if (requestSeq !== activityNoteRequestSeq) return
    const note = detail ?? summary
    activityNoteCache.set(activityId, note)
    activityDocumentNotes.value = { ...activityDocumentNotes.value, [activityId]: note }
    selectedActivityNote.value = { ...note }
  } catch (error: any) {
    if (requestSeq === activityNoteRequestSeq) {
      console.warn('Failed to load Fanxiu activity note:', error)
      ElMessage.error(error?.response?.data?.detail || error?.message || '读取活动笔记失败')
    }
  } finally {
    if (requestSeq === activityNoteRequestSeq) {
      loadingActivityNote.value = false
    }
  }
}

async function saveActivityNote(note: NoteNode, patch: EditableNotePatch = {}) {
  const activity = selectedActivity.value
  const activityId = getActivityNoteCacheKey(activity)
  if (!activity || !activityId) throw new Error('未选中活动')
  const payload = {
    ...(Object.keys(patch).length ? patch : note),
    title: String(activity.name || note.title || `活动 ${activity.id}`),
    custom_fields: buildActivityNoteCustomFields(activity, (Object.keys(patch).length ? patch.custom_fields : note.custom_fields) ?? note.custom_fields),
  }

  if (isVirtualActivityNote(note)) {
    if (!shouldCreateActivityNote(note, payload)) {
      return { ...note, ...payload }
    }
    const created = await noteStore.createNote(
      payload.title,
      String(payload.content ?? ''),
      typeof payload.weight === 'number' ? payload.weight : note.weight ?? 0,
      typeof payload.start_at === 'number' ? payload.start_at : note.start_at,
      note.node_type ?? 'note',
      payload.custom_fields,
      typeof payload.private_level === 'number' ? payload.private_level : note.private_level ?? 0,
      payload.color ?? note.color ?? null,
      note.weight_mode ?? null,
      note.note_kind ?? NOTE_SCENE_DEFAULT,
      note.note_types ?? [],
      note.note_categories ?? [],
      note.primary_category ?? NOTE_CATEGORY_DEFAULT,
      NOTE_FORM_DOCUMENT,
      note.note_scene ?? NOTE_SCENE_DEFAULT,
      payload.completion_progress_expr ?? null,
    )
    if (!created) throw new Error('创建活动笔记失败')
    activityNoteCache.set(activityId, created)
    activityDocumentNotes.value = { ...activityDocumentNotes.value, [activityId]: created }
    selectedActivityNote.value = { ...created }
    return created
  }

  const updated = await noteStore.updateNote(noteKey(note.id), payload)
  if (!updated) throw new Error('保存活动笔记失败')
  activityNoteCache.set(activityId, updated)
  activityDocumentNotes.value = { ...activityDocumentNotes.value, [activityId]: updated }
  selectedActivityNote.value = { ...updated }
  return updated
}

function onActivityNoteChange(note: NoteNode) {
  const activity = selectedActivity.value
  const activityId = getActivityNoteCacheKey(activity)
  if (!activity || !activityId) return
  selectedActivityNote.value = { ...note }
  if (!isVirtualActivityNote(note)) {
    activityNoteCache.set(activityId, note)
    activityDocumentNotes.value = { ...activityDocumentNotes.value, [activityId]: note }
  }
}

function getActivityTimeRows(activity: FanxiuActivityCard | null | undefined) {
  if (!activity) return []
  const parsedRows = (activity.time_fields ?? [])
    .map(field => ({
      label: String(field.label || field.field || ''),
      value: String(field.summary || field.raw || '').trim(),
      raw: String(field.raw || '').trim(),
    }))
    .filter(item => item.label && item.value)
  if (parsedRows.length) return parsedRows
  return [
    ['准备', activity.prepare_time],
    ['开始', activity.start_time],
    ['结束', activity.end_time],
    ['领奖', activity.reward_time],
    ['关闭面板', activity.close_panel_time],
  ].map(([label, value]) => ({ label: String(label), value: formatRawValue(value), raw: formatRawValue(value) })).filter(item => item.value)
}

function getActivityConditionRows(activity: FanxiuActivityCard | null | undefined) {
  if (!activity) return []
  const parsedRows = (activity.condition_fields ?? [])
    .map(field => ({
      label: String(field.label || field.field || ''),
      value: String(field.summary || field.raw || '').trim(),
      raw: String(field.raw || '').trim(),
    }))
    .filter(item => item.label && item.value)
  if (parsedRows.length) return parsedRows
  return [
    ['开启条件', activity.open_condition],
    ['参与条件', activity.join_condition],
    ['显示条件', activity.show_condition],
    ['强制隐藏', activity.force_hide_condition],
  ].map(([label, value]) => ({ label: String(label), value: formatRawValue(value), raw: formatRawValue(value) })).filter(item => item.value)
}

function getActivityDescriptionRows(activity: FanxiuActivityCard | null | undefined) {
  if (!activity) return []
  const description = String(activity.description || '').trim()
  const join = String(activity.join_condition_description || '').trim()
  return [
    { label: '简介', value: description },
    { label: '参与说明', value: join && join !== description ? join : '' },
  ].filter(item => item.value)
}

function getActivityLoopRows(activity: FanxiuActivityCard | null | undefined) {
  if (!activity || activityServerScope.value !== CURRENT_ACTIVITY_SERVER_SCOPE) return []
  return getActivityWorldlineRows(activity)
    .map(row => {
      const scheduleId = String(row.scheduleId ?? '').trim()
      const loopDay = String(row.loopDay ?? '').trim()
      const range = formatWorldlineActivityRange(row)
      if (!scheduleId && !loopDay && !range) return null
      return {
        key: `${row.id ?? row.activityId ?? ''}-${scheduleId}-${loopDay}-${row.startTime ?? ''}`,
        label: scheduleId ? `当前服轮换 ${scheduleId}` : '当前服轮换',
        value: [
          range,
          loopDay ? `第 ${loopDay} 天` : '',
        ].filter(Boolean).join(' · '),
      }
    })
    .filter((row): row is { key: string; label: string; value: string } => Boolean(row?.value))
}

function getActivityJumpTargetRows(activity: FanxiuActivityCard | null | undefined) {
  const target = activity?.jump_target
  if (!target) return []
  return [
    ['入口功能', target.name],
    ['功能 ID', target.id],
    ['解锁', target.unlock],
    ['条件', target.condition],
    ['窗口', target.window_id],
    ['Lua', target.lua_path],
  ].map(([label, value]) => ({ label: String(label), value: formatRawValue(value) })).filter(item => item.value)
}

function getActivityFieldRows(activity: FanxiuActivityCard | null | undefined) {
  if (!activity) return []
  return [
    ['来源表', activity.source_table],
    ['活动 ID', activity.id],
    ['玩法', getActivityTypeText(activity.activity_type, { showCode: true })],
    ['Base', activity.base_id],
    ['奖励组', activity.reward_group],
    ['父活动', activity.parent_activity_id],
    ['子类型', activity.sub_type],
    ['入口', activity.jump],
  ].map(([label, value]) => ({ label: String(label), value: formatRawValue(value) })).filter(item => item.value)
}

function getActivityRewardRowKey(section: FanxiuActivityRewardSection, row: FanxiuActivityRewardRow, index: number) {
  return `${section.key}-${row.source || ''}-${row.row_key || ''}-${index}`
}

function getActivityRewardRowTitle(row: FanxiuActivityRewardRow, index: number) {
  return String(row.title || row.source || `奖励 ${index + 1}`)
}

function getActivityRewardRowMeta(row: FanxiuActivityRewardRow) {
  return [row.meta, row.condition ? `条件 ${row.condition}` : ''].filter(Boolean).join(' / ')
}

function getActivityRankRewardRowMeta(row: FanxiuActivityRewardRow) {
  return String(row.rank_gatekeeper?.text || '').trim()
}

type ActivityRankPerson = NonNullable<FanxiuActivityRewardRow['rank_gatekeeper']>

function getActivityRankPersonSubject(person: ActivityRankPerson | undefined | null) {
  return String(person?.subject || person?.text || '').split('，')[0]?.trim() || ''
}

function getActivityRankPersonProgress(person: ActivityRankPerson | undefined | null) {
  if (person?.progress) return String(person.progress).trim()
  const parts = String(person?.text || '').split('，')
  return parts.slice(1).join('，').trim()
}

function getActivityRankRewardCaptureText(row: FanxiuActivityRewardRow) {
  const subject = getActivityRankPersonSubject(row.rank_gatekeeper)
  if (subject) return subject
  const rankEnd = Number(row.rank_end)
  if (Number.isFinite(rankEnd) && rankEnd > 0) return `未捕捉第${rankEnd}名`
  return ''
}

function getActivityRankRewardCaptureProgress(row: FanxiuActivityRewardRow) {
  return getActivityRankPersonProgress(row.rank_gatekeeper)
}

function getActivityRankGatekeeperCount(section: FanxiuActivityRewardSection, activity: FanxiuActivityCard | null | undefined = selectedActivity.value) {
  return getActivityRankRewardRows(section, activity).filter(row => Boolean(getActivityRankRewardRowMeta(row))).length
}

function getActivityRankSelfText(section: FanxiuActivityRewardSection) {
  const self = section.rank_self
  if (!self) return ''
  const rank = Number(self.rank)
  const rankText = Number.isFinite(rank) && rank > 0 ? `第${rank}名` : '排名未知'
  const subject = getActivityRankPersonSubject(self)
  const progress = getActivityRankPersonProgress(self)
  return [subject ? `我：${subject}` : '我', rankText, progress].filter(Boolean).join(' / ')
}

function getActivityRankSelfGatekeeperText(section: FanxiuActivityRewardSection) {
  const self = section.rank_self
  if (!self) return ''
  const current = getActivityRankPersonSubject(self.current_gatekeeper)
  const next = getActivityRankPersonSubject(self.next_gatekeeper)
  const currentProgress = getActivityRankPersonProgress(self.current_gatekeeper)
  const nextProgress = getActivityRankPersonProgress(self.next_gatekeeper)
  const rows = []
  if (self.current_tier) {
    const currentText = current
      ? `${current}${currentProgress ? ` / ${currentProgress}` : ''}`
      : `未捕捉第${self.current_gatekeeper_rank || '?'}名`
    rows.push(`当前档 ${self.current_tier}：${currentText}`)
  }
  if (self.next_tier) {
    const nextText = next
      ? `${next}${nextProgress ? ` / ${nextProgress}` : ''}`
      : `未捕捉第${self.next_gatekeeper_rank || '?'}名`
    rows.push(`下一档 ${self.next_tier}：${nextText}`)
  }
  return rows.join('；')
}

function getActivityRawRewardText(row: FanxiuActivityRewardRow) {
  return (row.raw_rewards ?? []).filter(Boolean).join('；')
}

function isActivityRankRewardSection(section: FanxiuActivityRewardSection) {
  return section.key === 'rank_reward'
}

function getActivityRewardRankStart(row: FanxiuActivityRewardRow, fallback: number) {
  const explicit = Number(row.rank_start)
  if (Number.isFinite(explicit)) return explicit
  const matched = String(row.meta || row.title || '').match(/名次\s*(\d+)/)
  const parsed = matched ? Number(matched[1]) : Number.NaN
  return Number.isFinite(parsed) ? parsed : fallback
}

function getActivityRankRewardRows(
  section: FanxiuActivityRewardSection,
  activity: FanxiuActivityCard | null | undefined = selectedActivity.value,
) {
  return [...getActivityRuntimeScopedRewardRows(section, activity)].sort((left, right) => (
    String(left.source_activity_id ?? '').localeCompare(String(right.source_activity_id ?? ''))
    || getActivityRewardRankStart(left, 10 ** 9) - getActivityRewardRankStart(right, 10 ** 9)
    || String(left.row_key ?? '').localeCompare(String(right.row_key ?? ''))
  ))
}

function getActivityRankRewardBaselineRow(rows: FanxiuActivityRewardRow[], index: number) {
  const current = rows[index]
  const next = rows[index + 1]
  if (!current || !next) return null
  const currentSource = String(current.source_activity_id ?? '')
  const nextSource = String(next.source_activity_id ?? '')
  if (currentSource || nextSource) return currentSource === nextSource ? next : null
  return next
}

function activityRewardItemId(item: FanxiuGongfaLinkedItem) {
  return String(item.id ?? '').trim()
}

function getActivityRankRewardDeltaItems(rows: FanxiuActivityRewardRow[], index: number) {
  const row = rows[index]
  if (!row) return []
  const baseline = getActivityRankRewardBaselineRow(rows, index)
  const currentItems = row.reward_items ?? []
  const baselineItems = baseline?.reward_items ?? []
  const baselineCountById = new Map<string, number>()
  for (const item of baselineItems) {
    const id = activityRewardItemId(item)
    if (!id) continue
    baselineCountById.set(id, (baselineCountById.get(id) ?? 0) + linkedItemNumber(item.count))
  }
  const currentCountById = new Map<string, number>()
  for (const item of currentItems) {
    const id = activityRewardItemId(item)
    if (!id) continue
    currentCountById.set(id, (currentCountById.get(id) ?? 0) + linkedItemNumber(item.count))
  }
  const result: Array<FanxiuGongfaLinkedItem & { delta_value?: number }> = []
  const seen = new Set<string>()
  for (const item of currentItems) {
    const id = activityRewardItemId(item)
    if (!id || seen.has(id)) continue
    seen.add(id)
    const delta = (currentCountById.get(id) ?? 0) - (baselineCountById.get(id) ?? 0)
    if (!delta) continue
    result.push({ ...item, count: formatSignedActivityDelta(delta), delta_value: delta })
  }
  for (const item of baselineItems) {
    const id = activityRewardItemId(item)
    if (!id || seen.has(id) || currentCountById.has(id)) continue
    seen.add(id)
    const delta = -(baselineCountById.get(id) ?? 0)
    if (!delta) continue
    result.push({ ...item, count: formatSignedActivityDelta(delta), delta_value: delta })
  }
  return result
}

function formatSignedActivityDelta(value: number) {
  const sign = value > 0 ? '+' : '-'
  return `${sign}${formatChineseCompactNumber(Math.abs(value))}`
}

function getActivityRankRewardDeltaItemsForSection(
  section: FanxiuActivityRewardSection,
  index: number,
  activity: FanxiuActivityCard | null | undefined = selectedActivity.value,
) {
  return getActivityRankRewardDeltaItems(getActivityRankRewardRows(section, activity), index)
}

function getActivityChallengeLevelKey(sectionKey: string, level: { level_id?: string | number; source_level_id?: string | number }, index: number) {
  return `${sectionKey}-${level.source_level_id ?? level.level_id ?? index}`
}

function getActivityChallengeLevelTitle(level: { level_id?: string | number; name?: string }) {
  return String(level.name || (level.level_id ? `第${level.level_id}关` : '关卡'))
}

function getActivityChallengeLevelMeta(level: { stage?: string | number; layer?: string | number; reward_title?: string }) {
  return [
    level.stage ? `阶段 ${level.stage}` : '',
    level.layer ? `层 ${level.layer}` : '',
    level.reward_title || '',
  ].filter(Boolean).join(' / ')
}

function formatActivityChallengeItems(items: FanxiuGongfaLinkedItem[] | undefined) {
  return (items ?? []).map(item => `${item.name || item.id}${item.count ? `x${item.count}` : ''}`).join(' | ')
}

function getActivityChallengeRewardText(level: { clear_reward_text?: string; find_reward_text?: string; clear_rewards?: FanxiuGongfaLinkedItem[]; find_rewards?: FanxiuGongfaLinkedItem[] }, field: 'clear' | 'find') {
  if (field === 'clear') return level.clear_reward_text || formatActivityChallengeItems(level.clear_rewards)
  return level.find_reward_text || formatActivityChallengeItems(level.find_rewards)
}

type ActivityChallengeRewardItem = FanxiuGongfaLinkedItem & {
  rarity_rank?: string | number;
  rarity_total_count?: string | number;
  rarity_first_level_id?: string | number;
}

function getActivityChallengeThresholdKey(section: FanxiuActivityChallengeSection) {
  return `${selectedActivity.value?.id ?? 'activity'}:${section.key}`
}

function getActivityChallengeSelectedRank(section: FanxiuActivityChallengeSection) {
  const key = getActivityChallengeThresholdKey(section)
  const saved = activityChallengeThresholdRanks.value[key]
  if (Number.isFinite(saved) && saved > 0) return saved
  const fallback = Number(section.default_threshold_rank || section.rarity_stats?.[Math.min((section.rarity_stats?.length || 1) - 1, 9)]?.rarity_rank || 0)
  return Number.isFinite(fallback) && fallback > 0 ? fallback : 0
}

function setActivityChallengeSelectedRank(section: FanxiuActivityChallengeSection, value: string | number) {
  const rank = Number(value)
  if (!Number.isFinite(rank) || rank <= 0) return
  activityChallengeThresholdRanks.value = {
    ...activityChallengeThresholdRanks.value,
    [getActivityChallengeThresholdKey(section)]: rank,
  }
}

function getActivityChallengeRarityCards(section: FanxiuActivityChallengeSection) {
  return [...(section.rarity_stats ?? [])].sort((left, right) => (
    Number(left.total_count) - Number(right.total_count)
    || Number(left.first_level_id) - Number(right.first_level_id)
    || String(left.item_name || '').localeCompare(String(right.item_name || ''))
  ))
}

function getActivityChallengeLevelRangeParts(levelIds: Array<string | number>) {
  const ids = [...new Set(levelIds.map(levelId => Number(levelId)).filter(levelId => Number.isFinite(levelId) && levelId > 0))]
    .sort((left, right) => left - right)
  const ranges: string[] = []
  for (let index = 0; index < ids.length; index += 1) {
    const start = ids[index]
    let end = start
    while (index + 1 < ids.length && ids[index + 1] === end + 1) {
      index += 1
      end = ids[index]
    }
    ranges.push(start === end ? String(start) : `${start}-${end}`)
  }
  return ranges
}

function formatActivityChallengeLevelRanges(levelIds: Array<string | number>, compact = false) {
  const ranges = getActivityChallengeLevelRangeParts(levelIds)
  if (!ranges.length) return ''
  let visibleRanges = ranges
  if (compact && ranges.length > 6) {
    visibleRanges = [...ranges.slice(0, 3), '...', ...ranges.slice(-2)]
  }
  return `第${visibleRanges.join(',')}关`
}

function getActivityChallengeRarityLevelText(item: FanxiuActivityChallengeRarityStat, compact = false) {
  if (!compact && item.level_range_text) return item.level_range_text
  return formatActivityChallengeLevelRanges(item.level_ids ?? [], compact) || item.level_range_text || ''
}

function getActivityChallengeRarityCardMeta(item: FanxiuActivityChallengeRarityStat) {
  return getActivityChallengeRarityLevelText(item, true) || `出现 ${item.level_count} 关`
}

function getActivityChallengeRarityCardTitle(item: FanxiuActivityChallengeRarityStat) {
  return getActivityChallengeRarityItemName(item)
}

function getActivityChallengeRarityCountText(item: FanxiuActivityChallengeRarityStat) {
  return `x ${formatChineseCompactNumber(item.total_count)}`
}

function getActivityChallengeRarityItemId(item: FanxiuActivityChallengeRarityStat) {
  return String(item.item_id ?? '').trim()
}

function getActivityChallengeRarityItemName(item: FanxiuActivityChallengeRarityStat) {
  return cleanFanxiuPreview(item.item_name || item.item_id || '道具')
}

function getActivityChallengeRarityItemHref(item: FanxiuActivityChallengeRarityStat) {
  const itemId = getActivityChallengeRarityItemId(item)
  return itemId ? buildFanxiuResourceHref('item', itemId) : ''
}

function getActivityChallengeRarityIconUrl(item: FanxiuActivityChallengeRarityStat) {
  return getFanxiuResourceIconUrl(item.icon)
}

function isActivityChallengeRarityCardActive(section: FanxiuActivityChallengeSection, item: FanxiuActivityChallengeRarityStat) {
  return getActivityChallengeSelectedRank(section) === Number(item.rarity_rank)
}

function handleActivityChallengeRarityCardClick(event: MouseEvent, section: FanxiuActivityChallengeSection, item: FanxiuActivityChallengeRarityStat) {
  if (event.ctrlKey || event.metaKey) return
  event.preventDefault()
  setActivityChallengeSelectedRank(section, item.rarity_rank)
}

function isActivityChallengeRarityMode(section: FanxiuActivityChallengeSection) {
  return section.display_mode === 'rarity_threshold' && Boolean(section.rarity_stats?.length)
}

function isActivityChallengeRewardVisible(item: ActivityChallengeRewardItem, thresholdRank: number) {
  const rank = Number(item.rarity_rank)
  return Number.isFinite(rank) && rank > 0 && rank <= thresholdRank
}

function getActivityChallengeVisibleRewards(level: FanxiuActivityChallengeLevel, section: FanxiuActivityChallengeSection, field: 'clear' | 'find') {
  const items = (field === 'clear' ? level.clear_rewards : level.find_rewards) as ActivityChallengeRewardItem[] | undefined
  if (!isActivityChallengeRarityMode(section)) return items ?? []
  const thresholdRank = getActivityChallengeSelectedRank(section)
  return (items ?? []).filter(item => isActivityChallengeRewardVisible(item, thresholdRank))
}

function getActivityChallengeVisibleRewardText(level: FanxiuActivityChallengeLevel, section: FanxiuActivityChallengeSection, field: 'clear' | 'find') {
  return formatActivityChallengeItems(getActivityChallengeVisibleRewards(level, section, field))
}

function getActivityChallengeDisplayLevels(section: FanxiuActivityChallengeSection) {
  if (!isActivityChallengeRarityMode(section)) return section.levels
  return section.levels.filter(level => (
    getActivityChallengeVisibleRewards(level, section, 'clear').length
    || getActivityChallengeVisibleRewards(level, section, 'find').length
  ))
}

function getActivityChallengeCountText(section: FanxiuActivityChallengeSection) {
  const total = section.level_count || section.levels.length
  if (isActivityChallengeRarityMode(section)) return `${getActivityChallengeDisplayLevels(section).length} 个节点 / ${total} 关`
  return `${total} 关 · ${section.reward_item_count || 0} 项奖励`
}

function getActivityChallengeThresholdSummary(section: FanxiuActivityChallengeSection) {
  if (!isActivityChallengeRarityMode(section)) return ''
  const rank = getActivityChallengeSelectedRank(section)
  const item = (section.rarity_stats ?? []).find(stat => Number(stat.rarity_rank) === rank)
  if (!item) return ''
  return `当前显示稀缺度不低于「${item.item_name}」的奖励，统计口径：全关卡累计总量 ${item.total_count}，首次出现第 ${item.first_level_id ?? '-'} 关。`
}

function getActivityChallengeStageText(section: { stage_summary?: Array<{ stage?: string | number; level_count?: number }> }) {
  return (section.stage_summary ?? [])
    .map(item => `阶段 ${item.stage ?? '-'}：${item.level_count ?? 0}关`)
    .join(' / ')
}

interface ActivityGiftValueRow {
  key: string;
  title: string;
  priceText: string;
  price: number;
  quantity: number;
  quantityText: string;
  unitPriceText: string;
  limitText: string;
  limit: number;
  cumulativeText: string;
}

const ACTIVITY_PAY_PRICE_BY_ID: Record<string, number> = {
  '200001': 6,
  '200002': 18,
  '200003': 30,
  '200004': 68,
  '200005': 98,
  '200006': 128,
  '200007': 198,
  '200008': 198,
  '200009': 328,
  '200010': 488,
  '200011': 648,
  '300001': 6,
  '300002': 18,
  '300003': 30,
  '300004': 68,
  '300005': 98,
  '300006': 128,
  '300007': 198,
  '300008': 198,
  '300009': 328,
  '300010': 488,
  '300011': 648,
}

const ACTIVITY_GIFT_SIDE_RESOURCE_NAME_PATTERN = /(灵石|仙玉|元宝|天资丹|红包)/
const ACTIVITY_GIFT_SIDE_RESOURCE_IDS = new Set(['1', '1001', '9070095', '1102', '1103'])

function parseActivityGiftPayId(row: FanxiuActivityRewardRow) {
  const source = [row.meta, ...(row.costs ?? [])].filter(Boolean).join(' ')
  return source.match(/(?:付费\s*)?(\d{6})/)?.[1] || ''
}

function parseActivityGiftLimit(row: FanxiuActivityRewardRow) {
  const source = String(row.meta || '')
  const match = source.match(/次数\s*(\d+(?:\.\d+)?)/)
  if (!match) return 0
  const value = Number(match[1])
  return Number.isFinite(value) ? value : 0
}

function linkedItemNumber(value: unknown) {
  const numberValue = Number(value)
  return Number.isFinite(numberValue) ? numberValue : 0
}

function isActivityGiftSideResource(item: { id?: string | number; name?: string }) {
  const id = String(item.id ?? '').trim()
  const name = String(item.name ?? '').trim()
  return ACTIVITY_GIFT_SIDE_RESOURCE_IDS.has(id) || ACTIVITY_GIFT_SIDE_RESOURCE_NAME_PATTERN.test(name)
}

function getActivityGiftCoreItemId(section: FanxiuActivityRewardSection) {
  const counts = new Map<string, { count: number; total: number }>()
  for (const row of section.rows ?? []) {
    for (const item of row.reward_items ?? []) {
      if (!item.id || isActivityGiftSideResource(item)) continue
      const id = String(item.id)
      const current = counts.get(id) ?? { count: 0, total: 0 }
      current.count += 1
      current.total += linkedItemNumber(item.count)
      counts.set(id, current)
    }
  }
  return [...counts.entries()]
    .sort((left, right) => right[1].count - left[1].count || right[1].total - left[1].total)[0]?.[0] || ''
}

function getActivityGiftPrice(row: FanxiuActivityRewardRow) {
  const payId = parseActivityGiftPayId(row)
  if (payId && ACTIVITY_PAY_PRICE_BY_ID[payId] !== undefined) return ACTIVITY_PAY_PRICE_BY_ID[payId]
  const spiritStone = (row.reward_items ?? []).find(item => String(item.id ?? '') === '1' || String(item.name ?? '') === '灵石')
  const count = linkedItemNumber(spiritStone?.count)
  return count > 0 ? count / 10 : 0
}

function getActivityGiftCoreQuantity(row: FanxiuActivityRewardRow, coreItemId: string) {
  const rawQuantity = (row.raw_rewards ?? []).reduce((sum, reward) => {
    const match = String(reward || '').match(/^Item\|([^_|\s]+)_(\d+(?:\.\d+)?)$/)
    if (!match || match[1] !== coreItemId) return sum
    return sum + linkedItemNumber(match[2])
  }, 0)
  if (rawQuantity > 0) return rawQuantity
  return (row.reward_items ?? [])
    .filter(item => String(item.id ?? '') === coreItemId)
    .reduce((sum, item) => sum + linkedItemNumber(item.count), 0)
}

function formatActivityGiftNumber(value: number, digits = 2) {
  if (!Number.isFinite(value)) return '-'
  if (Math.abs(value - Math.round(value)) < 0.000001) return String(Math.round(value))
  return value.toFixed(digits).replace(/\.?0+$/, '')
}

function getActivityRewardRowCrossGroupDay(row: FanxiuActivityRewardRow) {
  const match = String(row.condition || '').match(/CrossGroupDay\|([^_,|]+)_([^,|]+)/)
  return match ? { group: match[1], day: match[2] } : null
}

function parseActivityOpenDateMs(value: string) {
  const match = value.match(/^(\d{4})(\d{2})(\d{2})$/)
  if (!match) return null
  return makeActivityDateTimeMs(`${match[1]}-${match[2]}-${match[3]}`, '00:00:00')
}

function getActivityRewardOpenPredicates(row: FanxiuActivityRewardRow) {
  const condition = String(row.condition || '')
  const matches = condition.matchAll(/ActivityIdOpen(Before|After)\|([^_;,|]+)_(\d{8})/g)
  return Array.from(matches)
    .map(match => ({
      direction: match[1],
      activityId: match[2],
      thresholdMs: parseActivityOpenDateMs(match[3]),
    }))
    .filter(item => item.thresholdMs !== null)
}

function getActivityRuntimeStartMs(activity: FanxiuActivityCard | null | undefined) {
  const runtimeRows = getActivityWorldlineRows(activity)
  const starts = runtimeRows
    .map(row => normalizeWorldlineMs(row.startTime))
    .filter((value): value is number => value !== null)
  if (starts.length) return Math.min(...starts)
  const range = pickActivityScheduleRange(buildParsedActivityHints(activity as FanxiuActivitySearchItem))
  return range?.startHint.ms ?? null
}

function activityRewardRowMatchesRuntimeOpenDate(
  row: FanxiuActivityRewardRow,
  activity: FanxiuActivityCard | null | undefined,
) {
  const predicates = getActivityRewardOpenPredicates(row)
  if (!predicates.length) return true
  const startMs = getActivityRuntimeStartMs(activity)
  if (startMs === null) return true
  return predicates.some(predicate => {
    const threshold = predicate.thresholdMs ?? 0
    return predicate.direction === 'Before' ? startMs < threshold : startMs >= threshold
  })
}

function activityRewardRowMatchesRuntimeRange(
  row: FanxiuActivityRewardRow,
  activity: FanxiuActivityCard | null | undefined,
) {
  const runtimeRows = getActivityWorldlineRows(activity)
  if (!runtimeRows.length) return true
  const serverDayStart = Number(row.server_day_start)
  const serverDayEnd = Number(row.server_day_end)
  if (Number.isFinite(serverDayStart) || Number.isFinite(serverDayEnd)) {
    const matched = runtimeRows.some(runtime => {
      const openServerMs = normalizeWorldlineMs(activityWorldlineSchedule.value?.openServerTime)
      const startMs = normalizeWorldlineMs(runtime.startTime)
      const day = openServerMs !== null && startMs !== null
        ? Math.floor((startMs - openServerMs) / 86400000) + 1
        : Number(runtime.daoNian)
      if (!Number.isFinite(day) || day <= 0) return true
      return (!Number.isFinite(serverDayStart) || day >= serverDayStart)
        && (!Number.isFinite(serverDayEnd) || day <= serverDayEnd)
    })
    if (!matched) return false
  }

  const levelStart = Number(row.world_level_start)
  const levelEnd = Number(row.world_level_end)
  if (Number.isFinite(levelStart) || Number.isFinite(levelEnd)) {
    const matched = runtimeRows.some(runtime => {
      const level = Number(runtime.avgWorldLevel)
      if (!Number.isFinite(level) || level <= 0) return true
      return (!Number.isFinite(levelStart) || level >= levelStart)
        && (!Number.isFinite(levelEnd) || level <= levelEnd)
    })
    if (!matched) return false
  }
  return true
}

function getActivityRuntimeScopedRewardRows(
  section: FanxiuActivityRewardSection,
  activity: FanxiuActivityCard | null | undefined,
) {
  const rows = (section.rows ?? [])
    .filter(row => activityRewardRowMatchesRuntimeOpenDate(row, activity))
    .filter(row => activityRewardRowMatchesRuntimeRange(row, activity))
  const runtimeRows = getActivityWorldlineRows(activity)
  if (!runtimeRows.length || !rows.some(row => getActivityRewardRowCrossGroupDay(row))) return rows

  const hasCrossRuntime = runtimeRows.some(row => /Cross/i.test(String(row.class || '')))
  if (!hasCrossRuntime) {
    return rows.filter(row => !getActivityRewardRowCrossGroupDay(row))
  }

  const runtimeGroups = new Set(
    runtimeRows
      .map(row => String(row.crossGroup ?? '').trim())
      .filter(Boolean),
  )
  if (!runtimeGroups.size) return rows
  const matchedRows = rows.filter(row => {
    const cross = getActivityRewardRowCrossGroupDay(row)
    return cross && runtimeGroups.has(cross.group)
  })
  return matchedRows.length ? matchedRows : rows.filter(row => !getActivityRewardRowCrossGroupDay(row))
}

function getActivityGiftValueRows(
  section: FanxiuActivityRewardSection,
  activity: FanxiuActivityCard | null | undefined = selectedActivity.value,
): ActivityGiftValueRow[] {
  if (section.key !== 'gift' && !/礼包/.test(section.title || '')) return []
  const coreItemId = getActivityGiftCoreItemId(section)
  if (!coreItemId) return []
  const rows = getActivityRuntimeScopedRewardRows(section, activity)
    .map((row, index) => {
      const quantity = getActivityGiftCoreQuantity(row, coreItemId)
      if (quantity <= 0) return null
      const price = getActivityGiftPrice(row)
      const limit = parseActivityGiftLimit(row)
      const title = getActivityRewardRowTitle(row, index)
      return {
        key: `${row.source || ''}-${row.row_key || ''}-${index}`,
        title,
        price,
        priceText: price > 0 ? formatActivityGiftNumber(price, 2) : '免费',
        quantity,
        quantityText: formatActivityGiftNumber(quantity, 2),
        unitPriceText: price > 0 ? (price / quantity).toFixed(2) : '免费',
        limit,
        limitText: limit > 0 ? formatActivityGiftNumber(limit, 2) : '无限',
      }
    })
    .filter((row): row is Omit<ActivityGiftValueRow, 'cumulativeText'> => Boolean(row))
    .sort((left, right) => left.price - right.price || left.quantity - right.quantity || left.title.localeCompare(right.title))
  const visibleRows: Array<Omit<ActivityGiftValueRow, 'cumulativeText'>> = []
  const visibleKeys = new Set<string>()
  for (const row of rows) {
    const key = [
      row.title,
      row.priceText,
      row.quantityText,
      row.unitPriceText,
      row.limitText,
    ].join('::')
    if (visibleKeys.has(key)) continue
    visibleKeys.add(key)
    visibleRows.push(row)
  }

  let cumulativeQuantity = 0
  let cumulativePrice = 0
  return visibleRows.map(row => {
    if (row.price <= 0) {
      return {
        ...row,
        cumulativeText: row.limit > 0
          ? `${formatActivityGiftNumber(row.quantity * row.limit, 2)}抽 / 0元`
          : '∞抽 / 0元',
      }
    }
    if (row.limit > 0) {
      cumulativeQuantity += row.quantity * row.limit
      cumulativePrice += row.price * row.limit
    } else {
      cumulativeQuantity = Infinity
      cumulativePrice = Infinity
    }
    return {
      ...row,
      cumulativeText: Number.isFinite(cumulativeQuantity) && Number.isFinite(cumulativePrice)
        ? `${formatActivityGiftNumber(cumulativeQuantity, 2)}抽 / ${formatActivityGiftNumber(cumulativePrice, 2)}元`
        : '∞抽 / ∞元',
    }
  })
}

function getActivityLinkedItems(activity: FanxiuActivityCard | null | undefined) {
  return (activity?.reward_sections ?? []).flatMap(section => (
    section.rows ?? []
  ).flatMap(row => row.reward_items ?? []))
}

function getGongfaSkillTypeNames(item: FanxiuGongfaSearchItem | FanxiuGongfaCard | null | undefined) {
  const searchItem = item as FanxiuGongfaSearchItem | null | undefined
  const card = item as FanxiuGongfaCard | null | undefined
  return uniqueLabels([
    ...(searchItem?.skill_type_names ?? []),
    card?.skill_type_name,
    ...(card?.skills ?? []).map(skill => skill.type_name),
  ]).slice(0, 3)
}

function getGongfaMetaTail(item: FanxiuGongfaSearchItem | FanxiuGongfaCard | null | undefined) {
  return [
    ...getGongfaSkillTypeNames(item),
    formatCountLabel(item?.skill_count, '技能'),
    getProgressionSummary(item),
  ].filter(Boolean).join(' · ')
}

function getSkillQualityLabel(skill: FanxiuGongfaSkill | null | undefined) {
  const qualityName = String(skill?.quality_name || skill?.quality_tab || '').trim()
  if (qualityName) return qualityName
  if (skill?.quality === null || skill?.quality === undefined || skill?.quality === '') return ''
  return `品质 ${skill.quality}`
}

function getSkillMeta(skill: FanxiuGongfaSkill | null | undefined) {
  return uniqueLabels([
    skill?.pin ? `${skill.pin}阶` : '',
    skill?.type_name,
    skill?.sub_type_name,
    getSkillQualityLabel(skill),
  ]).join(' / ')
}

function getCardDescriptionText(card: FanxiuGongfaCard | null | undefined) {
  return String(card?.description_rich || card?.description || '').trim()
}

function getSkillText(skill: FanxiuGongfaSkill | null | undefined) {
  if (!skill) return ''
  return String(
    skill.describe_rich
    || skill.describe
    || skill.effect_describe_rich
    || skill.effect_describe
    || skill.additional_describe_rich
    || skill.additional_describe
    || '',
  ).trim()
}

function getSkillSections(skill: FanxiuGongfaSkill | null | undefined) {
  if (!skill) return []
  if ((skill.describe_rich || skill.describe) && skill.describe_sections?.length) {
    const sections = splitProgressionSectionsFromText(skill.describe, skill.describe_rich, skill.describe_sections)
    return sections.length ? sections : skill.describe_sections
  }
  if ((skill.effect_describe_rich || skill.effect_describe) && skill.effect_describe_sections?.length) {
    const sections = splitProgressionSectionsFromText(skill.effect_describe, skill.effect_describe_rich, skill.effect_describe_sections)
    return sections.length ? sections : skill.effect_describe_sections
  }
  if ((skill.additional_describe_rich || skill.additional_describe) && skill.additional_describe_sections?.length) {
    const sections = splitProgressionSectionsFromText(skill.additional_describe, skill.additional_describe_rich, skill.additional_describe_sections)
    return sections.length ? sections : skill.additional_describe_sections
  }
  return []
}

function getSkillTitle(skill: FanxiuGongfaSkill, index: number) {
  return String(skill.skill_name || skill.name || skill.id || `技能 ${index + 1}`)
}

function getProgressionDisplayItems(row: FanxiuGongfaProgressionRow | null | undefined) {
  return getDisplayLinkedItems(row?.consume_items)
}

function getProgressionConsumeSignature(row: FanxiuGongfaProgressionRow | null | undefined) {
  return progressionConsumeSignature(getDisplayLinkedItems(row?.consume_items))
}

function shouldShowProgressionItems(row: FanxiuGongfaProgressionRow, index: number) {
  const signature = getProgressionConsumeSignature(row)
  if (!signature) return false
  const previous = selectedProgressionRows.value[index - 1]
  return signature !== getProgressionConsumeSignature(previous)
}

const ITEM_EFFECT_STAGE_PREFIX_RE = /^([零〇一二三四五六七八九十百千万\d]+)阶[:：]\s*/
const itemEffectCompressionCache = new WeakMap<FanxiuItemEffectDetail, ItemEffectCompressedDetail | null>()
const CHINESE_NUMERAL_VALUES: Record<string, number> = {
  零: 0,
  '〇': 0,
  一: 1,
  二: 2,
  三: 3,
  四: 4,
  五: 5,
  六: 6,
  七: 7,
  八: 8,
  九: 9,
}
const CHINESE_NUMERAL_UNITS: Record<string, number> = {
  十: 10,
  百: 100,
  千: 1000,
  万: 10000,
}

function parseChineseStageNumber(value: string) {
  const text = value.trim()
  if (/^\d+$/.test(text)) return Number(text)
  if (!text) return null

  let total = 0
  let section = 0
  let number = 0
  for (const char of text) {
    const digit = CHINESE_NUMERAL_VALUES[char]
    if (digit !== undefined) {
      number = digit
      continue
    }
    const unit = CHINESE_NUMERAL_UNITS[char]
    if (unit === undefined) return null
    if (unit === 10000) {
      total += (section + number) * unit
      section = 0
      number = 0
      continue
    }
    section += (number || 1) * unit
    number = 0
  }
  return total + section + number
}

function getItemEffectDetailText(detail: FanxiuItemEffectDetail | null | undefined) {
  return String(detail?.description || detail?.plain_description || '').trim()
}

function normalizeItemEffectFormulaText(value: string) {
  return value.replace(/%{2,}/g, '%')
}

function parseItemEffectStageBlocks(text: string) {
  const introLines: string[] = []
  const stageBlocks: ItemEffectStageBlock[] = []
  let currentStage: { stage: number; title: string; bodyLines: string[] } | null = null

  const pushCurrentStage = () => {
    if (!currentStage) return true
    const body = normalizeItemEffectFormulaText(currentStage.bodyLines.join('\n').trim())
    if (!body) return null
    stageBlocks.push({
      stage: currentStage.stage,
      title: currentStage.title,
      body,
      tokens: getNumericTokens(body),
    })
    return true
  }

  for (const line of text.split(/\n/)) {
    const match = line.match(ITEM_EFFECT_STAGE_PREFIX_RE)
    if (!match) {
      if (currentStage) currentStage.bodyLines.push(line)
      else introLines.push(line)
      continue
    }

    if (!pushCurrentStage()) return null
    const stage = parseChineseStageNumber(match[1])
    if (!stage || !Number.isFinite(stage)) return null
    currentStage = {
      stage,
      title: `${match[1]}阶`,
      bodyLines: [line.slice(match[0].length)],
    }
  }

  if (!pushCurrentStage()) return null
  if (!stageBlocks.length) return null
  const introParts = splitProgressionParagraphs(introLines.join('\n').trim())
  return { introParts, stageBlocks }
}

function getItemEffectFormulaSignature(block: ItemEffectStageBlock) {
  return getProgressionParagraphTemplateSignature(block.body)
}

function buildItemEffectFormulaGroup(blocks: ItemEffectStageBlock[]): ItemEffectFormulaGroup | null {
  if (blocks.length < 3) return null
  const stages = blocks.map(block => block.stage)
  const stageStep = stages[1] - stages[0]
  if (!Number.isFinite(stageStep) || nearlyEqual(stageStep, 0)) return null
  if (!stages.every((stage, index) => index === 0 || nearlyEqual(stage - stages[index - 1], stageStep))) return null

  const firstTokens = blocks[0].tokens
  if (!firstTokens.length) return null
  if (blocks.some(block => block.tokens.length !== firstTokens.length)) return null

  const varyingIndexes: number[] = []
  for (let tokenIndex = 0; tokenIndex < firstTokens.length; tokenIndex += 1) {
    const suffix = firstTokens[tokenIndex].suffix
    if (blocks.some(block => block.tokens[tokenIndex].suffix !== suffix)) return null
    const values = blocks.map(block => block.tokens[tokenIndex].value)
    if (values.every(value => nearlyEqual(value, values[0]))) continue
    const formula = buildLinearFormula(stages, values, 'N')
    if (!formula) return null
    varyingIndexes.push(tokenIndex)
  }

  const text = varyingIndexes.length
    ? buildProgressionStepFormulaText(
        blocks[0].body,
        blocks.map(block => block.tokens),
        varyingIndexes,
        'N',
        stages,
      )
    : blocks[0].body
  if (!text) return null

  const start = stages[0]
  const end = stages[stages.length - 1]
  const rangeLabel = nearlyEqual(stageStep, 1)
    ? `N=${formatFormulaNumber(start)}-${formatFormulaNumber(end)}阶`
    : `N=${formatFormulaNumber(start)}-${formatFormulaNumber(end)}阶，每${formatFormulaNumber(stageStep)}阶`
  return {
    kind: 'formula',
    key: `${start}-${end}-${getItemEffectFormulaSignature(blocks[0])}`,
    rangeLabel,
    countLabel: varyingIndexes.length ? `${blocks.length}阶公式` : `${blocks.length}阶同值`,
    text,
  }
}

function buildItemEffectRawGroup(block: ItemEffectStageBlock): ItemEffectFormulaGroup {
  return {
    kind: 'raw',
    key: `raw-${block.stage}-${getItemEffectFormulaSignature(block)}`,
    rangeLabel: block.title,
    countLabel: '原文',
    text: block.body,
  }
}

function buildItemEffectFormulaGroups(blocks: ItemEffectStageBlock[]) {
  const groups: ItemEffectFormulaGroup[] = []
  const usedIndexes = new Set<number>()
  const signatures = blocks.map(block => getItemEffectFormulaSignature(block))
  let index = 0
  while (index < blocks.length) {
    if (usedIndexes.has(index)) {
      index += 1
      continue
    }
    const signature = signatures[index]
    let end = index + 1
    while (end < blocks.length && !usedIndexes.has(end) && signatures[end] === signature) {
      end += 1
    }
    let group: ItemEffectFormulaGroup | null = null
    let candidateIndexes: number[] = []

    for (let candidateEnd = end; candidateEnd >= index + 3; candidateEnd -= 1) {
      const adjacentIndexes = Array.from({ length: candidateEnd - index }, (_, offset) => index + offset)
      const candidateGroup = buildItemEffectFormulaGroup(adjacentIndexes.map(blockIndex => blocks[blockIndex]))
      if (!candidateGroup) continue
      group = candidateGroup
      candidateIndexes = adjacentIndexes
      break
    }

    if (!group) {
      const nonAdjacentIndexes = blocks
        .map((block, blockIndex) => ({ block, blockIndex }))
        .filter(item => item.blockIndex >= index && !usedIndexes.has(item.blockIndex) && signatures[item.blockIndex] === signature)
        .map(item => item.blockIndex)
      group = buildItemEffectFormulaGroup(nonAdjacentIndexes.map(blockIndex => blocks[blockIndex]))
      candidateIndexes = group ? nonAdjacentIndexes : []
    }

    if (!group) {
      groups.push(buildItemEffectRawGroup(blocks[index]))
      usedIndexes.add(index)
      index += 1
      continue
    }
    groups.push(group)
    candidateIndexes.forEach(blockIndex => usedIndexes.add(blockIndex))
    index = candidateIndexes.length && candidateIndexes.every((blockIndex, offset) => blockIndex === index + offset)
      ? index + candidateIndexes.length
      : index + 1
  }
  return groups
}

function getCompressedItemEffectDetail(detail: FanxiuItemEffectDetail | null | undefined) {
  if (detail?.kind !== 'spiritual_body') return null
  if (itemEffectCompressionCache.has(detail)) return itemEffectCompressionCache.get(detail) ?? null
  const text = getItemEffectDetailText(detail)
  if (!text) {
    itemEffectCompressionCache.set(detail, null)
    return null
  }
  const parsed = parseItemEffectStageBlocks(text)
  if (!parsed) {
    itemEffectCompressionCache.set(detail, null)
    return null
  }
  const { introParts, stageBlocks } = parsed

  if (stageBlocks.length < 3) {
    itemEffectCompressionCache.set(detail, null)
    return null
  }
  const groups = buildItemEffectFormulaGroups(stageBlocks)
  if (!groups.some(group => group.kind === 'formula')) {
    itemEffectCompressionCache.set(detail, null)
    return null
  }
  const compressed = { introParts, groups }
  itemEffectCompressionCache.set(detail, compressed)
  return compressed
}

function isCompressedItemEffectDetail(detail: FanxiuItemEffectDetail | null | undefined) {
  return Boolean(getCompressedItemEffectDetail(detail))
}

function renderInheritedBadgeContent(badge: ProgressionInheritedBadge) {
  return badge.html || renderFanxiuText(badge.title)
}

function getFeatureLinkTitle(row: FanxiuGongfaProgressionRow) {
  const link = row.feature_link
  if (!link) return ''
  const configTitle = [link.config_descriptions, link.timelines].filter(Boolean).join(' / ')
  return configTitle || `Feature ${link.feature || row.feature || ''}`.trim()
}

function getFeatureLinkStatus(row: FanxiuGongfaProgressionRow) {
  const link = row.feature_link
  if (!link) return ''
  if (link.config_descriptions || link.timelines || link.effect_paths) {
    return '客户端动作配置'
  }
  return '未找到客户端动作配置'
}

function getFeatureLinkEffects(row: FanxiuGongfaProgressionRow) {
  return splitFanxiuList(row.feature_link?.effect_paths, 5)
}

function getProgressionSummary(item: { progression_counts?: Record<string, number> } | null | undefined) {
  const counts = item?.progression_counts ?? {}
  return PROGRESSION_ORDER
    .filter(key => counts[key])
    .slice(0, 3)
    .map(key => `${PROGRESSION_LABELS[key] ?? key} ${counts[key]}`)
    .join(' · ')
}

const escapeHtml = escapeFanxiuHtml

function renderFanxiuTextSegment(value: string) {
  return renderFanxiuRichText(value, wikiLinkTargetsByFirstChar.value)
}

function renderFanxiuText(value: string, options: { mapColors?: boolean; tone?: 'dark' | 'light' } = {}) {
  const colorMap = options.tone === 'light' ? lightRichColorMap : richColorMap
  const raw = String(value || '')
  const tagRe = /<color=(#[0-9a-fA-F]{3,8})>|<\/color>|<size=([0-9]{1,3})>|<\/size>/g
  let output = ''
  let lastIndex = 0
  for (const match of raw.matchAll(tagRe)) {
    output += renderFanxiuTextSegment(raw.slice(lastIndex, match.index))
    if (match[1]) {
      const color = match[1]
      const mapped = options.mapColors === false ? color : colorMap[String(color).toLowerCase()] ?? color
      output += `<span class="wiki-rich-color" style="color:${escapeHtml(mapped)}">`
    } else if (match[0] === '</color>') {
      output += '</span>'
    } else if (match[2]) {
      output += '<span>'
    } else {
      output += '</span>'
    }
    lastIndex = (match.index ?? 0) + match[0].length
  }
  output += renderFanxiuTextSegment(raw.slice(lastIndex))
  return output.replace(/\n/g, '<br>')
}

type FacetOption = (
  FanxiuGongfaQualityPartOption |
  FanxiuGongfaSkillTypeOption |
  FanxiuItemQualityOption |
  FanxiuActivityOption
) & {
  rich_label?: string;
  color?: string;
  quality_color?: string;
}

function normalizeCssColor(value: unknown) {
  const text = String(value ?? '').trim()
  if (!text) return ''
  if (text.startsWith('#')) return text
  return /^[0-9a-fA-F]{3,8}$/.test(text) ? `#${text}` : text
}

function getFacetOptionLabel(option: FacetOption) {
  return String(option.rich_label || option.label || option.value || '')
}

function getFacetOptionStyle(option: FacetOption) {
  const color = normalizeCssColor(option.color || option.quality_color)
  return color ? { '--facet-option-color': color } : undefined
}

function renderFacetOptionLabel(option: FacetOption) {
  return renderFanxiuText(getFacetOptionLabel(option), { mapColors: false })
}

function isFacetOptionDisabled(option: FacetCountOption, activeValue: string) {
  return option.count <= 0 && activeValue !== option.value
}

function isFacetRowExpanded(rowKey: string) {
  return Boolean(expandedFacetRows.value[rowKey])
}

function getDisplayableFacetOptions<T extends FacetCountOption>(options: T[], activeValue = '') {
  return options.filter(option => option.count > 0 || option.value === activeValue)
}

function getVisibleFacetOptions<T extends FacetCountOption>(rowKey: string, options: T[], activeValue = '') {
  const displayableOptions = getDisplayableFacetOptions(options, activeValue)
  if (displayableOptions.length <= FACET_OPTION_DISPLAY_LIMIT || isFacetRowExpanded(rowKey)) return displayableOptions
  const visible = displayableOptions.slice(0, FACET_OPTION_DISPLAY_LIMIT)
  if (activeValue && !visible.some(option => option.value === activeValue)) {
    const activeOption = displayableOptions.find(option => option.value === activeValue)
    if (activeOption) return [...visible, activeOption]
  }
  return visible
}

function getFacetHiddenCount(options: FacetCountOption[], activeValue = '') {
  return Math.max(0, getDisplayableFacetOptions(options, activeValue).length - FACET_OPTION_DISPLAY_LIMIT)
}

function shouldShowFacetToggle(rowKey: string, options: FacetCountOption[], activeValue = '') {
  return getDisplayableFacetOptions(options, activeValue).length > FACET_OPTION_DISPLAY_LIMIT || isFacetRowExpanded(rowKey)
}

function getFacetToggleLabel(rowKey: string, options: FacetCountOption[], activeValue = '') {
  return isFacetRowExpanded(rowKey) ? '收起' : `更多 ${getFacetHiddenCount(options, activeValue)}`
}

function toggleFacetRow(rowKey: string) {
  expandedFacetRows.value = {
    ...expandedFacetRows.value,
    [rowKey]: !isFacetRowExpanded(rowKey),
  }
  persistPageConfig()
}

function getHomeMakeStaticSectionTitle(row: FanxiuGongfaHomeMakeStaticDetailRow) {
  if (row.section === 'main_description') return '描述'
  if (row.section === 'main_effect') return '主词条'
  if (row.section === 'side_effect') return '副词条'
  return row.section || '效果'
}

function getHomeMakeStaticRowMeta(row: FanxiuGongfaHomeMakeStaticDetailRow) {
  const values = [
    row.active_state === 'base' ? '基础' : row.active_state === 'active' ? '已激活' : row.active_state,
    row.effect_id ? `Effect ${row.effect_id}` : '',
  ]
  return values.filter(Boolean).join(' / ')
}

function getHomeMakeBuffTiming(group: FanxiuGongfaHomeMakeBuffParameterGroup) {
  return [group.duration_seconds, group.periodic_seconds].filter(Boolean).join(' / ')
}

function getHomeMakeBuffCategoryLabel(value: string) {
  const labels: Record<string, string> = {
    damage: '伤害',
    recovery: '恢复',
    attribute_gain: '增益',
    attribute_debuff: '削弱',
    summon_or_auxiliary: '召唤',
    periodic_or_triggered: '周期',
    control_or_state: '状态',
    display_or_unknown: '展示',
  }
  return String(value || '')
    .split(',')
    .map(part => labels[part] ?? part)
    .filter(Boolean)
    .join(' / ')
}

function getHomeMakeBuffTags(group: FanxiuGongfaHomeMakeBuffParameterGroup) {
  const tags = [
    getHomeMakeBuffCategoryLabel(group.desc_category),
    group.buff_type && group.buff_type !== 'empty' ? group.buff_type : '',
    getHomeMakeBuffTiming(group),
    group.layer ? `层 ${group.layer}` : '',
    group.populated_parameter_fields ? '关联技能' : '',
  ]
  return tags.filter(Boolean).slice(0, 6)
}

function getHomeMakeBuffSearchText(group: FanxiuGongfaHomeMakeBuffParameterGroup) {
  const linkText = (group.links ?? [])
    .flatMap(link => [
      getHomeMakeBuffLinkLabel(link),
      getHomeMakeBuffLinkMeta(link),
      link.target_description,
      link.target_id,
      link.token,
      link.source_file,
    ])
    .join(' ')
  return [
    group.buff_name,
    group.gongfa_names,
    group.side_jie_names,
    cleanFanxiuDisplayText(group.buff_desc),
    getHomeMakeBuffTags(group).join(' '),
    group.matching_buff_ids,
    group.populated_parameter_fields,
    linkText,
  ]
    .filter(Boolean)
    .join(' ')
}

function getHomeMakeFormulaTags(group: FanxiuGongfaHomeMakeXianShuFormulaGroup) {
  return [
    group.rows ? `${group.rows} 阶` : '',
    group.star_rows ? `${group.star_rows} 星级行` : '',
    group.feature_group ? `FG ${group.feature_group}` : '',
    group.gongfa_names,
  ]
    .filter(Boolean)
    .slice(0, 6)
}

function getHomeMakeFormulaSearchText(group: FanxiuGongfaHomeMakeXianShuFormulaGroup) {
  return [
    group.feature_group,
    group.side_feature_names,
    group.buff_names,
    group.gongfa_ids,
    group.gongfa_names,
    cleanFanxiuDisplayText(group.sample_rendered_plain),
    getHomeMakeFormulaTags(group).join(' '),
  ]
    .filter(Boolean)
    .join(' ')
}

function splitSpecialFazeTokens(value: string | undefined) {
  return String(value || '')
    .split(/[、;,]/)
    .map(part => part.trim())
    .filter(Boolean)
}

function getSpecialFazeEffectTags(effect: FanxiuGongfaSpecialFazeEffectType) {
  return [
    effect.effect_type ? `Type ${effect.effect_type}` : '',
    effect.stage_count ? `${effect.stage_count} 阶` : '',
    effect.effect_id_count ? `${effect.effect_id_count} 效果` : '',
  ].filter(Boolean)
}

function getSpecialFazeReasonTags(reason: FanxiuGongfaSpecialFazeReason) {
  return [
    reason.reason ? `Reason ${reason.reason}` : '',
    reason.stage_count ? `${reason.stage_count} 阶` : '',
    reason.effect_types ? `Type ${reason.effect_types}` : '',
  ].filter(Boolean)
}

function getSpecialFazeStageTags(stage: FanxiuGongfaSpecialFazeStage) {
  return [
    stage.stage,
    stage.faze_id ? `Faze ${stage.faze_id}` : '',
    stage.effect_type ? `Type ${stage.effect_type}` : '',
    stage.tip_codes ? `Reason ${stage.tip_codes}` : '',
  ].filter(Boolean)
}

function getHomeMakeBuffLinkLabel(link: FanxiuGongfaHomeMakeBuffParameterLink) {
  return link.target_name || link.target_id || link.token || link.target_table
}

function getHomeMakeBuffLinkMeta(link: FanxiuGongfaHomeMakeBuffParameterLink) {
  const tableLabels: Record<string, string> = {
    'Renjie-GongfaJie': '重数',
    GongfaSkill: '技能',
    lua_file: '表现文件',
  }
  return tableLabels[link.target_table] ?? link.target_table
}

function getHomeMakeBuffLinkGongfaId(link: FanxiuGongfaHomeMakeBuffParameterLink) {
  return String(link.target_gongfa_id || '').trim()
}

function canNavigateHomeMakeBuffLink(link: FanxiuGongfaHomeMakeBuffParameterLink) {
  return Boolean(getHomeMakeBuffLinkGongfaId(link))
}

async function navigateHomeMakeBuffLink(link: FanxiuGongfaHomeMakeBuffParameterLink) {
  const gongfaId = getHomeMakeBuffLinkGongfaId(link)
  if (!gongfaId) return
  homeMakeBuffParameterQuery.value = ''
  homeMakeFormulaQuery.value = ''
  activeTab.value = 'gongfa'
  selectedId.value = gongfaId
  selectedCard.value = null
  query.value = gongfaId
  gongfaQualityGradeFilter.value = ''
  gongfaQualityFamilyFilter.value = ''
  gongfaSkillTypeFilter.value = ''
  page.value = 1
  await loadGongfaCards({ keepSelection: true })
}

function getHomeMakeBuffLinkTitle(link: FanxiuGongfaHomeMakeBuffParameterLink) {
  return [link.target_description, link.source_file].filter(Boolean).join('\n')
}

function clearHomeMakeStaticDetail() {
  homeMakeStaticDetailRequestSeq += 1
  homeMakeBuffParameterSemanticsRequestSeq += 1
  homeMakeFormulaCatalogRequestSeq += 1
  specialFazeCatalogRequestSeq += 1
  selectedHomeMakeStaticDetail.value = null
  selectedHomeMakeBuffParameterSemantics.value = null
  selectedHomeMakeXianShuFormulaCatalog.value = null
  selectedSpecialFazeCatalog.value = null
  loadingHomeMakeStaticDetail.value = false
  loadingHomeMakeBuffParameterSemantics.value = false
  loadingHomeMakeFormulaCatalog.value = false
  loadingSpecialFazeCatalog.value = false
}

async function loadHomeMakeStaticDetail(gongfaId: string | number) {
  const nextId = String(gongfaId)
  const requestSeq = ++homeMakeStaticDetailRequestSeq
  selectedHomeMakeStaticDetail.value = null
  const cached = gongfaHomeMakeStaticDetailCache.get(nextId)
  if (cached !== undefined) {
    selectedHomeMakeStaticDetail.value = cached
    loadingHomeMakeStaticDetail.value = false
    return
  }

  loadingHomeMakeStaticDetail.value = true
  try {
    const response = await getFanxiuGongfaHomeMakeStaticDetail(nextId, { include_inactive: false })
    if (requestSeq !== homeMakeStaticDetailRequestSeq) return
    gongfaHomeMakeStaticDetailCache.set(nextId, response)
    selectedHomeMakeStaticDetail.value = response
  } catch (error) {
    if (requestSeq !== homeMakeStaticDetailRequestSeq) return
    gongfaHomeMakeStaticDetailCache.set(nextId, null)
    selectedHomeMakeStaticDetail.value = null
    console.warn('Failed to load Fanxiu GongFaHomeMake static detail:', error)
  } finally {
    if (requestSeq === homeMakeStaticDetailRequestSeq) {
      loadingHomeMakeStaticDetail.value = false
    }
  }
}

async function loadHomeMakeBuffParameterSemantics(gongfaId: string | number) {
  const nextId = String(gongfaId)
  const requestSeq = ++homeMakeBuffParameterSemanticsRequestSeq
  selectedHomeMakeBuffParameterSemantics.value = null
  const cached = gongfaHomeMakeBuffParameterSemanticsCache.get(nextId)
  if (cached !== undefined) {
    selectedHomeMakeBuffParameterSemantics.value = cached
    loadingHomeMakeBuffParameterSemantics.value = false
    return
  }

  loadingHomeMakeBuffParameterSemantics.value = true
  try {
    const response = await getFanxiuGongfaHomeMakeBuffParameterSemantics(nextId, { limit: 80 })
    if (requestSeq !== homeMakeBuffParameterSemanticsRequestSeq) return
    gongfaHomeMakeBuffParameterSemanticsCache.set(nextId, response)
    selectedHomeMakeBuffParameterSemantics.value = response
  } catch (error) {
    if (requestSeq !== homeMakeBuffParameterSemanticsRequestSeq) return
    gongfaHomeMakeBuffParameterSemanticsCache.set(nextId, null)
    selectedHomeMakeBuffParameterSemantics.value = null
    console.warn('Failed to load Fanxiu GongFaHomeMake buff parameter semantics:', error)
  } finally {
    if (requestSeq === homeMakeBuffParameterSemanticsRequestSeq) {
      loadingHomeMakeBuffParameterSemantics.value = false
    }
  }
}

async function loadHomeMakeFormulaCatalog(gongfaId: string | number) {
  const nextId = String(gongfaId)
  const requestSeq = ++homeMakeFormulaCatalogRequestSeq
  selectedHomeMakeXianShuFormulaCatalog.value = null
  const cached = gongfaHomeMakeFormulaCatalogCache.get(nextId)
  if (cached !== undefined) {
    selectedHomeMakeXianShuFormulaCatalog.value = cached
    loadingHomeMakeFormulaCatalog.value = false
    return
  }

  loadingHomeMakeFormulaCatalog.value = true
  try {
    const response = await getFanxiuGongfaHomeMakeXianShuFormulaCatalog(nextId, { limit: 200, star: 1 })
    if (requestSeq !== homeMakeFormulaCatalogRequestSeq) return
    gongfaHomeMakeFormulaCatalogCache.set(nextId, response)
    selectedHomeMakeXianShuFormulaCatalog.value = response
  } catch (error) {
    if (requestSeq !== homeMakeFormulaCatalogRequestSeq) return
    gongfaHomeMakeFormulaCatalogCache.set(nextId, null)
    selectedHomeMakeXianShuFormulaCatalog.value = null
    console.warn('Failed to load Fanxiu GongFaHomeMake xianshu formula catalog:', error)
  } finally {
    if (requestSeq === homeMakeFormulaCatalogRequestSeq) {
      loadingHomeMakeFormulaCatalog.value = false
    }
  }
}

async function loadSpecialFazeCatalog(gongfaId: string | number) {
  const nextId = String(gongfaId)
  const requestSeq = ++specialFazeCatalogRequestSeq
  selectedSpecialFazeCatalog.value = null
  const cached = gongfaSpecialFazeCatalogCache.get(nextId)
  if (cached !== undefined) {
    selectedSpecialFazeCatalog.value = cached
    loadingSpecialFazeCatalog.value = false
    return
  }

  loadingSpecialFazeCatalog.value = true
  try {
    const response = await getFanxiuGongfaSpecialFazeCatalog({ gid: nextId, limit: 1 })
    if (requestSeq !== specialFazeCatalogRequestSeq) return
    const value = response.selected.group ? response : null
    gongfaSpecialFazeCatalogCache.set(nextId, value)
    selectedSpecialFazeCatalog.value = value
  } catch (error) {
    if (requestSeq !== specialFazeCatalogRequestSeq) return
    gongfaSpecialFazeCatalogCache.set(nextId, null)
    selectedSpecialFazeCatalog.value = null
    console.warn('Failed to load Fanxiu Special-GongfaJie/Faze catalog:', error)
  } finally {
    if (requestSeq === specialFazeCatalogRequestSeq) {
      loadingSpecialFazeCatalog.value = false
    }
  }
}

async function loadHomeMakeBuffOverview(options: { force?: boolean } = {}) {
  if (homeMakeBuffOverview.value && !options.force) return
  const requestSeq = ++homeMakeBuffOverviewRequestSeq
  loadingHomeMakeBuffOverview.value = true
  try {
    const response = await getFanxiuGongfaHomeMakeBuffParameterSemantics(null, { limit: 200 })
    if (requestSeq !== homeMakeBuffOverviewRequestSeq) return
    homeMakeBuffOverview.value = response
  } catch (error) {
    if (requestSeq !== homeMakeBuffOverviewRequestSeq) return
    console.warn('Failed to load Fanxiu GongFaHomeMake buff overview:', error)
  } finally {
    if (requestSeq === homeMakeBuffOverviewRequestSeq) {
      loadingHomeMakeBuffOverview.value = false
    }
  }
}

async function loadGongfaCards(options: { keepSelection?: boolean } = {}) {
  const requestSeq = ++listRequestSeq
  loadingList.value = true
  void loadHomeMakeBuffOverview()
  try {
    const response = await searchFanxiuGongfaCards({
      query: query.value,
      quality_grade_name: gongfaQualityGradeFilter.value,
      quality_family_name: gongfaQualityFamilyFilter.value,
      skill_type_name: gongfaSkillTypeFilter.value,
      ...objectSortParams.value,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
      include_facets: shouldLoadGongfaFacetIndex.value,
    })
    if (requestSeq !== listRequestSeq) return
    stats.value = response.stats
    catalogPath.value = response.catalog_path
    gongfaQualityGradeOptions.value = response.quality_grade_options ?? []
    gongfaQualityFamilyOptions.value = response.quality_family_options ?? []
    gongfaSkillTypeOptions.value = response.skill_type_options ?? []
    gongfaFacetIndex.value = response.facet_index ?? null
    total.value = response.total

    const maxPage = Math.max(1, Math.ceil(Math.max(response.total, 0) / pageSize.value))
    if (page.value > maxPage) {
      page.value = maxPage
      await loadGongfaCards(options)
      return
    }

    gongfaItems.value = response.items
    itemItems.value = []
    activityItems.value = []

    selectedItem.value = null
    selectedActivity.value = null

    const keepSelected = options.keepSelection && Boolean(selectedId.value)
    if (keepSelected) {
      if (!selectedCard.value || String(selectedCard.value.id) !== selectedId.value) {
        void selectGongfa(selectedId.value)
      }
      return
    }

    const first = response.items[0]
    if (first) {
      selectedId.value = String(first.id)
      selectedCard.value = null
      void selectGongfa(first.id)
    } else {
      selectedId.value = ''
      selectedCard.value = null
      selectedItem.value = null
      clearHomeMakeStaticDetail()
    }
  } catch (error: any) {
    if (requestSeq === listRequestSeq) {
      ElMessage.error(error?.response?.data?.detail || error?.message || '读取功法图鉴失败')
    }
  } finally {
    if (requestSeq === listRequestSeq) {
      loadingList.value = false
      if (activeTab.value === 'activity' && activityViewMode.value === 'period') {
        scheduleActivityPeriodInitialScroll(true)
      }
    }
  }
}

async function loadActivityWorldlineSchedule() {
  loadingActivityWorldlineSchedule.value = true
  try {
    activityWorldlineSchedule.value = await getFanxiuLatestWorldlineActivitySchedule()
  } catch (error) {
    activityWorldlineSchedule.value = null
    console.warn('Failed to load Fanxiu worldline activity schedule:', error)
  } finally {
    loadingActivityWorldlineSchedule.value = false
  }
}

async function loadItemCards(options: { keepSelection?: boolean } = {}) {
  const requestSeq = ++listRequestSeq
  loadingList.value = true
  try {
    const response = await searchFanxiuItemCards({
      query: query.value,
      quality_name: itemQualityFilter.value,
      type_key: itemTypeFilter.value,
      sub_type_key: itemSubTypeFilter.value,
      icon_quality: itemIconQualityFilter.value,
      icon_name: itemIconNameFilter.value,
      small_icon_quality: itemSmallIconQualityFilter.value,
      small_icon_name: itemSmallIconNameFilter.value,
      ...objectSortParams.value,
      limit: pageSize.value,
      offset: (page.value - 1) * pageSize.value,
      include_facets: shouldLoadItemFacetIndex.value,
    })
    if (requestSeq !== listRequestSeq) return
    itemStats.value = response.stats
    catalogPath.value = response.catalog_path
    itemQualityOptions.value = response.quality_options ?? []
    itemTypeOptions.value = response.type_options ?? []
    itemSubTypeOptions.value = response.sub_type_options ?? []
    itemIconQualityOptions.value = response.icon_quality_options ?? []
    itemHighReuseIconOptions.value = response.high_reuse_icon_options ?? []
    itemSmallIconQualityOptions.value = response.small_icon_quality_options ?? []
    itemHighReuseSmallIconOptions.value = response.high_reuse_small_icon_options ?? []
    itemFacetIndex.value = response.facet_index ?? null
    total.value = response.total

    const maxPage = Math.max(1, Math.ceil(Math.max(response.total, 0) / pageSize.value))
    if (page.value > maxPage) {
      page.value = maxPage
      await loadItemCards(options)
      return
    }

    itemItems.value = response.items
    gongfaItems.value = []
    activityItems.value = []

    selectedCard.value = null
    selectedActivity.value = null

    clearHomeMakeStaticDetail()
    const keepSelected = options.keepSelection && Boolean(selectedId.value)
    if (keepSelected) {
      if (
        !selectedItem.value ||
        String(selectedItem.value.id) !== selectedId.value ||
        shouldRefetchItemDetail(selectedId.value, selectedItem.value)
      ) {
        void selectItem(selectedId.value)
      }
      return
    }

    const first = response.items[0]
    if (first) {
      selectedId.value = String(first.id)
      selectedItem.value = null
      void selectItem(first.id)
    } else {
      selectedId.value = ''
      selectedItem.value = null
      clearHomeMakeStaticDetail()
    }
  } catch (error: any) {
    if (requestSeq === listRequestSeq) {
      ElMessage.error(error?.response?.data?.detail || error?.message || '读取道具图鉴失败')
    }
  } finally {
    if (requestSeq === listRequestSeq) {
      loadingList.value = false
    }
  }
}

async function loadActivityCards(options: { keepSelection?: boolean } = {}) {
  const requestSeq = ++listRequestSeq
  loadingList.value = true
  try {
    const isNonListMode = activityViewMode.value !== 'list'
    const isDocumentMode = activityViewMode.value === 'document'
    const isPeriodMode = activityViewMode.value === 'period'
    if (isNonListMode && page.value !== 1) {
      page.value = 1
    }
    const responsePromise = searchFanxiuActivityCards({
      query: query.value,
      kind_key: activityKindFilter.value,
      time_kind: activityTimeFilter.value,
      activity_type: activityTypeFilter.value,
      server_scope: activityServerScope.value,
      ...objectSortParams.value,
      limit: isNonListMode ? NON_LIST_ACTIVITY_PAGE_SIZE : pageSize.value,
      offset: isNonListMode ? 0 : (page.value - 1) * pageSize.value,
      item_view: isPeriodMode ? 'schedule' : 'default',
      include_facets: !isNonListMode && shouldLoadActivityFacetIndex.value,
    })
    const documentPromise = isDocumentMode ? loadActivityDocumentNotes() : Promise.resolve()
    const worldlinePromise = isPeriodMode
      ? loadActivityWorldlineSchedule()
      : Promise.resolve()
    const response = await responsePromise
    await documentPromise
    await worldlinePromise
    if (requestSeq !== listRequestSeq) return
    activityStats.value = response.stats
    catalogPath.value = response.catalog_path
    activityKindOptions.value = response.kind_options ?? []
    activityTimeOptions.value = response.time_options ?? []
    activityTypeOptions.value = response.activity_type_options ?? []
    activityFacetIndex.value = response.facet_index ?? null
    total.value = response.total

    const maxPage = Math.max(1, Math.ceil(Math.max(response.total, 0) / pageSize.value))
    if (!isNonListMode && page.value > maxPage) {
      page.value = maxPage
      await loadActivityCards(options)
      return
    }

    const normalizedItems = dedupeActivitySearchItems(response.items)
    activityItems.value = normalizedItems
    gongfaItems.value = []
    itemItems.value = []

    selectedCard.value = null
    selectedItem.value = null

    const visibleItems = activityDisplayItems.value
    const keepSelected = options.keepSelection && Boolean(selectedId.value) && visibleItems.some(item => String(item.id) === selectedId.value)
    if (keepSelected) {
      if (!selectedActivity.value || String(selectedActivity.value.id) !== selectedId.value) {
        await selectActivity(selectedId.value)
      }
      return
    }

    const first = visibleItems[0]
    if (first) {
      selectedId.value = String(first.id)
      selectedActivity.value = null
      await selectActivity(first.id)
    } else {
      selectedId.value = ''
      selectedActivity.value = null
    }
  } catch (error: any) {
    if (requestSeq === listRequestSeq) {
      ElMessage.error(error?.response?.data?.detail || error?.message || '读取活动表失败')
    }
  } finally {
    if (requestSeq === listRequestSeq) {
      loadingList.value = false
    }
  }
}

function collectVisibleWikiLinkTexts() {
  const root = objectDetailRef.value
  if (!root) return []
  const selectors = [
    '.detail-title h3',
    '.game-rich-text',
    '.plain-rich-text',
    '.special-faze-text',
    '.homemake-static-text',
    '.homemake-formula-text',
    '.homemake-buff-desc',
    '.feature-static-text',
  ]
  const texts: string[] = []
  const seen = new Set<string>()
  for (const node of root.querySelectorAll<HTMLElement>(selectors.join(','))) {
    const text = node.innerText.replace(/\s+/g, ' ').trim()
    if (!text || text.length < 2 || seen.has(text)) continue
    seen.add(text)
    texts.push(text.slice(0, 1200))
    if (texts.length >= 40) break
  }
  return texts
}

async function refreshVisibleWikiLinkTargets() {
  const texts = collectVisibleWikiLinkTexts()
  if (!texts.length) {
    resolvedWikiLinkTargetSignature = ''
    wikiLinkIndexItems.value = []
    return
  }

  const signature = `${activeTab.value}|${selectedId.value}|${texts.join('\n')}`
  if (signature === resolvedWikiLinkTargetSignature) return

  const requestSeq = ++wikiLinkTargetRequestSeq
  try {
    const response = await getFanxiuWikiLinkTargets({ texts, limit: 400 })
    if (requestSeq !== wikiLinkTargetRequestSeq) return
    resolvedWikiLinkTargetSignature = signature
    wikiLinkIndexItems.value = response.items ?? []
  } catch (error) {
    if (requestSeq === wikiLinkTargetRequestSeq) {
      console.warn('Failed to load visible Fanxiu wiki link targets:', error)
    }
  }
}

function loadCurrentCards(options: { keepSelection?: boolean } = {}) {
  if (props.signal.aborted) return Promise.resolve()
  if (activeTab.value === 'lingquan_quiz' || activeTab.value === 'xianyuan' || activeTab.value === 'guide_video') {
    return Promise.resolve()
  }
  if (activeTab.value === 'item') {
    return loadItemCards(options)
  }
  if (activeTab.value === 'activity') {
    return loadActivityCards(options)
  }
  return loadGongfaCards(options)
}

async function selectGongfa(gongfaId: string | number) {
  const nextId = String(gongfaId)
  selectedId.value = nextId
  const requestSeq = ++detailRequestSeq
  const cached = gongfaDetailCache.get(nextId)
  if (cached) {
    selectedCard.value = cached
    selectedItem.value = null
    selectedActivity.value = null

    const tabs = progressionTabs.value
    if (!tabs.some(tab => tab.key === selectedProgressionType.value)) {
      selectedProgressionType.value = tabs[0]?.key ?? ''
    }
    loadingDetail.value = false
    void loadHomeMakeStaticDetail(nextId)
    void loadHomeMakeBuffParameterSemantics(nextId)
    void loadHomeMakeFormulaCatalog(nextId)
    void loadSpecialFazeCatalog(nextId)
    return
  }
  loadingDetail.value = true
  try {
    const response = await getFanxiuGongfaCard(nextId)
    if (requestSeq !== detailRequestSeq) return
    gongfaDetailCache.set(nextId, response.card)
    selectedCard.value = response.card
    selectedItem.value = null
    selectedActivity.value = null

    const tabs = progressionTabs.value
    if (!tabs.some(tab => tab.key === selectedProgressionType.value)) {
      selectedProgressionType.value = tabs[0]?.key ?? ''
    }
    void loadHomeMakeStaticDetail(nextId)
    void loadHomeMakeBuffParameterSemantics(nextId)
    void loadHomeMakeFormulaCatalog(nextId)
    void loadSpecialFazeCatalog(nextId)
  } catch (error: any) {
    if (requestSeq === detailRequestSeq) {
      ElMessage.error(error?.response?.data?.detail || error?.message || '读取功法详情失败')
    }
  } finally {
    if (requestSeq === detailRequestSeq) {
      loadingDetail.value = false
    }
  }
}

async function selectItem(itemId: string | number) {
  const nextId = String(itemId)
  selectedId.value = nextId
  const requestSeq = ++detailRequestSeq
  const cached = itemDetailCache.get(nextId)
  if (cached && !shouldRefetchItemDetail(nextId, cached)) {
    selectedItem.value = cached
    selectedCard.value = null
    selectedActivity.value = null

    clearHomeMakeStaticDetail()
    loadingDetail.value = false
    return
  }
  if (cached) {
    itemDetailCache.delete(nextId)
  }
  loadingDetail.value = true
  try {
    const response = await getFanxiuItemCard(nextId)
    if (requestSeq !== detailRequestSeq) return
    itemDetailCache.set(nextId, response.card)
    if (response.card.effect_details?.length) {
      itemDetailRefreshAttempts.delete(nextId)
    }
    selectedItem.value = response.card
    selectedCard.value = null
    selectedActivity.value = null

    clearHomeMakeStaticDetail()
    const tabs = progressionTabs.value
    if (!tabs.some(tab => tab.key === selectedProgressionType.value)) {
      selectedProgressionType.value = tabs[0]?.key ?? ''
    }
  } catch (error: any) {
    if (requestSeq === detailRequestSeq) {
      ElMessage.error(error?.response?.data?.detail || error?.message || '读取道具详情失败')
    }
  } finally {
    if (requestSeq === detailRequestSeq) {
      loadingDetail.value = false
    }
  }
}

async function selectActivity(activityId: string | number) {
  const nextId = String(activityId)
  if (!/^\d+$/.test(nextId)) {
    if (selectedId.value === nextId) selectedId.value = ''
    selectedActivity.value = null
    selectedActivityNote.value = undefined
    loadingDetail.value = false
    return
  }
  selectedId.value = nextId
  const requestSeq = ++detailRequestSeq
  const cacheKey = `${nextId}::${activityServerScope.value || 'all'}`
  const cached = activityDetailCache.get(cacheKey)
  if (cached) {
    selectedActivity.value = cached
    selectedCard.value = null
    selectedItem.value = null

    clearHomeMakeStaticDetail()
    loadingDetail.value = false
    return
  }
  loadingDetail.value = true
  try {
    const response = await getFanxiuActivityCard(nextId, { server_scope: activityServerScope.value })
    if (requestSeq !== detailRequestSeq) return
    activityDetailCache.set(cacheKey, response.card)
    selectedActivity.value = response.card
    selectedCard.value = null
    selectedItem.value = null

    clearHomeMakeStaticDetail()
  } catch (error: any) {
    if (requestSeq === detailRequestSeq) {
      ElMessage.error(error?.response?.data?.detail || error?.message || '读取活动详情失败')
    }
  } finally {
    if (requestSeq === detailRequestSeq) {
      loadingDetail.value = false
    }
  }
}

function openWikiObject(tab: WikiTab, objectId: string | number, options: { resetListContext?: boolean } = {}) {
  const nextId = String(objectId ?? '').trim()
  if (!nextId) return
  internalTabNavigation = true
  try {
    activeTab.value = tab
    if (isAuxiliaryWikiTab(tab)) selectedAuxiliaryTab.value = tab
    selectedId.value = nextId
    page.value = 1
    if (options.resetListContext) {
      query.value = ''
      sortMode.value = 'default'
      if (tab === 'item') {
        itemQualityFilter.value = ''
        itemTypeFilter.value = ''
        itemSubTypeFilter.value = ''
        itemIconQualityFilter.value = ''
        itemIconNameFilter.value = ''
        itemSmallIconQualityFilter.value = ''
        itemSmallIconNameFilter.value = ''
      } else if (tab === 'activity') {
        activityKindFilter.value = ''
        activityTimeFilter.value = ''
        activityTypeFilter.value = ''
        activityServerScope.value = ''
      } else if (tab === 'gongfa') {
        gongfaQualityGradeFilter.value = ''
        gongfaQualityFamilyFilter.value = ''
        gongfaSkillTypeFilter.value = ''
      }
    }
    void loadCurrentCards({ keepSelection: true })
    syncRouteState()
  } finally {
    window.setTimeout(() => {
      internalTabNavigation = false
    }, 0)
  }
}

function searchWikiObject(tab: WikiTab, text: string) {
  const nextQuery = cleanWikiLinkAlias(text)
  if (!nextQuery) return
  internalTabNavigation = true
  try {
    activeTab.value = tab
    if (isAuxiliaryWikiTab(tab)) selectedAuxiliaryTab.value = tab
    selectedId.value = ''
    query.value = nextQuery
    page.value = 1
    sortMode.value = 'default'
    void loadCurrentCards()
    props.replaceQuery({ ...props.route.query, tab, q: nextQuery })
  } finally {
    window.setTimeout(() => {
      internalTabNavigation = false
    }, 0)
  }
}

function getIndependentResourceType(tab: WikiTab): FanxiuResourceType | null {
  if (tab === 'gongfa' || tab === 'item') return tab
  return null
}

function showContextMenu(event: MouseEvent, href: string) {
  if (!href) return
  event.preventDefault()
  event.stopPropagation()
  const menuWidth = 154
  const menuHeight = 38
  contextMenu.value = {
    visible: true,
    x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
    y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
    href,
  }
}

function closeContextMenu() {
  if (!contextMenu.value.visible) return
  contextMenu.value = { ...contextMenu.value, visible: false }
}

function openContextMenuTarget() {
  const href = contextMenu.value.href
  closeContextMenu()
  if (href) window.open(href, '_blank', 'noopener')
}

function handleGlobalContextMenuKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') closeContextMenu()
}

function handleObjectContextMenu(event: MouseEvent, objectId: string | number) {
  const resourceType = getIndependentResourceType(activeTab.value)
  if (!resourceType) return
  selectObject(objectId)
  showContextMenu(event, buildFanxiuResourceHref(resourceType, objectId))
}

function selectObject(objectId: string | number) {
  closeContextMenu()
  if (activeTab.value === 'item') {
    return selectItem(objectId)
  }
  if (activeTab.value === 'audio') {
    selectedId.value = String(objectId)
    return
  }
  if (activeTab.value === 'activity') {
    return selectActivity(objectId)
  }
  return selectGongfa(objectId)
}

function reloadFromFirstPage(options: { keepSelection?: boolean } = {}) {
  page.value = 1
  clearDetailCaches()
  loadCurrentCards({ keepSelection: Boolean(options.keepSelection) })
}

function clearDetailCaches() {
  gongfaDetailCache.clear()
  gongfaHomeMakeStaticDetailCache.clear()
  gongfaHomeMakeBuffParameterSemanticsCache.clear()
  gongfaHomeMakeFormulaCatalogCache.clear()
  gongfaSpecialFazeCatalogCache.clear()
  itemDetailCache.clear()
  itemDetailRefreshAttempts.clear()
  activityDetailCache.clear()
  activityNoteCache.clear()
  activityDocumentNotes.value = {}

}

function clearSelectedDetailsForReload() {
  selectedCard.value = null
  selectedItem.value = null
  selectedActivity.value = null
  selectedActivityNote.value = undefined
  loadingActivityNote.value = false

  clearHomeMakeStaticDetail()
}

function refreshCurrentCards() {
  clearDetailCaches()
  clearSelectedDetailsForReload()
  if (activeTab.value === 'gongfa') {
    void loadHomeMakeBuffOverview({ force: true })
  }
  loadCurrentCards({ keepSelection: true })
}

function executeSearchFromFirstPage() {
  recordSearchHistory()
  reloadFromFirstPage()
}

function handleQueryClear() {
  reloadFromFirstPage()
}

function handlePageChange(nextPage: number) {
  if (activeTab.value === 'activity' && activityViewMode.value !== 'list') return
  page.value = normalizePage(nextPage, 1)
  loadCurrentCards()
}

function handlePageStep(delta: number) {
  if (activeTab.value === 'activity' && activityViewMode.value !== 'list') return
  const nextPage = Math.min(pageCount.value, Math.max(1, page.value + delta))
  if (nextPage === page.value) return
  handlePageChange(nextPage)
}

function handlePageSizeChange(nextPageSize: number) {
  if (activeTab.value === 'activity' && activityViewMode.value !== 'list') return
  pageSize.value = normalizePageSize(nextPageSize, 50)
  page.value = 1
  loadCurrentCards()
}

function cycleSortMode() {
  const index = SORT_MODE_ORDER.indexOf(sortMode.value)
  sortMode.value = SORT_MODE_ORDER[(index + 1) % SORT_MODE_ORDER.length] ?? 'default'
  reloadFromFirstPage()
}

function handleTabChange() {
  closeContextMenu()
  if (isAuxiliaryWikiTab(activeTab.value)) {
    selectedAuxiliaryTab.value = activeTab.value
  }
  if (internalTabNavigation) return
  page.value = 1
  sortMode.value = activeTab.value === 'player_profile' || activeTab.value === 'audio' ? 'default' : sortMode.value
  total.value = 0
  selectedId.value = ''
  selectedCard.value = null
  selectedItem.value = null
  selectedActivity.value = null

  loadCurrentCards()
}

function applyGongfaQualityGradeFilter(value: string) {
  gongfaQualityGradeFilter.value = value
  reloadFromFirstPage()
}

function applyGongfaQualityFamilyFilter(value: string) {
  gongfaQualityFamilyFilter.value = value
  reloadFromFirstPage()
}

function applyGongfaSkillTypeFilter(value: string) {
  gongfaSkillTypeFilter.value = value
  reloadFromFirstPage()
}

function applyItemQualityFilter(value: string) {
  itemQualityFilter.value = value
  reloadFromFirstPage()
}

function applyItemTypeFilter(value: string) {
  itemTypeFilter.value = value
  itemSubTypeFilter.value = ''
  reloadFromFirstPage()
}

function applyItemSubTypeFilter(value: string) {
  itemSubTypeFilter.value = value
  reloadFromFirstPage()
}

function applyItemIconQualityFilter(value: string) {
  itemIconQualityFilter.value = value
  if (value !== 'high_reuse') itemIconNameFilter.value = ''
  reloadFromFirstPage()
}

function applyItemIconNameFilter(value: string) {
  itemIconNameFilter.value = value
  if (value) itemIconQualityFilter.value = 'high_reuse'
  reloadFromFirstPage()
}

function applyItemSmallIconQualityFilter(value: string) {
  itemSmallIconQualityFilter.value = value
  if (value !== 'high_reuse') itemSmallIconNameFilter.value = ''
  reloadFromFirstPage()
}

function applyItemSmallIconNameFilter(value: string) {
  itemSmallIconNameFilter.value = value
  if (value) itemSmallIconQualityFilter.value = 'high_reuse'
  reloadFromFirstPage()
}

function applyActivityKindFilter(value: string) {
  activityKindFilter.value = value
  reloadFromFirstPage()
}

function applyActivityTimeFilter(value: string) {
  activityTimeFilter.value = value
  reloadFromFirstPage()
}

function applyActivityTypeFilter(value: string) {
  activityTypeFilter.value = value
  reloadFromFirstPage()
}

function applyActivityServerScope(value: string) {
  activityServerScope.value = value
  reloadFromFirstPage()
}

function applyActivityViewMode(value: ActivityViewMode) {
  const nextMode = normalizeActivityViewMode(value)
  if (activityViewMode.value === nextMode) return
  loadingList.value = true
  activityItems.value = []
  activityViewMode.value = nextMode
  page.value = 1
  loadCurrentCards()
}

function toggleActivityHideOver30Days() {
  activityHideOver30Days.value = !activityHideOver30Days.value
  if (activityViewMode.value === 'period') {
    scheduleActivityPeriodInitialScroll(true)
  }
}

watch([
  activeTab,
  query,
  gongfaQualityGradeFilter,
  gongfaQualityFamilyFilter,
  gongfaSkillTypeFilter,
  itemQualityFilter,
  itemTypeFilter,
  itemSubTypeFilter,
  itemIconQualityFilter,
  itemIconNameFilter,
  itemSmallIconQualityFilter,
  itemSmallIconNameFilter,
  activityKindFilter,
  activityTimeFilter,
  activityTypeFilter,
  activityServerScope,
  activityViewMode,
  activityHideOver30Days,
  audioKindFilter,
  sortMode,
  page,
  pageSize,
  selectedId,
], persistPageConfig)
watch(activeTab, tab => {
  if (isAuxiliaryWikiTab(tab)) {
    selectedAuxiliaryTab.value = tab
  }
})
watch([
  activeTab,
  selectedId,
  itemQualityFilter,
  itemTypeFilter,
  itemSubTypeFilter,
  itemIconQualityFilter,
  itemIconNameFilter,
  itemSmallIconQualityFilter,
  itemSmallIconNameFilter,
], syncRouteState)
watch([activeTab, activityViewMode], () => {
  if (activeTab.value === 'activity' && activityViewMode.value === 'period') {
    void nextTick(() => {
      updateActivityPeriodPaneHeight()
      scheduleActivityPeriodInitialScroll(true)
    })
  }
})
watch(
  () => [
    activeTab.value,
    activityViewMode.value,
    activityPeriodDays.value.map(day => day.key).join(','),
    activityVisibleScheduledEntries.value.length,
  ],
  () => {
    scheduleActivityPeriodInitialScroll(true)
  },
  { flush: 'post' },
)
watch(
  () => selectedActivity.value,
  activity => {
    void loadActivityNote(activity)
  },
)
watch(
  () => [
    activeTab.value,
    selectedId.value,
    itemItems.value.find(item => String(item.id) === selectedId.value)?.effect_detail_preview ?? '',
    selectedItem.value?.id ?? '',
    selectedItem.value?.effect_details?.length ?? 0,
    loadingDetail.value,
  ],
  ensureSelectedItemDetailFresh,
  { flush: 'post' },
)
watch(
  () => [
    activeTab.value,
    selectedId.value,
    selectedCard.value?.id ?? '',
    selectedItem.value?.id ?? '',
    selectedActivity.value?.id ?? '',

    loadingDetail.value,
  ],
  () => {
    if (loadingDetail.value) {
      resolvedWikiLinkTargetSignature = ''
      wikiLinkIndexItems.value = []
      return
    }
    void nextTick(() => {
      void refreshVisibleWikiLinkTargets()
    })
  },
  { flush: 'post' },
)
watch(
  () => [
    props.route.query.tab,
    props.route.query.id,
    props.route.query.q,
    props.route.query.quality_name,
    props.route.query.type_key,
    props.route.query.sub_type_key,
    props.route.query.icon_quality,
    props.route.query.icon_name,
    props.route.query.small_icon_quality,
    props.route.query.small_icon_name,
  ],
  () => {
    if (applyRouteState()) {
      void loadCurrentCards({ keepSelection: Boolean(selectedId.value) })
    }
  },
)

function handleWindowResize() {
  closeContextMenu()
  if (activeTab.value === 'activity' && activityViewMode.value === 'period') {
    updateActivityPeriodPaneHeight()
    scheduleActivityPeriodInitialScroll(true)
  }
}

const catalogActions: WikiCatalogActions = {
  chooseTab(tab) {
    if (props.signal.aborted || tab === activeTab.value) return
    activeTab.value = tab
    handleTabChange()
  },
  setQuery(text) { query.value = text },
  search(text) {
    query.value = text
    executeSearchFromFirstPage()
  },
  clearQuery() {
    query.value = ''
    handleQueryClear()
  },
  clearHistory: clearCurrentSearchHistory,
  nextSort: cycleSortMode,
}

watchEffect(() => {
  if (props.signal.aborted) return
  props.publish({
    tab: activeTab.value,
    query: query.value,
    history: visibleSearchHistory.value,
    placeholder: searchPlaceholder.value,
    loading: loadingList.value,
    total: displayTotal.value,
    resultUnit: resultCountUnit.value,
    sort: ['item', 'activity', 'gongfa'].includes(activeTab.value)
      ? { label: activeSortModeLabel.value, next: nextSortModeLabel.value, active: sortMode.value !== 'default' }
      : null,
    stages: null,
  }, catalogActions)
}, { flush: 'post' })

onMounted(() => {
  window.addEventListener('keydown', handleGlobalContextMenuKeydown)
  window.addEventListener('scroll', closeContextMenu, true)
  window.addEventListener('resize', handleWindowResize)
  loadPageConfig()
  loadSearchHistory()
  applyRouteState()
  if (!restoreActivityPeriodPaneHeight()) {
    updateActivityPeriodPaneHeight()
  }
  loadCurrentCards({ keepSelection: Boolean(selectedId.value) })
})

onBeforeUnmount(() => {
  ++listRequestSeq
  ++detailRequestSeq
  ++activityNoteRequestSeq
  ++activityDocumentRequestSeq
  ++homeMakeStaticDetailRequestSeq
  ++homeMakeBuffParameterSemanticsRequestSeq
  ++homeMakeFormulaCatalogRequestSeq
  ++specialFazeCatalogRequestSeq
  ++homeMakeBuffOverviewRequestSeq
  ++wikiLinkTargetRequestSeq
  stopActivityPeriodPaneResizing()
  cancelActivityPeriodResizeFrame()
  if (activityPeriodScrollTimer !== null) {
    window.clearTimeout(activityPeriodScrollTimer)
    activityPeriodScrollTimer = null
  }
  window.removeEventListener('keydown', handleGlobalContextMenuKeydown)
  window.removeEventListener('scroll', closeContextMenu, true)
  window.removeEventListener('resize', handleWindowResize)
})
</script>

<template>
  <FanxiuResourceHoverScope>
  <div class="fanxiu-wiki-page" @click="closeContextMenu">

    <div v-if="activeTab !== 'player_profile' && activeTab !== 'audio'" class="facet-panel">
      <template v-if="activeTab === 'gongfa'">
        <div v-if="activityViewMode === 'period'" class="facet-row">
          <span class="facet-label">品阶</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !gongfaQualityGradeFilter }"
              type="button"
              @click="applyGongfaQualityGradeFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('gongfa:quality-grade', gongfaQualityGradeFacetOptions, gongfaQualityGradeFilter)"
              :key="option.value"
              class="facet-option"
              :class="{ active: gongfaQualityGradeFilter === option.value }"
              :style="getFacetOptionStyle(option)"
              :disabled="isFacetOptionDisabled(option, gongfaQualityGradeFilter)"
              type="button"
              @click="applyGongfaQualityGradeFilter(option.value)"
            >
              <span class="facet-option-label" v-html="renderFacetOptionLabel(option)"></span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('gongfa:quality-grade', gongfaQualityGradeFacetOptions, gongfaQualityGradeFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('gongfa:quality-grade')"
            >{{ getFacetToggleLabel('gongfa:quality-grade', gongfaQualityGradeFacetOptions, gongfaQualityGradeFilter) }}</button>
          </span>
        </div>
        <div class="facet-row">
          <span class="facet-label">体系</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !gongfaQualityFamilyFilter }"
              type="button"
              @click="applyGongfaQualityFamilyFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('gongfa:quality-family', gongfaQualityFamilyFacetOptions, gongfaQualityFamilyFilter)"
              :key="option.value"
              class="facet-option"
              :class="{ active: gongfaQualityFamilyFilter === option.value }"
              :style="getFacetOptionStyle(option)"
              :disabled="isFacetOptionDisabled(option, gongfaQualityFamilyFilter)"
              type="button"
              @click="applyGongfaQualityFamilyFilter(option.value)"
            >
              <span class="facet-option-label" v-html="renderFacetOptionLabel(option)"></span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('gongfa:quality-family', gongfaQualityFamilyFacetOptions, gongfaQualityFamilyFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('gongfa:quality-family')"
            >{{ getFacetToggleLabel('gongfa:quality-family', gongfaQualityFamilyFacetOptions, gongfaQualityFamilyFilter) }}</button>
          </span>
        </div>
        <div class="facet-row">
          <span class="facet-label">技能类型</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !gongfaSkillTypeFilter }"
              type="button"
              @click="applyGongfaSkillTypeFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('gongfa:skill-type', gongfaSkillTypeFacetOptions, gongfaSkillTypeFilter)"
              :key="option.value"
              class="facet-option"
              :class="{ active: gongfaSkillTypeFilter === option.value }"
              :style="getFacetOptionStyle(option)"
              :disabled="isFacetOptionDisabled(option, gongfaSkillTypeFilter)"
              type="button"
              @click="applyGongfaSkillTypeFilter(option.value)"
            >
              <span class="facet-option-label" v-html="renderFacetOptionLabel(option)"></span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('gongfa:skill-type', gongfaSkillTypeFacetOptions, gongfaSkillTypeFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('gongfa:skill-type')"
            >{{ getFacetToggleLabel('gongfa:skill-type', gongfaSkillTypeFacetOptions, gongfaSkillTypeFilter) }}</button>
          </span>
        </div>
      </template>
      <template v-else-if="activeTab === 'activity'">
        <div class="facet-row">
          <span class="facet-label">区服</span>
          <span class="facet-options">
            <select
              class="facet-select"
              :value="activityServerScope"
              @change="applyActivityServerScope(($event.target as HTMLSelectElement).value)"
            >
              <option
                v-for="option in ACTIVITY_SERVER_SCOPE_OPTIONS"
                :key="option.value"
                :value="option.value"
              >{{ option.label }}</option>
            </select>
          </span>
        </div>
        <div class="facet-row">
          <span class="facet-label">视图</span>
          <span class="facet-options activity-view-tabs" role="tablist" aria-label="活动显示模式">
            <button
              v-for="option in ACTIVITY_VIEW_MODE_OPTIONS"
              :key="option.value"
              class="facet-option activity-view-tab"
              :class="{ active: activityViewMode === option.value }"
              :aria-pressed="activityViewMode === option.value"
              :aria-selected="activityViewMode === option.value"
              role="tab"
              type="button"
              @click="applyActivityViewMode(option.value)"
            >
              {{ option.label }}
            </button>
          </span>
        </div>
        <div v-if="activityViewMode !== 'list'" class="facet-row">
          <span class="facet-label">范围</span>
          <span class="facet-options">
            <span v-if="activityViewMode === 'period'" class="facet-option read-only">
              <span class="facet-option-label">服务端日程</span>
              <small>{{ activityWorldlineSchedule?.available ? activityWorldlineSchedule.count : 0 }}</small>
            </span>
            <button
              class="facet-option"
              :class="{ active: activityHideOver30Days }"
              type="button"
              :aria-pressed="activityHideOver30Days"
              @click="toggleActivityHideOver30Days"
            >
              <span class="facet-option-label">隐藏时间超过30天</span>
              <small>{{ activityVisibleScheduledEntries.length }}</small>
            </button>
          </span>
        </div>
        <div v-if="activityViewMode === 'list'" class="facet-row">
          <span class="facet-label">形态</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !activityKindFilter }"
              type="button"
              @click="applyActivityKindFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('activity:kind', activityKindFacetOptions, activityKindFilter).filter(option => option.count > 0 || option.value === activityKindFilter)"
              :key="option.value"
              class="facet-option"
              :class="{ active: activityKindFilter === option.value }"
              :disabled="isFacetOptionDisabled(option, activityKindFilter)"
              type="button"
              @click="applyActivityKindFilter(option.value)"
            >
              <span class="facet-option-label">{{ option.label }}</span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('activity:kind', activityKindFacetOptions, activityKindFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('activity:kind')"
            >{{ getFacetToggleLabel('activity:kind', activityKindFacetOptions, activityKindFilter) }}</button>
          </span>
        </div>
        <div v-if="activityViewMode === 'list'" class="facet-row">
          <span class="facet-label">时间</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !activityTimeFilter }"
              type="button"
              @click="applyActivityTimeFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('activity:time', activityTimeFacetOptions, activityTimeFilter).filter(option => option.count > 0 || option.value === activityTimeFilter)"
              :key="option.value"
              class="facet-option"
              :class="{ active: activityTimeFilter === option.value }"
              :disabled="isFacetOptionDisabled(option, activityTimeFilter)"
              type="button"
              @click="applyActivityTimeFilter(option.value)"
            >
              <span class="facet-option-label">{{ option.label }}</span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('activity:time', activityTimeFacetOptions, activityTimeFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('activity:time')"
            >{{ getFacetToggleLabel('activity:time', activityTimeFacetOptions, activityTimeFilter) }}</button>
          </span>
        </div>
        <div v-if="activityViewMode === 'list'" class="facet-row">
          <span class="facet-label">玩法</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !activityTypeFilter }"
              type="button"
              @click="applyActivityTypeFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('activity:type', activityTypeFacetOptions, activityTypeFilter).filter(option => option.count > 0 || option.value === activityTypeFilter)"
              :key="option.value"
              class="facet-option"
              :class="{ active: activityTypeFilter === option.value }"
              :disabled="isFacetOptionDisabled(option, activityTypeFilter)"
              type="button"
              @click="applyActivityTypeFilter(option.value)"
            >
              <span class="facet-option-label">{{ option.label }}</span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('activity:type', activityTypeFacetOptions, activityTypeFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('activity:type')"
            >{{ getFacetToggleLabel('activity:type', activityTypeFacetOptions, activityTypeFilter) }}</button>
          </span>
        </div>
      </template>
      <template v-else-if="activeTab === 'item'">
        <div class="facet-row">
          <span class="facet-label">品质</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !itemQualityFilter }"
              type="button"
              @click="applyItemQualityFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('item:quality', itemQualityFacetOptions, itemQualityFilter)"
              :key="option.value"
              class="facet-option"
              :class="{ active: itemQualityFilter === option.value }"
              :style="getFacetOptionStyle(option)"
              :disabled="isFacetOptionDisabled(option, itemQualityFilter)"
              type="button"
              @click="applyItemQualityFilter(option.value)"
            >
              <span class="facet-option-label" v-html="renderFacetOptionLabel(option)"></span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('item:quality', itemQualityFacetOptions, itemQualityFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('item:quality')"
            >{{ getFacetToggleLabel('item:quality', itemQualityFacetOptions, itemQualityFilter) }}</button>
          </span>
        </div>
        <div class="facet-row">
          <span class="facet-label">图标</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !itemIconQualityFilter }"
              type="button"
              @click="applyItemIconQualityFilter('')"
            >全部</button>
            <button
              v-for="option in itemIconQualityFacetOptions"
              :key="option.value"
              class="facet-option"
              :class="{ active: itemIconQualityFilter === option.value }"
              :disabled="isFacetOptionDisabled(option, itemIconQualityFilter)"
              type="button"
              @click="applyItemIconQualityFilter(option.value)"
            >
              <span class="facet-option-label">{{ option.label }}</span>
              <small>{{ option.count }}</small>
            </button>
          </span>
        </div>
        <div v-if="itemIconQualityFilter === 'high_reuse' || itemIconNameFilter" class="facet-row">
          <span class="facet-label">图标组</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !itemIconNameFilter }"
              type="button"
              @click="applyItemIconNameFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('item:icon-name', itemHighReuseIconFacetOptions, itemIconNameFilter)"
              :key="option.value"
              class="facet-option icon-facet-option"
              :class="{ active: itemIconNameFilter === option.value }"
              :disabled="isFacetOptionDisabled(option, itemIconNameFilter)"
              :title="getItemIconGroupTitle(option)"
              type="button"
              @click="applyItemIconNameFilter(option.value)"
            >
              <img class="icon-facet-preview" :src="getFanxiuResourceIconUrl(option.value)" :alt="option.value" loading="lazy" />
              <span class="facet-option-label">{{ option.label }}</span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('item:icon-name', itemHighReuseIconFacetOptions, itemIconNameFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('item:icon-name')"
            >{{ getFacetToggleLabel('item:icon-name', itemHighReuseIconFacetOptions, itemIconNameFilter) }}</button>
          </span>
        </div>
        <div class="facet-row">
          <span class="facet-label">小图标</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !itemSmallIconQualityFilter }"
              type="button"
              @click="applyItemSmallIconQualityFilter('')"
            >全部</button>
            <button
              v-for="option in itemSmallIconQualityFacetOptions"
              :key="option.value"
              class="facet-option"
              :class="{ active: itemSmallIconQualityFilter === option.value }"
              :disabled="isFacetOptionDisabled(option, itemSmallIconQualityFilter)"
              type="button"
              @click="applyItemSmallIconQualityFilter(option.value)"
            >
              <span class="facet-option-label">{{ option.label }}</span>
              <small>{{ option.count }}</small>
            </button>
          </span>
        </div>
        <div v-if="itemSmallIconQualityFilter === 'high_reuse' || itemSmallIconNameFilter" class="facet-row">
          <span class="facet-label">小图标组</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !itemSmallIconNameFilter }"
              type="button"
              @click="applyItemSmallIconNameFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('item:small-icon-name', itemHighReuseSmallIconFacetOptions, itemSmallIconNameFilter)"
              :key="option.value"
              class="facet-option icon-facet-option"
              :class="{ active: itemSmallIconNameFilter === option.value }"
              :disabled="isFacetOptionDisabled(option, itemSmallIconNameFilter)"
              :title="getItemIconGroupTitle(option)"
              type="button"
              @click="applyItemSmallIconNameFilter(option.value)"
            >
              <img class="icon-facet-preview" :src="getFanxiuResourceIconUrl(option.value)" :alt="option.value" loading="lazy" />
              <span class="facet-option-label">{{ option.label }}</span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('item:small-icon-name', itemHighReuseSmallIconFacetOptions, itemSmallIconNameFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('item:small-icon-name')"
            >{{ getFacetToggleLabel('item:small-icon-name', itemHighReuseSmallIconFacetOptions, itemSmallIconNameFilter) }}</button>
          </span>
        </div>
        <div class="facet-row">
          <span class="facet-label">类型</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !itemTypeFilter }"
              type="button"
              @click="applyItemTypeFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('item:type', itemTypeFacetOptions, itemTypeFilter)"
              :key="option.value"
              class="facet-option"
              :class="{ active: itemTypeFilter === option.value }"
              :disabled="isFacetOptionDisabled(option, itemTypeFilter)"
              type="button"
              @click="applyItemTypeFilter(option.value)"
            >
              <span class="facet-option-label">{{ option.label }}</span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('item:type', itemTypeFacetOptions, itemTypeFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('item:type')"
            >{{ getFacetToggleLabel('item:type', itemTypeFacetOptions, itemTypeFilter) }}</button>
          </span>
        </div>
        <div class="facet-row">
          <span class="facet-label">子类</span>
          <span class="facet-options">
            <button
              class="facet-option"
              :class="{ active: !itemSubTypeFilter }"
              type="button"
              @click="applyItemSubTypeFilter('')"
            >全部</button>
            <button
              v-for="option in getVisibleFacetOptions('item:sub-type', itemSubTypeFacetOptions, itemSubTypeFilter)"
              :key="option.value"
              class="facet-option"
              :class="{ active: itemSubTypeFilter === option.value }"
              :disabled="isFacetOptionDisabled(option, itemSubTypeFilter)"
              type="button"
              @click="applyItemSubTypeFilter(option.value)"
            >
              <span class="facet-option-label">{{ option.label }}</span>
              <small>{{ option.count }}</small>
            </button>
            <button
              v-if="shouldShowFacetToggle('item:sub-type', itemSubTypeFacetOptions, itemSubTypeFilter)"
              class="facet-option facet-more-option"
              type="button"
              @click="toggleFacetRow('item:sub-type')"
            >{{ getFacetToggleLabel('item:sub-type', itemSubTypeFacetOptions, itemSubTypeFilter) }}</button>
          </span>
        </div>
      </template>
    </div>

    <section
      v-if="activeTab === 'gongfa' && (loadingHomeMakeBuffOverview || homeMakeBuffOverviewRawGroups.length)"
      class="homemake-overview"
    >
      <div class="homemake-overview-head">
        <h3>仙书机制总览</h3>
        <span v-if="homeMakeBuffOverviewCountText">{{ homeMakeBuffOverviewCountText }}</span>
        <span v-else-if="loadingHomeMakeBuffOverview">解析中</span>
        <el-input
          v-model="homeMakeBuffOverviewQuery"
          :prefix-icon="Search"
          clearable
          class="homemake-overview-filter"
          placeholder="筛机制 / 功法 / 技能"
        />
      </div>
      <div v-if="loadingHomeMakeBuffOverview" class="homemake-overview-loading">正在读取机制分组...</div>
      <div v-else-if="homeMakeBuffOverviewGroups.length" class="homemake-overview-list">
        <article
          v-for="group in homeMakeBuffOverviewGroups"
          :key="`overview-${group.group_key}`"
          class="homemake-overview-row"
        >
          <div class="homemake-overview-main">
            <div class="homemake-overview-title">
              <strong>{{ group.buff_name }}</strong>
              <span v-if="group.side_jie_names">{{ group.side_jie_names }}</span>
            </div>
            <div class="homemake-overview-desc" v-html="renderFanxiuText(group.buff_desc)" />
            <div class="homemake-overview-meta">
              <span v-if="group.gongfa_names">{{ group.gongfa_names }}</span>
              <span v-for="tag in getHomeMakeBuffTags(group)" :key="`${group.group_key}-${tag}`">{{ tag }}</span>
            </div>
          </div>
          <div v-if="group.links.length" class="homemake-overview-links">
            <button
              v-for="link in group.links.slice(0, 4)"
              :key="`${group.group_key}-overview-${link.field}-${link.target_table}-${link.target_id}`"
              type="button"
              class="homemake-buff-link-chip"
              :class="{ actionable: canNavigateHomeMakeBuffLink(link) }"
              :disabled="!canNavigateHomeMakeBuffLink(link)"
              :title="getHomeMakeBuffLinkTitle(link)"
              @click.stop="void navigateHomeMakeBuffLink(link)"
            >
              <b>{{ getHomeMakeBuffLinkLabel(link) }}</b>
              <small>{{ getHomeMakeBuffLinkMeta(link) }}</small>
            </button>
            <em v-if="group.link_count > 4">+{{ group.link_count - 4 }}</em>
          </div>
        </article>
      </div>
      <div v-else class="homemake-overview-empty">没有匹配机制</div>
    </section>

    <div
      v-if="activeTab !== 'player_profile' && activeTab !== 'lingquan_quiz' && activeTab !== 'xianyuan' && activeTab !== 'guide_video'"
      ref="activityWorkspaceRef"
      class="object-workspace"
      :class="{
        'activity-time-workspace': activeTab === 'activity' && activityViewMode === 'period',
      }"
      :style="activityWorkspaceStyle"
    >
      <aside ref="activityPeriodListRef" class="object-list" v-loading="loadingList">
        <div class="object-list-scroll">
          <template v-if="activeTab === 'gongfa'">
            <button
              v-for="item in gongfaItems"
              :key="item.id"
              class="object-row"
              :class="{ selected: String(item.id) === selectedId }"
              type="button"
              @click="selectObject(item.id)"
              v-context-menu="($event: MouseEvent) => (handleObjectContextMenu($event, item.id))"
            >
              <span class="object-row-icon">
                <span class="icon-fallback">{{ getObjectIconText(item) }}</span>
                <img
                  v-if="getObjectIconUrl(item)"
                  :src="getObjectIconUrl(item)"
                  :alt="item.name"
                  loading="lazy"
                  @load="showLoadedIcon"
                  @error="hideBrokenIcon"
                >
              </span>
              <span class="object-row-main">
                <span class="object-row-title">{{ item.name }}</span>
                <span class="object-row-meta">
                  <span
                    class="quality-label"
                    :title="getQualityTitle(item)"
                    v-html="renderFanxiuText(getQualityLabel(item))"
                  ></span>
                  <template v-if="getGongfaMetaTail(item)"> · {{ getGongfaMetaTail(item) }}</template>
                  <template v-if="getFirstTimelineShortLabel(item)"> · {{ getFirstTimelineShortLabel(item) }}</template>
                </span>
                <span class="object-row-preview">{{ compactText(item.effect_preview || item.description_preview, 96) }}</span>
              </span>
            </button>
            <div v-if="!loadingList && !gongfaItems.length" class="empty-state">没有匹配功法</div>
          </template>
          <template v-else-if="activeTab === 'activity'">
            <template v-if="activityViewMode === 'list'">
              <button
                v-for="item in activityDisplayItems"
                :key="item.id"
                class="object-row"
                :class="{ selected: String(item.id) === selectedId, stale: item.is_stale }"
                type="button"
                @click="selectObject(item.id)"
              >
                <span class="object-row-icon">
                  <span class="icon-fallback">{{ getObjectIconText(item) }}</span>
                  <img
                    v-if="getObjectIconUrl(item)"
                    :src="getObjectIconUrl(item)"
                    :alt="item.name"
                    loading="lazy"
                    @load="showLoadedIcon"
                    @error="hideBrokenIcon"
                  >
                </span>
                <span class="object-row-main">
                  <span class="object-row-title">{{ item.name }}</span>
                  <span class="object-row-meta">
                    {{ getActivityMeta(item) }}
                    <template v-if="getFirstTimelineShortLabel(item)"> · {{ getFirstTimelineShortLabel(item) }}</template>
                    <template v-if="item.is_stale"> · 旧版保留</template>
                  </span>
                  <span class="object-row-preview">{{ compactText(item.reward_preview || item.description_preview, 96) }}</span>
                </span>
              </button>
              <div v-if="!loadingList && !activityDisplayItems.length" class="empty-state">没有匹配活动</div>
            </template>
            <template v-else-if="activityViewMode === 'document'">
              <div
                v-for="item in activityDocumentItems"
                :key="item.id"
                class="object-row activity-document-row"
                :class="{ selected: String(item.id) === selectedId, stale: item.is_stale }"
                role="button"
                tabindex="0"
                @click="selectObject(item.id)"
                @keydown.enter.prevent="selectObject(item.id)"
                @keydown.space.prevent="selectObject(item.id)"
              >
                <span class="object-row-icon">
                  <span class="icon-fallback">{{ getObjectIconText(item) }}</span>
                  <img
                    v-if="getObjectIconUrl(item)"
                    :src="getObjectIconUrl(item)"
                    :alt="item.name"
                    loading="lazy"
                    @load="showLoadedIcon"
                    @error="hideBrokenIcon"
                  >
                </span>
                <span class="object-row-main">
                  <span class="object-row-title">{{ item.name }}</span>
                  <span class="object-row-meta">
                    文档 {{ noteKey(getActivityDocumentNote(item.id)?.id) }}
                    <template v-if="getFirstTimelineShortLabel(item)"> · {{ getFirstTimelineShortLabel(item) }}</template>
                    <template v-if="getActivityMeta(item)"> · {{ getActivityMeta(item) }}</template>
                  </span>
                  <span class="object-row-preview">{{ compactText(item.reward_preview || item.description_preview, 96) }}</span>
                </span>
                <a
                  v-if="getActivityNoteDocHref(getActivityDocumentNote(item.id))"
                  class="activity-document-open"
                  :href="getActivityNoteDocHref(getActivityDocumentNote(item.id))"
                  target="_blank"
                  rel="noopener noreferrer"
                  title="打开独立文档"
                  aria-label="打开独立文档"
                  @click.stop
                >
                  <TopRight />
                </a>
              </div>
              <div v-if="!loadingList && !activityDocumentItems.length" class="empty-state">没有已有文档的活动</div>
            </template>
            <template v-else-if="activityViewMode === 'period'">
              <div v-if="activityVisibleScheduledEntries.length === 0" class="empty-state">没有匹配活动</div>
              <div v-else class="activity-period-view">
                <section class="activity-period-board">
                  <div class="activity-period-head">
                    <h4>{{ activityPeriodTitle }}</h4>
                    <span>{{ activityPeriodRows.length }} 项</span>
                  </div>
                  <div :ref="setActivityPeriodScrollRef" class="activity-period-scroll">
                    <div class="activity-period-grid" :style="activityPeriodGridStyle">
                      <div class="activity-period-days">
                        <div
                          v-for="day in activityPeriodDays"
                          :key="`period-day-${day.key}`"
                          class="activity-period-day"
                          :class="{ today: day.isToday }"
                        >
                          <strong>{{ day.dayLabel }}</strong>
                          <span>{{ day.weekdayLabel }}</span>
                        </div>
                      </div>
                      <div class="activity-period-lanes">
                        <div
                          v-for="day in activityPeriodDays"
                          :key="`period-bg-${day.key}`"
                          class="activity-period-column"
                          :class="{ today: day.isToday }"
                        ></div>
                        <button
                          v-for="row in activityPeriodRows"
                          :key="`period-${row.entry.id}`"
                          class="activity-period-block"
                          type="button"
                          :class="{ selected: String(row.entry.selectId) === selectedId }"
                          :style="{ left: `${row.left}%`, width: `${row.width}%`, top: `${row.lane * ACTIVITY_PERIOD_LANE_HEIGHT + 7}px` }"
                          :title="`${row.entry.item.name} · ${row.rangeLabel}`"
                          @click="selectActivity(row.entry.selectId)"
                        >
                          <span
                            v-for="segment in row.segments"
                            :key="segment.key"
                            class="activity-period-segment"
                            :class="`stage-${segment.kind}`"
                            :style="{ left: `${segment.left}%`, width: `${segment.width}%` }"
                            :title="segment.label"
                          ></span>
                          <span
                            class="activity-period-block-text"
                            :style="{
                              left: `${row.labelLeft}%`,
                              top: `${row.labelTop}px`,
                              width: `${row.labelWidth}%`,
                            }"
                          >
                            <span>{{ row.entry.item.name }}</span>
                            <small>{{ row.rangeLabel }}</small>
                          </span>
                        </button>
                      </div>
                    </div>
                  </div>
                </section>
              </div>
            </template>
          </template>
          <template v-else-if="activeTab === 'item'">
            <button
              v-for="item in itemItems"
              :key="item.id"
              class="object-row"
              :class="{ selected: String(item.id) === selectedId }"
              :data-item-id="item.id"
              :data-item-icon="item.icon || item.small_icon || ''"
              type="button"
              @click="selectObject(item.id)"
              v-context-menu="($event: MouseEvent) => (handleObjectContextMenu($event, item.id))"
            >
              <span class="object-row-icon">
                <span class="icon-fallback">{{ getObjectIconText(item) }}</span>
                <img
                  v-if="getObjectIconUrl(item)"
                  :src="getObjectIconUrl(item)"
                  :alt="item.name"
                  loading="lazy"
                  @load="showLoadedIcon"
                  @error="hideBrokenIcon"
                >
              </span>
              <span class="object-row-main">
                <span class="object-row-title">{{ item.name }}</span>
                <span class="object-row-meta">
                  {{ getItemMeta(item) }}
                  <template v-if="getFirstTimelineShortLabel(item)"> · {{ getFirstTimelineShortLabel(item) }}</template>
                </span>
                <span class="object-row-preview">{{ compactText(item.effect_detail_preview || item.effect_preview || item.description_preview, 96) }}</span>
              </span>
            </button>
            <div v-if="!loadingList && !itemItems.length" class="empty-state">没有匹配道具</div>
          </template>
        </div>

        <StandardPagination
          v-if="total > 0 && activeTab !== 'player_profile' && !(activeTab === 'activity' && activityViewMode !== 'list')"
          class="object-pagination"
          :page="page"
          :page-size="pageSize"
          :page-count="pageCount"
          :page-size-options="PAGE_SIZE_OPTIONS"
          @page-change="handlePageChange"
          @page-size-change="handlePageSizeChange"
        />
      </aside>

      <div
        v-if="activeTab === 'activity' && activityViewMode === 'period'"
        class="activity-period-resizer"
        :class="{ 'is-resizing': isActivityPeriodPaneResizing }"
        role="separator"
        aria-orientation="horizontal"
        title="拖拽调整日程与详情高度"
        @mousedown="startActivityPeriodPaneResizing"
      >
        <span class="activity-period-resizer-indicator"></span>
      </div>

      <main
        ref="objectDetailRef"
        class="object-detail"
        v-loading="loadingDetail"
      >
        <template v-if="selectedCard">
          <section class="detail-head">
            <div class="object-icon">
              <span class="icon-fallback">{{ getObjectIconText(selectedCard) }}</span>
              <img
                v-if="getObjectIconUrl(selectedCard)"
                :src="getObjectIconUrl(selectedCard)"
                :alt="selectedCard.name"
                @load="showLoadedIcon"
                @error="hideBrokenIcon"
              >
            </div>
            <div class="detail-title">
              <h3>{{ selectedCard.name }}</h3>
              <div class="detail-meta">
                <span>ID {{ selectedCard.id }}</span>
                <span
                  class="quality-label"
                  :title="getQualityTitle(selectedCard)"
                  v-html="renderFanxiuText(getQualityLabel(selectedCard))"
                ></span>
                <span v-if="getGongfaMetaTail(selectedCard)">{{ getGongfaMetaTail(selectedCard) }}</span>
                <span v-if="getFirstTimelineLabel(selectedCard)">{{ getFirstTimelineLabel(selectedCard) }}</span>
              </div>
            </div>
          </section>

          <div
            v-if="getDisplayLinkedItems(selectedCard.consume_items).length || getDisplayLinkedItems(selectedCard.show_condition_items).length"
            class="linked-item-strip detail-items"
          >
            <FanxiuLinkedItemChip
              v-for="item in getDisplayLinkedItems(selectedCard.consume_items)"
              :key="`consume-${item.id}-${item.count}`"
              :item="item"
            />
            <FanxiuLinkedItemChip
              v-for="item in getDisplayLinkedItems(selectedCard.show_condition_items)"
              :key="`show-${item.id}-${item.count}`"
              :item="item"
              muted
            />
          </div>

          <div v-if="selectedTerms.length" class="term-strip">
            <span v-for="term in selectedTerms" :key="term">{{ term }}</span>
          </div>

          <div v-if="getTimelineValueHints(selectedCard).length" class="time-hint-strip">
            <strong>时间线索</strong>
            <span
              v-for="hint in getTimelineValueHints(selectedCard)"
              :key="`${hint.date}-${hint.time}-${hint.time_code}-${hint.source}-${hint.activity_id}-${hint.relation}-${hint.via_item_id}`"
              :title="getTimelineHintTitle(hint)"
            >
              {{ getTimelineHintLabel(hint) }}
            </span>
          </div>

          <section v-if="getCardDescriptionText(selectedCard)" class="object-section intro-section">
            <h4>简介</h4>
            <div class="plain-rich-text" v-html="renderFanxiuText(getCardDescriptionText(selectedCard), { tone: 'light' })" />
          </section>

          <section
            v-if="loadingSpecialFazeCatalog || specialFazeGroup"
            class="object-section special-faze-section"
          >
            <div class="section-row">
              <h4>特殊法则</h4>
              <span v-if="specialFazeCountText" class="section-count">{{ specialFazeCountText }}</span>
              <span v-else-if="loadingSpecialFazeCatalog" class="section-count">解析中</span>
            </div>
            <div v-if="loadingSpecialFazeCatalog" class="homemake-static-loading">正在读取法则目录...</div>
            <template v-if="specialFazeGroup">
              <div class="special-faze-summary">
                <span v-for="type in splitSpecialFazeTokens(specialFazeGroup.effect_types)" :key="`special-type-${type}`">Type {{ type }}</span>
                <span v-for="reason in splitSpecialFazeTokens(specialFazeGroup.reason_codes)" :key="`special-reason-${reason}`">Reason {{ reason }}</span>
                <span v-if="specialFazeGroup.consume_items">{{ specialFazeGroup.consume_items }}</span>
              </div>

              <div v-if="specialFazeEffectTypes.length" class="special-faze-panel-list">
                <article
                  v-for="effect in specialFazeEffectTypes"
                  :key="`special-effect-${effect.effect_type}`"
                  class="special-faze-panel"
                >
                  <div class="special-faze-panel-head">
                    <strong>Type {{ effect.effect_type }}</strong>
                    <span v-for="tag in getSpecialFazeEffectTags(effect)" :key="`${effect.effect_type}-${tag}`">{{ tag }}</span>
                  </div>
                  <div v-if="effect.tip_texts" class="special-faze-text" v-html="renderFanxiuText(effect.tip_texts, { tone: 'light' })" />
                </article>
              </div>

              <div v-if="specialFazeReasons.length" class="special-faze-reason-list">
                <article
                  v-for="reason in specialFazeReasons"
                  :key="`special-reason-row-${reason.reason}`"
                  class="special-faze-reason"
                >
                  <div class="special-faze-reason-head">
                    <strong>{{ reason.reason }}</strong>
                    <span v-for="tag in getSpecialFazeReasonTags(reason)" :key="`${reason.reason}-${tag}`">{{ tag }}</span>
                  </div>
                  <div class="special-faze-text" v-html="renderFanxiuText(reason.tip_texts, { tone: 'light' })" />
                </article>
              </div>

              <div v-if="specialFazeStages.length" class="special-faze-stage-list">
                <article
                  v-for="stage in specialFazeStages"
                  :key="`special-stage-${stage.source_id}-${stage.faze_id}`"
                  class="special-faze-stage"
                >
                  <div class="special-faze-stage-head">
                    <strong>{{ stage.source_name || stage.stage || stage.source_id }}</strong>
                    <span v-for="tag in getSpecialFazeStageTags(stage)" :key="`${stage.source_id}-${tag}`">{{ tag }}</span>
                  </div>
                  <div v-if="stage.tip_texts" class="special-faze-text" v-html="renderFanxiuText(stage.tip_texts, { tone: 'light' })" />
                </article>
              </div>
            </template>
          </section>

          <section
            v-if="loadingHomeMakeStaticDetail || homeMakeStaticRows.length || homeMakeStaticWarnings.length"
            class="object-section homemake-static-section"
          >
            <div class="section-row">
              <h4>功法效果</h4>
              <span v-if="selectedHomeMakeStaticDetail" class="section-count">
                {{ selectedHomeMakeStaticDetail.counts.rows }} 条 · {{ selectedHomeMakeStaticDetail.source }}
              </span>
              <span v-else-if="loadingHomeMakeStaticDetail" class="section-count">解析中</span>
            </div>
            <div v-if="loadingHomeMakeStaticDetail" class="homemake-static-loading">正在读取静态配置...</div>
            <div v-if="homeMakeStaticWarnings.length" class="homemake-static-warnings">
              <span v-for="warning in homeMakeStaticWarnings" :key="warning">{{ warning }}</span>
            </div>
            <div v-if="homeMakeStaticRows.length" class="homemake-static-list">
              <article
                v-for="(row, rowIndex) in homeMakeStaticRows"
                :key="`${row.section}-${row.active_state}-${row.effect_id || rowIndex}`"
                class="homemake-static-row"
                :class="`state-${row.active_state || 'unknown'}`"
              >
                <div class="homemake-static-label">
                  <strong>{{ getHomeMakeStaticSectionTitle(row) }}</strong>
                  <span v-if="getHomeMakeStaticRowMeta(row)">{{ getHomeMakeStaticRowMeta(row) }}</span>
                </div>
                <div class="homemake-static-text" v-html="renderFanxiuText(row.rich_text)" />
              </article>
            </div>
          </section>

          <section
            v-if="loadingHomeMakeFormulaCatalog || homeMakeFormulaRawGroups.length"
            class="object-section homemake-formula-section"
          >
            <div class="section-row">
              <h4>仙书公式</h4>
              <span v-if="homeMakeFormulaCountText" class="section-count">{{ homeMakeFormulaCountText }}</span>
              <span v-else-if="loadingHomeMakeFormulaCatalog" class="section-count">解析中</span>
            </div>
            <el-input
              v-if="homeMakeFormulaRawGroups.length > 8"
              v-model="homeMakeFormulaQuery"
              :prefix-icon="Search"
              clearable
              class="homemake-formula-filter"
              placeholder="筛公式 / 机制 / Buff"
            />
            <div v-if="loadingHomeMakeFormulaCatalog" class="homemake-static-loading">正在读取公式目录...</div>
            <div v-if="homeMakeFormulaGroups.length" class="homemake-formula-list">
              <article
                v-for="group in homeMakeFormulaGroups"
                :key="`formula-${group.feature_group}`"
                class="homemake-formula-row"
              >
                <div class="homemake-formula-head">
                  <strong>{{ group.side_feature_names || `特性组 ${group.feature_group}` }}</strong>
                  <span v-if="group.buff_names">{{ group.buff_names }}</span>
                </div>
                <div class="homemake-formula-text" v-html="renderFanxiuText(group.sample_rendered_plain)" />
                <div v-if="getHomeMakeFormulaTags(group).length" class="homemake-formula-tags">
                  <span v-for="tag in getHomeMakeFormulaTags(group)" :key="`${group.feature_group}-${tag}`">{{ tag }}</span>
                </div>
              </article>
            </div>
            <div
              v-else-if="homeMakeFormulaRawGroups.length && homeMakeFormulaQuery"
              class="homemake-buff-empty"
            >
              没有匹配公式
            </div>
          </section>

          <section
            v-if="loadingHomeMakeBuffParameterSemantics || homeMakeBuffParameterRawGroups.length"
            class="object-section homemake-buff-section"
          >
            <div class="section-row">
              <h4>仙书机制</h4>
              <span v-if="homeMakeBuffParameterCountText" class="section-count">{{ homeMakeBuffParameterCountText }}</span>
              <span v-else-if="loadingHomeMakeBuffParameterSemantics" class="section-count">解析中</span>
            </div>
            <el-input
              v-if="homeMakeBuffParameterRawGroups.length > 8"
              v-model="homeMakeBuffParameterQuery"
              :prefix-icon="Search"
              clearable
              class="homemake-buff-filter"
              placeholder="筛机制 / 技能 / 标签"
            />
            <div v-if="loadingHomeMakeBuffParameterSemantics" class="homemake-static-loading">正在读取机制分组...</div>
            <div v-if="homeMakeBuffParameterGroups.length" class="homemake-buff-list">
              <article
                v-for="group in homeMakeBuffParameterGroups"
                :key="group.group_key"
                class="homemake-buff-row"
              >
                <div class="homemake-buff-main">
                  <div class="homemake-buff-head">
                    <strong>{{ group.buff_name }}</strong>
                    <span v-if="group.side_jie_names">{{ group.side_jie_names }}</span>
                  </div>
                  <div class="homemake-buff-desc" v-html="renderFanxiuText(group.buff_desc)" />
                  <div v-if="getHomeMakeBuffTags(group).length" class="homemake-buff-tags">
                    <span v-for="tag in getHomeMakeBuffTags(group)" :key="tag">{{ tag }}</span>
                  </div>
                </div>
                <div v-if="group.links.length" class="homemake-buff-links">
                  <button
                    v-for="link in group.links.slice(0, 5)"
                    :key="`${group.group_key}-${link.field}-${link.target_table}-${link.target_id}`"
                    type="button"
                    class="homemake-buff-link-chip"
                    :class="{ actionable: canNavigateHomeMakeBuffLink(link) }"
                    :disabled="!canNavigateHomeMakeBuffLink(link)"
                    :title="getHomeMakeBuffLinkTitle(link)"
                    @click.stop="void navigateHomeMakeBuffLink(link)"
                  >
                    <b>{{ getHomeMakeBuffLinkLabel(link) }}</b>
                    <small>{{ getHomeMakeBuffLinkMeta(link) }}</small>
                  </button>
                  <em v-if="group.link_count > 5">+{{ group.link_count - 5 }}</em>
                </div>
              </article>
            </div>
            <div
              v-else-if="homeMakeBuffParameterRawGroups.length && homeMakeBuffParameterQuery"
              class="homemake-buff-empty"
            >
              没有匹配机制
            </div>
          </section>

          <section v-if="primarySkill" class="object-section">
            <h4>{{ getSkillTitle(primarySkill, 0) }}</h4>
            <div v-if="getSkillMeta(primarySkill)" class="skill-meta">{{ getSkillMeta(primarySkill) }}</div>
            <div v-if="getSkillSections(primarySkill).length" class="rich-section-list skill-section-list">
              <div
                v-for="(section, sectionIndex) in getSkillSections(primarySkill)"
                :key="`primary-skill-section-${sectionIndex}`"
                class="rich-section-block"
              >
                <div
                  v-if="getProgressionSectionTitle(section)"
                  class="rich-section-title"
                  v-html="renderFanxiuText(getProgressionSectionTitle(section))"
                />
                <div v-if="getProgressionSectionLines(section).length" class="rich-section-body">
                  <p
                    v-for="(line, lineIndex) in getProgressionSectionLines(section)"
                    :key="`primary-skill-section-${sectionIndex}-line-${lineIndex}`"
                    :class="{ empty: isBlankProgressionLine(line) }"
                    v-html="renderFanxiuText(line)"
                  />
                </div>
              </div>
            </div>
            <div v-else class="game-rich-text" v-html="renderFanxiuText(getSkillText(primarySkill))" />
          </section>

          <section v-if="secondarySkills.length" class="object-section">
            <h4>其他技能 / 效果</h4>
            <div class="skill-list">
              <article v-for="(skill, index) in secondarySkills" :key="String(skill.row_key ?? skill.id ?? index)" class="skill-item">
                <div class="skill-item-head">
                  <strong>{{ getSkillTitle(skill, index + 1) }}</strong>
                  <span>{{ getSkillMeta(skill) }}</span>
                </div>
                <div v-if="getSkillSections(skill).length" class="rich-section-list compact">
                  <div
                    v-for="(section, sectionIndex) in getSkillSections(skill)"
                    :key="`${skill.row_key ?? skill.id ?? index}-section-${sectionIndex}`"
                    class="rich-section-block"
                  >
                    <div
                      v-if="getProgressionSectionTitle(section)"
                      class="rich-section-title"
                      v-html="renderFanxiuText(getProgressionSectionTitle(section))"
                    />
                    <div v-if="getProgressionSectionLines(section).length" class="rich-section-body">
                      <p
                        v-for="(line, lineIndex) in getProgressionSectionLines(section)"
                        :key="`${skill.row_key ?? skill.id ?? index}-section-${sectionIndex}-line-${lineIndex}`"
                        :class="{ empty: isBlankProgressionLine(line) }"
                        v-html="renderFanxiuText(line)"
                      />
                    </div>
                  </div>
                </div>
                <div v-else class="plain-rich-text compact" v-html="renderFanxiuText(getSkillText(skill))" />
              </article>
            </div>
          </section>

          <section v-if="progressionTabs.length" class="object-section">
            <div class="section-row">
              <h4>进阶链</h4>
              <el-segmented
                v-model="selectedProgressionType"
                :options="progressionTabs.map(tab => ({ label: `${tab.label} ${tab.count}`, value: tab.key }))"
              />
            </div>
            <div class="progression-list">
              <article
                v-for="group in progressionViewGroups"
                :key="group.key"
                class="progression-item"
                :class="{ merged: group.merged }"
              >
                <div class="progression-title">
                  <div class="progression-title-main">
                    <strong :title="getProgressionTitleHint(group)">{{ getProgressionDisplayTitle(group) }}</strong>
                    <span v-if="group.inheritedBadges.length" class="inherit-strip">
                      <el-tooltip
                        v-for="badge in group.inheritedBadges"
                        :key="`${group.key}-${badge.key}`"
                        effect="dark"
                        placement="top-start"
                        popper-class="fanxiu-inherit-tooltip"
                        :show-after="120"
                      >
                        <template #content>
                          <div class="inherit-tooltip-content" v-html="renderInheritedBadgeContent(badge)" />
                        </template>
                        <span class="inherit-badge">
                          {{ badge.label }}
                        </span>
                      </el-tooltip>
                    </span>
                  </div>
                </div>
                <div v-if="group.displayAttrEntries.length" class="attr-strip">
                  <span v-for="attr in group.displayAttrEntries" :key="`${group.key}-${attr.key}`">
                    <b>{{ attr.label }}</b>
                    {{ attr.value }}
                  </span>
                </div>
                <div v-if="shouldShowProgressionItems(group.first, group.startIndex)" class="linked-item-strip progression-items">
                    <FanxiuLinkedItemChip
                      v-for="item in getProgressionDisplayItems(group.first)"
                      :key="`${group.key}-${item.id}-${item.count}`"
                      :item="item"
                      compact
                    />
                  </div>
                <div v-if="shouldRenderProgressionSections(group)" class="progression-section-list">
                  <div
                    v-for="(section, sectionIndex) in getProgressionSections(group.first)"
                    :key="`${group.key}-section-${sectionIndex}`"
                    class="progression-section-block"
                  >
                    <div
                      v-if="getProgressionSectionTitle(section)"
                      class="progression-section-title"
                      v-html="renderFanxiuText(getProgressionSectionTitle(section))"
                    />
                    <div v-if="getProgressionSectionLines(section).length" class="progression-section-body">
                      <p
                        v-for="(line, lineIndex) in getProgressionSectionLines(section)"
                        :key="`${group.key}-section-${sectionIndex}-line-${lineIndex}`"
                        :class="{ empty: isBlankProgressionLine(line) }"
                        v-html="renderFanxiuText(line)"
                      />
                    </div>
                  </div>
                </div>
                <div v-else-if="getProgressionRenderedText(group)" class="plain-rich-text compact" v-html="renderFanxiuText(getProgressionRenderedText(group))" />
                <div v-if="hasFeatureLink(group.first)" class="feature-link">
                  <div class="feature-link-title">
                    <span>{{ getFeatureLinkStatus(group.first) }}</span>
                    <strong>{{ getFeatureLinkTitle(group.first) }}</strong>
                  </div>
                  <div v-if="getFeatureLinkEffects(group.first).length" class="feature-effects">
                    <span v-for="effect in getFeatureLinkEffects(group.first)" :key="`${group.key}-${effect}`">{{ effect }}</span>
                  </div>
                  <div
                    v-else-if="group.first.feature_link?.source_describe"
                    class="feature-static-text"
                    v-html="renderFanxiuText(group.first.feature_link.source_describe)"
                  />
                </div>
                <div v-if="group.displayFazeSummary" class="faze-resource">
                  <div class="faze-title">
                    <span>{{ group.displayFazeSummary.title }}</span>
                  </div>
                  <div v-if="group.displayFazeSummary.tips.length" class="faze-tips">
                    <span v-for="tip in group.displayFazeSummary.tips" :key="`${group.key}-${tip.code}-${tip.text}`">
                      <b v-if="tip.code">{{ tip.code }}</b>
                      {{ tip.text }}
                    </span>
                  </div>
                </div>
              </article>
            </div>
          </section>

          <details class="source-details">
            <summary>配置来源</summary>
            <dl>
              <dt>功法 ID</dt>
              <dd>{{ selectedCard.id }}</dd>
              <dt>配置行</dt>
              <dd>{{ selectedCard.source_row_key || '-' }}</dd>
              <dt>目录</dt>
              <dd>{{ catalogPath }}</dd>
            </dl>
          </details>
        </template>
        <template v-else-if="selectedActivity">
          <section class="detail-head" :class="{ stale: selectedActivity.is_stale }">
            <div class="object-icon">
              <span class="icon-fallback">{{ getObjectIconText(selectedActivity) }}</span>
              <img
                v-if="getObjectIconUrl(selectedActivity)"
                :src="getObjectIconUrl(selectedActivity)"
                :alt="selectedActivity.name"
                @load="showLoadedIcon"
                @error="hideBrokenIcon"
              >
            </div>
            <div class="detail-title">
              <h3>{{ selectedActivity.name }}</h3>
              <div class="detail-meta">
                <span>ID {{ selectedActivity.id }}</span>
                <span v-if="getActivityMeta(selectedActivity)">{{ getActivityMeta(selectedActivity) }}</span>
                <span v-if="selectedActivity.time_kind_name">{{ selectedActivity.time_kind_name }}</span>
                <span v-if="getFirstTimelineLabel(selectedActivity)">{{ getFirstTimelineLabel(selectedActivity) }}</span>
                <span v-if="selectedActivity.is_stale" class="stale-badge">旧版保留</span>
              </div>
            </div>
          </section>

          <div v-if="selectedTerms.length" class="term-strip">
            <span v-for="term in selectedTerms" :key="term">{{ term }}</span>
          </div>

          <div v-if="getActivityWorldlineRows(selectedActivity).length" class="time-hint-strip">
            <strong>服务端日程</strong>
            <span
              v-for="row in getActivityWorldlineRows(selectedActivity)"
              :key="row.key"
              :title="getWorldlineActivityMeta(row)"
            >
              {{ formatWorldlineActivityRange(row) }}
            </span>
          </div>

          <div v-if="getTimelineValueHints(selectedActivity).length" class="time-hint-strip">
            <strong>时间线索</strong>
            <span
              v-for="hint in getTimelineValueHints(selectedActivity)"
              :key="`${hint.date}-${hint.time}-${hint.time_code}-${hint.source}-${hint.activity_id}-${hint.relation}`"
              :title="getTimelineHintTitle(hint)"
            >
              {{ getTimelineHintLabel(hint) }}
            </span>
          </div>

          <div v-if="getActivityLoopRows(selectedActivity).length" class="time-hint-strip">
            <strong>当前服轮换</strong>
            <span
              v-for="row in getActivityLoopRows(selectedActivity)"
              :key="row.key"
            >
              {{ row.label }} · {{ row.value }}
            </span>
          </div>

          <section class="object-section activity-note-section">
            <div class="section-row">
              <h4>星图笔记</h4>
              <span v-if="selectedActivityNote && isVirtualActivityNote(selectedActivityNote)" class="section-count">未创建</span>
              <a
                v-else-if="getActivityNoteDocHref(selectedActivityNote)"
                class="section-count activity-note-open-button"
                :href="getActivityNoteDocHref(selectedActivityNote)"
                target="_blank"
                rel="noopener noreferrer"
                title="打开独立文档"
              >
                文档 {{ noteKey(selectedActivityNote.id) }}
                <TopRight />
              </a>
            </div>
            <UniversalNoteEditor
              :key="String(selectedActivity.id)"
              :model-value="selectedActivityNote"
              :loading="loadingActivityNote"
              :draft-storage-key="getActivityNoteDraftStorageKey(selectedActivity)"
              :on-save="saveActivityNote"
              empty-text="活动笔记加载中..."
              class="activity-note-editor"
              editor-layout="flow"
              :editor-min-height="250"
              :readonly="selectedActivityNote?.can_edit === false"
              :show-private-toggle="false"
              :lock-title="true"
              :lock-note-form="true"
              @update:model-value="onActivityNoteChange"
              @change="onActivityNoteChange"
            />
          </section>

          <section v-if="getActivityDescriptionRows(selectedActivity).length" class="object-section intro-section">
            <div class="activity-text-list">
              <article v-for="row in getActivityDescriptionRows(selectedActivity)" :key="row.label">
                <h4>{{ row.label }}</h4>
                <div class="plain-rich-text" v-html="renderFanxiuText(row.value, { tone: 'light' })" />
              </article>
            </div>
          </section>

          <section
            v-if="getActivityTimeRows(selectedActivity).length || getActivityConditionRows(selectedActivity).length"
            class="object-section"
          >
            <h4>时程 / 条件</h4>
            <dl class="object-field-list">
              <template v-for="row in getActivityTimeRows(selectedActivity)" :key="`time-${row.label}`">
                <dt>{{ row.label }}</dt>
                <dd :title="row.raw || row.value">{{ row.value }}</dd>
              </template>
              <template v-for="row in getActivityConditionRows(selectedActivity)" :key="`condition-${row.label}`">
                <dt>{{ row.label }}</dt>
                <dd :title="row.raw || row.value">{{ row.value }}</dd>
              </template>
            </dl>
          </section>

          <section v-if="getActivityJumpTargetRows(selectedActivity).length" class="object-section item-field-section">
            <h4>入口功能</h4>
            <dl class="object-field-list">
              <template v-for="row in getActivityJumpTargetRows(selectedActivity)" :key="row.label">
                <dt>{{ row.label }}</dt>
                <dd>{{ row.value }}</dd>
              </template>
            </dl>
          </section>

          <section
            v-for="section in selectedActivity.challenge_sections ?? []"
            :key="`challenge-${section.key}`"
            class="object-section activity-challenge-section"
          >
            <div class="section-row">
              <h4>{{ section.title }}</h4>
              <span class="section-count">{{ getActivityChallengeCountText(section) }}</span>
            </div>
            <div v-if="isActivityChallengeRarityMode(section)" class="activity-challenge-rarity-table">
              <a
                v-for="item in getActivityChallengeRarityCards(section)"
                :key="String(item.item_id)"
                class="activity-challenge-rarity-card"
                :class="{ active: isActivityChallengeRarityCardActive(section, item) }"
                :href="getActivityChallengeRarityItemHref(item)"
                role="button"
                tabindex="0"
                @click="handleActivityChallengeRarityCardClick($event, section, item)"
                @keydown.enter.prevent="setActivityChallengeSelectedRank(section, item.rarity_rank)"
                @keydown.space.prevent="setActivityChallengeSelectedRank(section, item.rarity_rank)"
              >
                <span class="activity-challenge-rarity-icon">
                  <img
                    v-if="getActivityChallengeRarityIconUrl(item)"
                    :src="getActivityChallengeRarityIconUrl(item)"
                    :alt="getActivityChallengeRarityItemName(item)"
                    loading="lazy"
                    @load="showLoadedIcon"
                    @error="hideBrokenIcon"
                  >
                </span>
                <span class="activity-challenge-rarity-copy">
                  <span class="activity-challenge-rarity-title">
                    <strong>{{ getActivityChallengeRarityCardTitle(item) }}</strong>
                    <em>{{ getActivityChallengeRarityCountText(item) }}</em>
                  </span>
                  <small>{{ getActivityChallengeRarityCardMeta(item) }}</small>
                </span>
              </a>
            </div>
            <div v-if="getActivityChallengeThresholdSummary(section)" class="activity-challenge-threshold-summary">
              {{ getActivityChallengeThresholdSummary(section) }}
            </div>
            <div v-if="getActivityChallengeStageText(section)" class="activity-challenge-stage-strip">
              <span>{{ getActivityChallengeStageText(section) }}</span>
            </div>
            <details class="activity-challenge-details">
              <summary>
                <span>关卡明细</span>
                <small>{{ getActivityChallengeDisplayLevels(section).length }} 关</small>
              </summary>
              <div class="activity-challenge-table">
                <div class="activity-challenge-row head">
                  <span>关卡</span>
                  <span>通关奖励</span>
                  <span>探索奖励</span>
                </div>
                <div
                  v-for="(level, index) in getActivityChallengeDisplayLevels(section)"
                  :key="getActivityChallengeLevelKey(section.key, level, index)"
                  class="activity-challenge-row"
                >
                  <div class="activity-challenge-level">
                    <strong>{{ getActivityChallengeLevelTitle(level) }}</strong>
                    <small>{{ getActivityChallengeLevelMeta(level) }}</small>
                  </div>
                  <div>{{ isActivityChallengeRarityMode(section) ? (getActivityChallengeVisibleRewardText(level, section, 'clear') || '-') : (getActivityChallengeRewardText(level, 'clear') || '-') }}</div>
                  <div>{{ isActivityChallengeRarityMode(section) ? (getActivityChallengeVisibleRewardText(level, section, 'find') || '-') : (getActivityChallengeRewardText(level, 'find') || '-') }}</div>
                </div>
              </div>
            </details>
          </section>

          <section
            v-for="section in selectedActivity.reward_sections ?? []"
            :key="section.key"
            class="object-section"
          >
            <div class="section-row">
              <h4>{{ section.title }}</h4>
              <span class="section-count">{{ section.count }} 条</span>
            </div>
            <div v-if="getActivityGiftValueRows(section).length" class="activity-gift-value-table-wrap">
              <table class="activity-gift-value-table">
                <thead>
                  <tr>
                    <th>礼包</th>
                    <th>价格</th>
                    <th>数量</th>
                    <th>性价比</th>
                    <th>限购</th>
                    <th>买满累计（抽/元）</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="row in getActivityGiftValueRows(section)" :key="row.key">
                    <td>{{ row.title }}</td>
                    <td>{{ row.priceText }}</td>
                    <td>{{ row.quantityText }}</td>
                    <td>{{ row.unitPriceText }}</td>
                    <td>{{ row.limitText }}</td>
                    <td>{{ row.cumulativeText }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div v-if="isActivityRankRewardSection(section)" class="activity-rank-delta-table">
              <div class="activity-rank-delta-row head">
                <span>档位</span>
                <span>升档增量</span>
              </div>
              <div class="activity-rank-capture-summary">
                <span>已捕捉 {{ getActivityRankGatekeeperCount(section) }} / {{ getActivityRankRewardRows(section).length }} 个档位守门员</span>
                <span v-if="getActivityRankSelfText(section)">{{ getActivityRankSelfText(section) }}</span>
                <span v-if="getActivityRankSelfGatekeeperText(section)">{{ getActivityRankSelfGatekeeperText(section) }}</span>
              </div>
              <div
                v-for="(row, index) in getActivityRankRewardRows(section)"
                :key="getActivityRewardRowKey(section, row, index)"
                class="activity-rank-delta-row"
              >
                <div class="activity-rank-delta-title">
                  <strong>{{ getActivityRewardRowTitle(row, index) }}</strong>
                  <small
                    v-if="getActivityRankRewardCaptureText(row)"
                    :class="{ missing: !getActivityRankRewardRowMeta(row) }"
                  >
                    {{ getActivityRankRewardCaptureText(row) }}
                  </small>
                  <small v-if="getActivityRankRewardCaptureProgress(row)" class="progress">
                    {{ getActivityRankRewardCaptureProgress(row) }}
                  </small>
                </div>
                <div class="activity-rank-delta-items linked-item-strip progression-items">
                  <FanxiuLinkedItemChip
                    v-for="item in getActivityRankRewardDeltaItemsForSection(section, index)"
                    :key="`${section.key}-${row.row_key}-${item.id}-${item.count}`"
                    class="activity-rank-delta-chip"
                    :class="{ negative: Number(item.delta_value || 0) < 0, positive: Number(item.delta_value || 0) > 0 }"
                    :item="item"
                    compact
                    plain-count
                    disable-hover
                    :muted="Number(item.delta_value || 0) < 0"
                  />
                  <span v-if="!getActivityRankRewardDeltaItemsForSection(section, index).length" class="activity-rank-delta-empty">无变化</span>
                </div>
              </div>
            </div>
            <div v-else class="skill-list activity-reward-list">
              <article
                v-for="(row, index) in section.rows"
                :key="getActivityRewardRowKey(section, row, index)"
                class="skill-item activity-reward-row"
              >
                <div class="skill-item-head">
                  <strong>{{ getActivityRewardRowTitle(row, index) }}</strong>
                  <span>{{ getActivityRewardRowMeta(row) }}</span>
                </div>
                <div v-if="row.costs?.length" class="feature-effects">
                  <span v-for="cost in row.costs" :key="cost">消耗 {{ cost }}</span>
                </div>
                <div v-if="row.reward_items?.length" class="linked-item-strip progression-items">
                  <FanxiuLinkedItemChip
                    v-for="item in row.reward_items"
                    :key="`${section.key}-${row.row_key}-${item.id}-${item.count}`"
                    :item="item"
                    compact
                  />
                </div>
                <div
                  v-if="getActivityRawRewardText(row)"
                  class="feature-static-text activity-raw-reward"
                >
                  {{ getActivityRawRewardText(row) }}
                </div>
              </article>
            </div>
          </section>

          <section v-if="getActivityFieldRows(selectedActivity).length" class="object-section item-field-section">
            <h4>字段</h4>
            <dl class="object-field-list">
              <template v-for="row in getActivityFieldRows(selectedActivity)" :key="row.label">
                <dt>{{ row.label }}</dt>
                <dd>{{ row.value }}</dd>
              </template>
            </dl>
          </section>

          <details class="source-details">
            <summary>来源</summary>
            <dl>
              <dt>活动 ID</dt>
              <dd>{{ selectedActivity.id }}</dd>
              <dt>配置行</dt>
              <dd>{{ selectedActivity.source_row_key || '-' }}</dd>
              <dt>目录</dt>
              <dd>{{ catalogPath }}</dd>
            </dl>
          </details>
        </template>
        <template v-else-if="selectedItem">
          <section class="detail-head">
            <div class="object-icon">
              <span class="icon-fallback">{{ getObjectIconText(selectedItem) }}</span>
              <img
                v-if="getObjectIconUrl(selectedItem)"
                :src="getObjectIconUrl(selectedItem)"
                :alt="selectedItem.name"
                @load="showLoadedIcon"
                @error="hideBrokenIcon"
              >
            </div>
            <div class="detail-title">
              <h3>{{ selectedItem.name }}</h3>
              <div class="detail-meta">
                <span>ID {{ selectedItem.id }}</span>
                <span
                  class="quality-label"
                  :title="getQualityTitle(selectedItem)"
                  v-html="renderFanxiuText(getQualityLabel(selectedItem))"
                ></span>
                <span v-if="getItemCategoryLabel(selectedItem)">{{ getItemCategoryLabel(selectedItem) }}</span>
                <span v-if="selectedItem.overlay">堆叠 {{ selectedItem.overlay }}</span>
                <span v-if="getFirstTimelineLabel(selectedItem)">{{ getFirstTimelineLabel(selectedItem) }}</span>
              </div>
            </div>
          </section>

          <div v-if="selectedTerms.length" class="term-strip">
            <span v-for="term in selectedTerms" :key="term">{{ term }}</span>
          </div>

          <div v-if="getTimelineValueHints(selectedItem).length" class="time-hint-strip">
            <strong>时间线索</strong>
            <span
              v-for="hint in getTimelineValueHints(selectedItem)"
              :key="`${hint.date}-${hint.time}-${hint.time_code}-${hint.source}-${hint.activity_id}-${hint.relation}-${hint.reward_row_id}`"
              :title="getTimelineHintTitle(hint)"
            >
              {{ getTimelineHintLabel(hint) }}
            </span>
          </div>

          <section v-if="selectedItem.description" class="object-section intro-section">
            <h4>简介</h4>
            <div class="plain-rich-text" v-html="renderFanxiuText(selectedItem.description, { tone: 'light' })" />
          </section>

          <section v-if="selectedItem.effect_description || selectedItem.effect_details?.length || selectedItem.optional_gift_rewards?.length" class="object-section">
            <h4>效果</h4>
            <div v-if="selectedItem.effect_description" class="game-rich-text" v-html="renderFanxiuText(selectedItem.effect_description)" />
            <div v-for="detail in selectedItem.effect_details || []" :key="`${detail.kind || 'effect'}-${detail.source_id || detail.title}`" class="item-effect-detail">
              <div class="item-effect-detail-title">
                <strong>{{ detail.title || '详细效果' }}</strong>
                <span v-if="detail.subtitle">{{ detail.subtitle }}</span>
              </div>
              <template v-if="isCompressedItemEffectDetail(detail)">
                <div
                  v-for="part in getCompressedItemEffectDetail(detail)?.introParts || []"
                  :key="`${detail.kind || 'effect'}-${detail.source_id || detail.title}-intro-${part}`"
                  class="game-rich-text item-effect-formula-intro"
                  v-html="renderFanxiuText(part)"
                />
                <div class="item-effect-formula-list">
                  <article
                    v-for="group in getCompressedItemEffectDetail(detail)?.groups || []"
                    :key="`${detail.kind || 'effect'}-${detail.source_id || detail.title}-${group.key}`"
                    class="item-effect-formula-row"
                  >
                    <div class="item-effect-formula-title">
                      <strong>{{ group.rangeLabel }}</strong>
                      <span>{{ group.countLabel }}</span>
                    </div>
                    <div class="game-rich-text" v-html="renderFanxiuText(group.text)" />
                  </article>
                </div>
              </template>
              <div v-else class="game-rich-text" v-html="renderFanxiuText(detail.description || detail.plain_description || '')" />
            </div>
            <div v-if="selectedItem.optional_gift_rewards?.length" class="linked-item-strip detail-items optional-gift-items">
              <FanxiuLinkedItemChip
                v-for="item in getDisplayLinkedItems(selectedItem.optional_gift_rewards)"
                :key="`optional-gift-${item.id}-${item.count}`"
                :item="item"
              />
            </div>
          </section>

          <section v-if="progressionTabs.length" class="object-section">
            <div class="section-row">
              <h4>进阶链</h4>
              <el-segmented
                v-model="selectedProgressionType"
                :options="progressionTabs.map(tab => ({ label: `${tab.label} ${tab.count}`, value: tab.key }))"
              />
            </div>
            <div class="progression-list">
              <article
                v-for="group in progressionViewGroups"
                :key="group.key"
                class="progression-item"
                :class="{ merged: group.merged }"
              >
                <div class="progression-title">
                  <div class="progression-title-main">
                    <strong :title="getProgressionTitleHint(group)">{{ getProgressionDisplayTitle(group) }}</strong>
                    <span v-if="group.inheritedBadges.length" class="inherit-strip">
                      <el-tooltip
                        v-for="badge in group.inheritedBadges"
                        :key="`${group.key}-${badge.key}`"
                        effect="dark"
                        placement="top-start"
                        popper-class="fanxiu-inherit-tooltip"
                        :show-after="120"
                      >
                        <template #content>
                          <div class="inherit-tooltip-content" v-html="renderInheritedBadgeContent(badge)" />
                        </template>
                        <span class="inherit-badge">
                          {{ badge.label }}
                        </span>
                      </el-tooltip>
                    </span>
                  </div>
                </div>
                <div v-if="group.displayAttrEntries.length" class="attr-strip">
                  <span v-for="attr in group.displayAttrEntries" :key="`${group.key}-${attr.key}`">
                    <b>{{ attr.label }}</b>
                    {{ attr.value }}
                  </span>
                </div>
                <div v-if="shouldShowProgressionItems(group.first, group.startIndex)" class="linked-item-strip progression-items">
                  <FanxiuLinkedItemChip
                    v-for="item in getProgressionDisplayItems(group.first)"
                    :key="`${group.key}-${item.id}-${item.count}`"
                    :item="item"
                    compact
                  />
                </div>
                <div v-if="group.displayText" class="plain-rich-text compact" v-html="renderFanxiuText(group.displayText)" />
                <div v-if="hasFeatureLink(group.first)" class="feature-link">
                  <div class="feature-link-title">
                    <span>{{ getFeatureLinkStatus(group.first) }}</span>
                    <strong>{{ getFeatureLinkTitle(group.first) }}</strong>
                  </div>
                  <div v-if="getFeatureLinkEffects(group.first).length" class="feature-effects">
                    <span v-for="effect in getFeatureLinkEffects(group.first)" :key="`${group.key}-${effect}`">{{ effect }}</span>
                  </div>
                  <div
                    v-else-if="group.first.feature_link?.source_describe"
                    class="feature-static-text"
                    v-html="renderFanxiuText(group.first.feature_link.source_describe)"
                  />
                </div>
                <div v-if="group.displayFazeSummary" class="faze-resource">
                  <div class="faze-title">
                    <span>{{ group.displayFazeSummary.title }}</span>
                  </div>
                  <div v-if="group.displayFazeSummary.tips.length" class="faze-tips">
                    <span v-for="tip in group.displayFazeSummary.tips" :key="`${group.key}-${tip.code}-${tip.text}`">
                      <b v-if="tip.code">{{ tip.code }}</b>
                      {{ tip.text }}
                    </span>
                  </div>
                </div>
              </article>
            </div>
          </section>

          <section
            v-if="getItemTypeDisplay(selectedItem) || getItemSubTypeDisplay(selectedItem) || getItemIconSourceDisplay(selectedItem) || getItemIconQualityDisplay(selectedItem) || getItemSmallIconQualityDisplay(selectedItem) || formatRawValue(selectedItem.effect_value) || selectedItem.can_use || selectedItem.backpack"
            class="object-section item-field-section"
          >
            <h4>字段</h4>
            <dl class="object-field-list">
              <template v-if="getItemTypeDisplay(selectedItem)">
                <dt>类型</dt>
                <dd>{{ getItemTypeDisplay(selectedItem) }}</dd>
              </template>
              <template v-if="getItemSubTypeDisplay(selectedItem)">
                <dt>子类</dt>
                <dd>{{ getItemSubTypeDisplay(selectedItem) }}</dd>
              </template>
              <template v-if="getItemIconSourceDisplay(selectedItem)">
                <dt>图标来源</dt>
                <dd>{{ getItemIconSourceDisplay(selectedItem) }}</dd>
              </template>
              <template v-if="getItemIconQualityDisplay(selectedItem)">
                <dt>图标复用</dt>
                <dd>{{ getItemIconQualityDisplay(selectedItem) }}</dd>
              </template>
              <template v-if="getItemSmallIconQualityDisplay(selectedItem)">
                <dt>小图标复用</dt>
                <dd>{{ getItemSmallIconQualityDisplay(selectedItem) }}</dd>
              </template>
              <template v-if="formatRawValue(selectedItem.effect_value)">
                <dt>effectValue</dt>
                <dd>{{ formatRawValue(selectedItem.effect_value) }}</dd>
              </template>
              <template v-if="selectedItem.can_use">
                <dt>canUse</dt>
                <dd>{{ selectedItem.can_use }}</dd>
              </template>
              <template v-if="selectedItem.backpack">
                <dt>backpack</dt>
                <dd>{{ selectedItem.backpack }}</dd>
              </template>
            </dl>
          </section>

          <details class="source-details">
            <summary>来源</summary>
            <dl>
              <dt>道具 ID</dt>
              <dd>{{ selectedItem.id }}</dd>
              <dt>配置行</dt>
              <dd>{{ selectedItem.source_row_key || '-' }}</dd>
              <dt>配置表</dt>
              <dd>{{ selectedItem.source_table || '-' }}</dd>
              <dt>目录</dt>
              <dd>{{ catalogPath }}</dd>
            </dl>
          </details>
        </template>
        <div v-else class="empty-state">未选择{{ activeObjectLabel }}</div>
      </main>
    </div>

    <div
      v-if="contextMenu.visible"
      class="wiki-context-menu"
      :style="contextMenuStyle"
      @click.stop
      @contextmenu.prevent
    >
      <button type="button" @click="openContextMenuTarget">在独立页面打开</button>
    </div>
  </div>
  </FanxiuResourceHoverScope>
</template>

<style scoped>
.fanxiu-wiki-page {
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow-y: auto;
  box-sizing: border-box;
  color: #172033;
  background: #fff;
}

.wiki-context-menu {
  position: fixed;
  z-index: 3200;
  min-width: 146px;
  padding: 4px;
  background: #ffffff;
  border: 1px solid #d0d5dd;
  box-shadow: 0 10px 24px rgba(16, 24, 40, 0.16);
}

.wiki-context-menu button {
  width: 100%;
  height: 30px;
  padding: 0 10px;
  color: #172033;
  font: inherit;
  font-size: 13px;
  text-align: left;
  background: transparent;
  border: 0;
  cursor: pointer;
}

.wiki-context-menu button:hover {
  color: #0b63ce;
  background: #eef5ff;
}

.facet-panel {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
  box-sizing: border-box;
  max-height: clamp(198px, 36vh, 390px);
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
  padding: 2px 6px 12px 0;
  border-bottom: 1px solid #eef1f5;
}

.facet-row {
  flex: 0 0 auto;
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  align-items: start;
  min-height: auto;
  column-gap: 12px;
}

.facet-label {
  padding-top: 5px;
  color: #172033;
  font-size: 14px;
  font-weight: 700;
}

.facet-options {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 18px;
  min-width: 0;
}

.facet-option {
  min-height: 28px;
  padding: 0 6px;
  border: 0;
  border-radius: 3px;
  color: #344054;
  background: transparent;
  font: inherit;
  font-size: 14px;
  line-height: 28px;
  white-space: nowrap;
  cursor: pointer;
}

.facet-option-label {
  color: var(--facet-option-color, currentColor);
}

.facet-option:hover {
  background: rgba(150, 123, 63, 0.08);
}

.facet-option:disabled {
  opacity: 0.38;
  cursor: default;
}

.facet-option:disabled:hover {
  background: transparent;
}

.facet-option.read-only {
  cursor: default;
  color: #667085;
  background: #f8fafc;
  box-shadow: inset 0 0 0 1px #e4e7ec;
}

.facet-option.active {
  font-weight: 700;
  background: rgba(255, 246, 220, 0.82);
  box-shadow: inset 0 0 0 1px rgba(174, 128, 38, 0.38);
}

.facet-option small {
  margin-left: 3px;
  color: #98a2b3;
  font-size: 12px;
  font-weight: 500;
}

.icon-facet-option {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  line-height: normal;
}

.icon-facet-preview {
  width: 18px;
  height: 18px;
  object-fit: contain;
  flex: 0 0 auto;
}

.facet-select {
  width: auto;
  min-width: 168px;
  height: 28px;
  padding: 0 28px 0 8px;
  border: 1px solid rgba(174, 128, 38, 0.38);
  border-radius: 3px;
  color: #344054;
  background: #fffaf0;
  font: inherit;
  font-size: 14px;
  line-height: 28px;
}

.facet-more-option {
  color: #8a6728;
  background: rgba(255, 246, 220, 0.62);
  box-shadow: inset 0 0 0 1px rgba(174, 128, 38, 0.24);
}

.facet-more-option:hover {
  background: rgba(255, 238, 190, 0.92);
}


.homemake-overview {
  flex: 0 0 auto;
  margin: 0 0 10px;
  padding: 12px 14px;
  background:
    linear-gradient(90deg, rgba(255, 251, 238, 0.96), rgba(247, 240, 223, 0.9)),
    #f7f0df;
  border: 1px solid rgba(176, 132, 44, 0.32);
}

.homemake-overview-head {
  display: grid;
  grid-template-columns: auto auto minmax(220px, 320px);
  align-items: center;
  gap: 10px 14px;
  margin-bottom: 10px;
}

.homemake-overview-head h3 {
  margin: 0;
  color: #6b480d;
  font-size: 16px;
  line-height: 1.35;
}

.homemake-overview-head > span {
  color: #8d6b2c;
  font-size: 13px;
}

.homemake-overview-filter {
  justify-self: end;
  width: 100%;
}

.homemake-overview-loading,
.homemake-overview-empty {
  color: rgba(79, 60, 22, 0.72);
  font-size: 14px;
  line-height: 1.6;
}

.homemake-overview-list {
  max-height: clamp(190px, 24vh, 300px);
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
  gap: 8px;
  overflow: auto;
  padding-right: 4px;
  scrollbar-gutter: stable;
}

.homemake-overview-row {
  min-width: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 10px;
  padding: 9px 10px;
  background: rgba(255, 255, 255, 0.62);
  border: 1px solid rgba(176, 132, 44, 0.22);
}

.homemake-overview-main {
  min-width: 0;
  display: grid;
  gap: 5px;
}

.homemake-overview-title {
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 7px;
}

.homemake-overview-title strong {
  color: #202532;
  font-size: 15px;
  font-weight: 780;
}

.homemake-overview-title span {
  color: #a36a00;
  font-size: 12px;
}

.homemake-overview-desc {
  overflow: hidden;
  color: #463b29;
  font-size: 14px;
  line-height: 1.45;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.homemake-overview-meta {
  min-width: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.homemake-overview-meta span,
.homemake-overview-links em {
  max-width: 100%;
  padding: 2px 6px;
  overflow: hidden;
  color: #8a5a00;
  background: rgba(255, 251, 238, 0.82);
  border: 1px solid rgba(176, 132, 44, 0.28);
  font-size: 12px;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.homemake-overview-links {
  max-width: 210px;
  display: flex;
  flex-wrap: wrap;
  align-content: start;
  justify-content: flex-end;
  gap: 5px;
}

.homemake-overview-links em {
  font-style: normal;
}

.object-workspace {
  flex: 1 1 420px;
  min-height: 0;
  display: grid;
  grid-template-columns: clamp(320px, 25%, 420px) minmax(0, 1fr);
  overflow: hidden;
  border: 1px solid #dfe4ec;
  background: #f7f1dc;
}

.object-workspace.activity-time-workspace {
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: auto 8px minmax(360px, max-content);
  align-content: start;
  overflow-x: hidden;
  overflow-y: auto;
  background: #ffffff;
}

.object-list {
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #fbfbfb;
  border-right: 1px solid #dfe4ec;
}

.activity-time-workspace .object-list {
  min-width: 0;
  height: var(--activity-period-pane-height, 520px);
  min-height: auto;
  border-right: 0;
}

.activity-time-workspace .object-list-scroll {
  min-width: 0;
  overflow: auto;
}

.activity-time-workspace .object-detail {
  min-height: 360px;
}

.activity-period-resizer {
  height: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-top: 1px solid #dfe4ec;
  border-bottom: 1px solid #dfe4ec;
  background: #f5f7fa;
  cursor: ns-resize;
  user-select: none;
  touch-action: none;
}

.activity-period-resizer:hover,
.activity-period-resizer.is-resizing {
  background: #ecf5ff;
}

.activity-period-resizer-indicator {
  width: 96px;
  height: 4px;
  border-top: 1px solid #cfd6df;
  border-bottom: 1px solid #cfd6df;
  border-radius: 999px;
}

.object-list-scroll {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.object-row {
  width: 100%;
  display: grid;
  grid-template-columns: 46px minmax(0, 1fr);
  gap: 10px;
  padding: 11px 13px;
  border: 0;
  border-bottom: 1px solid #e5e7eb;
  background: transparent;
  text-align: left;
  cursor: pointer;
}

.object-row:hover {
  background: #f3f4f6;
}

.object-row.selected {
  background: #fff8e7;
  box-shadow: inset 3px 0 0 #c28b2c;
}

.object-row.stale {
  background: #f6f6f4;
}

.object-row.stale:hover {
  background: #eeeeeb;
}

.object-row.stale.selected {
  background: #f3eee2;
}

.object-row.stale .object-row-icon,
.detail-head.stale .object-icon {
  filter: grayscale(1);
}

.object-row.stale .object-row-title,
.object-row.stale .object-row-meta,
.object-row.stale .object-row-preview {
  color: #8a8f98;
}

.activity-document-row {
  grid-template-columns: 46px minmax(0, 1fr) 28px;
  align-items: center;
}

.activity-document-open,
.activity-note-open-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: #8a6b33;
  text-decoration: none;
}

.activity-document-open {
  width: 28px;
  height: 28px;
  border: 1px solid #ead7a8;
  border-radius: 4px;
  background: #fffaf0;
}

.activity-document-open:hover {
  color: #1d4ed8;
  border-color: #bfdbfe;
  background: #eff6ff;
}

.activity-document-open svg,
.activity-note-open-button svg {
  width: 14px;
  height: 14px;
}

.object-row-icon,
.object-icon {
  position: relative;
  display: grid;
  place-items: center;
  overflow: hidden;
  color: #fff9d4;
  font-weight: 800;
  text-shadow: 0 2px 8px rgba(0, 31, 62, 0.9);
  border: 1px solid rgba(244, 230, 170, 0.95);
  background:
    radial-gradient(circle at 36% 28%, rgba(255, 255, 255, 0.9), transparent 18%),
    radial-gradient(circle at 70% 72%, rgba(0, 234, 255, 0.72), transparent 24%),
    conic-gradient(from 220deg, #183b89, #1fb6d0, #f8f1b0, #2262a0, #183b89);
}

.object-row-icon img,
.object-icon img {
  position: absolute;
  inset: 0;
  z-index: 1;
  width: 100%;
  height: 100%;
  object-fit: contain;
  padding: 2px;
  box-sizing: border-box;
}

.icon-fallback {
  position: relative;
  z-index: 0;
}

.icon-loaded .icon-fallback {
  visibility: hidden;
}

.object-row-icon {
  width: 44px;
  height: 44px;
  font-size: 22px;
}



.audio-asset-row,
.audio-row-badge {
  width: 44px;
  height: 44px;
  display: grid;
  place-items: center;
  overflow: hidden;
  color: #32615f;
  background: #e8f3f1;
  border: 1px solid #abcac5;
  font-size: 11px;
  font-weight: 800;
  text-transform: uppercase;
}


.object-row-main {
  min-width: 0;
  display: grid;
  gap: 4px;
}

.object-row-title {
  min-width: 0;
  color: #101828;
  font-size: 15px;
  font-weight: 750;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.object-row-meta {
  color: #8a6b33;
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.object-row-preview {
  color: #4b5563;
  font-size: 13px;
  line-height: 1.42;
  display: -webkit-box;
  overflow: hidden;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}


.player-profile-workspace {
  flex: 0 0 auto;
  max-width: 1280px;
  display: grid;
  gap: 12px;
}
















.player-profile-unit-groups .facet-option {
  color: #667085;
}

.player-server-relations {
  justify-self: start;
  max-width: 100%;
}

.player-server-relation-tree {
  width: max-content;
  max-width: 100%;
  overflow-x: auto;
  color: #344054;
  font-size: 13px;
}

.player-server-relation-tree-root {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-height: 28px;
  line-height: 28px;
}

.player-server-relation-tree-root strong {
  color: #101828;
  font-size: 14px;
}

.player-server-relation-tree-root span {
  color: #667085;
  font-size: 12px;
}

.player-server-relation-tree ul {
  position: relative;
  margin: 0;
  padding: 0 0 0 20px;
  list-style: none;
}

.player-server-relation-tree li {
  position: relative;
  min-height: 28px;
  padding-left: 14px;
}

.player-server-relation-tree li::before {
  position: absolute;
  top: 0;
  left: 0;
  width: 10px;
  height: 14px;
  border-bottom: 1px solid #cbd5e1;
  border-left: 1px solid #cbd5e1;
  content: '';
}

.player-server-relation-tree li:not(:last-child)::after {
  position: absolute;
  top: 14px;
  bottom: 0;
  left: 0;
  border-left: 1px solid #cbd5e1;
  content: '';
}

.player-server-relation-tree-row {
  position: relative;
  z-index: 1;
  min-height: 28px;
  line-height: 28px;
  white-space: nowrap;
}

.player-server-relation-group-label {
  color: #101828;
  font-weight: 650;
}

.player-server-relation-server {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.player-server-relation-server span {
  color: #667085;
  font-variant-numeric: tabular-nums;
}

.player-profile-unit-groups .facet-option .facet-option-label,
.player-profile-unit-groups .facet-option small {
  color: #667085;
}

.player-profile-unit-groups .facet-option.active .facet-option-label,
.player-profile-unit-groups .facet-option.active small {
  color: var(--player-profile-unit-color);
}























.player-profile-table th.numeric-head {
  width: 1%;
  text-align: right;
  font-variant-numeric: tabular-nums;
}







































































.player-profile-sort-button::after {
  content: "";
  margin-left: 0;
}



.player-profile-table-wrap {
  justify-self: start;
  width: max-content;
  max-width: 100%;
  overflow-x: auto;
}

.player-profile-region-list {
  display: grid;
  gap: 16px;
  justify-self: start;
  max-width: 100%;
}

.player-profile-region-group {
  display: grid;
  gap: 6px;
  justify-self: start;
  max-width: 100%;
}

.player-profile-region-group > header {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.player-profile-region-group h4 {
  margin: 0;
  color: #101828;
  font-size: 14px;
  font-weight: 700;
}

.player-profile-region-group header span {
  color: #667085;
  font-size: 12px;
}

.player-profile-table {
  width: max-content;
  border-collapse: collapse;
  table-layout: auto;
  font-size: 13px;
}

.player-profile-table th,
.player-profile-table td {
  padding: 7px 10px;
  border-bottom: 1px solid #e5e7eb;
  text-align: left;
  white-space: nowrap;
}

.player-profile-table th {
  color: #475467;
  background: #f8fafc;
  font-weight: 650;
}

.player-profile-name {
  display: block;
  color: #101828;
  font-weight: 650;
}

.player-profile-table small {
  display: block;
  margin-top: 2px;
  width: 640px;
  height: 260px;
}















.player-profile-table td.numeric-cell {
  width: 1%;
  text-align: right;
  color: #9a3412;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
}

.player-profile-table td.numeric-cell.is-stale {
  color: #98a2b3;
  font-weight: 550;
}

.object-pagination {
  flex: 0 0 auto;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
  padding: 8px 10px;
  border-top: 1px solid #e5e7eb;
  background: #fffdfa;
}

.activity-view-tabs {
  display: inline-flex;
  align-items: center;
  gap: 0;
  border: 1px solid #dce2ea;
  border-radius: 8px;
  overflow: hidden;
  background: #ffffff;
}

.activity-view-tab {
  height: 30px;
  padding: 4px 10px;
  border: 0;
  border-radius: 0;
  background: transparent;
  color: #475467;
}

.activity-view-tab:hover:not(.active) {
  background: #f8f9fc;
}

.activity-view-tab.active {
  color: #1d4ed8;
  background: #eff6ff;
}

.activity-period-view {
  min-width: 0;
  height: 100%;
  min-height: 0;
  display: grid;
  gap: 8px;
}

.activity-period-board {
  min-width: 0;
  min-height: 0;
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid #dfe4ec;
  background: #fffdf6;
}

.activity-period-head {
  position: sticky;
  top: 0;
  z-index: 8;
  display: grid;
  grid-template-columns: max-content max-content;
  align-items: center;
  justify-content: start;
  gap: 8px;
  padding: 8px 10px;
  border-bottom: 1px solid #e8edf3;
  background: #ffffff;
}

.activity-period-head h4 {
  margin: 0;
  color: #344054;
  font-size: 13px;
  font-weight: 760;
}

.activity-period-head span {
  color: #667085;
  font-size: 12px;
}

.activity-period-scroll {
  flex: 1;
  width: 100%;
  min-width: 0;
  min-height: 0;
  max-width: 100%;
  overflow: auto;
}

.activity-period-grid {
  min-width: max(100%, calc(var(--activity-period-days) * 96px));
  display: grid;
  grid-template-rows: 54px minmax(240px, calc(var(--activity-period-lanes) * 42px));
}

.activity-period-days,
.activity-period-lanes {
  display: grid;
  grid-template-columns: repeat(var(--activity-period-days), minmax(96px, 1fr));
}

.activity-period-days {
  position: sticky;
  top: 0;
  z-index: 7;
}

.activity-period-day {
  display: grid;
  align-content: center;
  justify-items: center;
  gap: 2px;
  border-right: 1px solid #e5e7eb;
  border-bottom: 1px solid #e5e7eb;
  background: #f7f9fc;
  color: #667085;
}

.activity-period-day.today {
  background: #fff2c7;
  color: #7d5e16;
}

.activity-period-day strong {
  color: #344054;
  font-size: 15px;
  line-height: 1;
}

.activity-period-day span {
  font-size: 12px;
}

.activity-period-lanes {
  position: relative;
  min-height: max(240px, calc(var(--activity-period-lanes) * 42px));
}

.activity-period-column {
  grid-row: 1 / calc(var(--activity-period-lanes) + 1);
  border-right: 1px solid #edf1f6;
  background: rgba(255, 255, 255, 0.72);
}

.activity-period-column.today {
  background: rgba(255, 239, 190, 0.42);
}

.activity-period-block {
  position: absolute;
  z-index: 1;
  box-sizing: border-box;
  min-width: 0;
  min-height: 32px;
  margin: 0 5px;
  padding: 0;
  border: 1px solid rgba(194, 139, 34, 0.58);
  border-radius: 4px;
  background: #f6f1e4;
  color: #4e3b18;
  text-align: left;
  cursor: pointer;
  box-shadow: 0 2px 4px rgba(121, 90, 20, 0.12);
  overflow: visible;
}

.activity-period-block:hover,
.activity-period-block.selected {
  z-index: 3;
  border-color: #b87c14;
  box-shadow: 0 0 0 1px rgba(184, 124, 20, 0.22), 0 4px 10px rgba(121, 90, 20, 0.18);
}

.activity-period-segment {
  position: absolute;
  top: 0;
  bottom: 0;
  min-width: 0;
}

.activity-period-segment.stage-prepare {
  background: linear-gradient(90deg, #e6e1d7 0%, #d8d1c5 100%);
}

.activity-period-segment.stage-active {
  background: linear-gradient(90deg, #ffe894 0%, #ffd55d 52%, #f0b83c 100%);
}

.activity-period-segment.stage-reward {
  background: linear-gradient(90deg, #e3e7ec 0%, #d3d9e0 100%);
}

.activity-period-segment.stage-close {
  background: linear-gradient(90deg, #d4dae2 0%, #c2cbd5 100%);
}

.activity-period-segment.stage-fallback {
  background: linear-gradient(90deg, #fff0b8 0%, #ffe39a 72%, #f2c563 100%);
}

.activity-period-block-text {
  display: block;
  position: absolute;
  z-index: 1;
  padding: 2px 0;
  pointer-events: none;
  box-sizing: border-box;
  min-width: 0;
  max-width: none;
  overflow: visible;
}

.activity-period-block-text span,
.activity-period-block-text small {
  display: block;
  width: 100%;
  box-sizing: border-box;
  padding: 0 8px;
  overflow: visible;
  text-overflow: clip;
  white-space: nowrap;
  overflow-wrap: normal;
  word-break: keep-all;
}

.activity-period-block-text span {
  font-size: 12px;
  font-weight: 700;
  line-height: 1.15;
}

.activity-period-block-text small {
  color: #7d641f;
  font-size: 10px;
  line-height: 1.15;
}


.object-detail {
  min-width: 0;
  min-height: 0;
  overflow: auto;
  padding: 28px 32px 40px;
  background:
    linear-gradient(90deg, rgba(145, 122, 70, 0.13), transparent 14%, transparent 86%, rgba(145, 122, 70, 0.12)),
    radial-gradient(circle at 82% 8%, rgba(255, 255, 255, 0.82), transparent 32%),
    #f7f1dc;
}

.detail-head {
  width: min(100%, 1080px);
  display: flex;
  align-items: center;
  gap: 16px;
  margin: 0 auto 14px;
}

.object-icon {
  width: 86px;
  height: 86px;
  flex: 0 0 auto;
  font-size: 34px;
  box-shadow: 0 2px 12px rgba(24, 55, 98, 0.28), inset 0 0 22px rgba(255, 255, 255, 0.42);
}

.audio-detail-badge {
  width: 86px;
  height: 86px;
  flex: 0 0 auto;
  display: grid;
  place-items: center;
  color: #32615f;
  background: #e8f3f1;
  border: 1px solid #abcac5;
  font-size: 22px;
  font-weight: 850;
}















.detail-title {
  min-width: 0;
  display: grid;
  gap: 7px;
}

.detail-title h3 {
  margin: 0;
  color: #17bfc8;
  font-size: 34px;
  line-height: 1.15;
  font-weight: 800;
  text-shadow: 0 1px 0 rgba(255, 255, 255, 0.78);
}

.detail-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  color: #8a7b61;
  font-size: 13px;
}

.stale-badge {
  color: #737985;
}

.term-strip {
  width: min(100%, 1080px);
  margin: 0 auto 14px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.term-strip span {
  padding: 3px 8px;
  color: #7c5b28;
  font-size: 12px;
  background: rgba(255, 255, 255, 0.52);
  border: 1px solid rgba(165, 132, 69, 0.34);
}

.time-hint-strip {
  width: min(100%, 1080px);
  margin: 0 auto 14px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
  color: #7c5b28;
  font-size: 12px;
}

.time-hint-strip strong {
  padding: 3px 7px;
  color: #8a5e12;
  background: rgba(255, 246, 220, 0.82);
  border: 1px solid rgba(174, 128, 38, 0.34);
}

.time-hint-strip span {
  padding: 3px 8px;
  background: rgba(255, 255, 255, 0.5);
  border: 1px solid rgba(165, 132, 69, 0.26);
}

.linked-item-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.detail-items {
  width: min(100%, 1080px);
  margin: 0 auto 14px;
}

.progression-items {
  margin-top: 8px;
}

.linked-item {
  min-height: 34px;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 3px 9px 3px 4px;
  color: #6f4d17;
  font: inherit;
  font-size: 13px;
  font-weight: 650;
  text-align: left;
  background: rgba(255, 251, 236, 0.82);
  border: 1px solid rgba(191, 151, 70, 0.48);
  cursor: default;
}

.linked-item.clickable {
  cursor: pointer;
}

.linked-item.clickable:hover {
  color: #4d340e;
  background: rgba(255, 246, 205, 0.96);
  border-color: rgba(194, 130, 24, 0.78);
}

.linked-item.muted {
  opacity: 0.72;
}

.linked-item.compact {
  min-height: 28px;
  color: #ead7a5;
  background: rgba(255, 248, 220, 0.08);
  border-color: rgba(255, 212, 95, 0.34);
}

.linked-item-icon {
  width: 28px;
  height: 28px;
  flex: 0 0 auto;
  display: inline-grid;
  place-items: center;
  overflow: hidden;
  background:
    radial-gradient(circle at 35% 25%, rgba(255, 255, 255, 0.74), transparent 22%),
    linear-gradient(135deg, #284d8d, #20b6cc 52%, #efe9ac);
  border: 1px solid rgba(244, 230, 170, 0.86);
}

.linked-item-icon img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.object-section {
  --wiki-term-color: #ffd45f;
  --wiki-number-color: #b9f08f;
  --wiki-variable-color: #44d6df;
  width: min(100%, 1080px);
  margin: 0 auto 14px;
  padding: 18px 26px 22px;
  box-sizing: border-box;
  color: #f7f0df;
  background: rgba(55, 56, 64, 0.95);
  border: 2px solid rgba(211, 190, 132, 0.95);
  box-shadow: 0 14px 34px rgba(50, 36, 18, 0.24);
}

.intro-section {
  --wiki-term-color: #b16a00;
  --wiki-number-color: #2f8f1d;
  --wiki-variable-color: #007f86;
  color: #554733;
  background: rgba(255, 252, 242, 0.74);
  border-color: rgba(193, 164, 92, 0.48);
  box-shadow: none;
}

.activity-note-section {
  color: #554733;
  background: rgba(255, 252, 242, 0.84);
  border-color: rgba(193, 164, 92, 0.48);
  box-shadow: none;
}

.activity-note-section h4 {
  color: #8a6b33;
  border-bottom-color: rgba(138, 107, 51, 0.36);
}

.activity-note-section .section-count {
  color: #8a7656;
}

.activity-note-open-button {
  gap: 4px;
  padding: 0;
  border: 0;
  background: transparent;
  cursor: pointer;
}

.activity-note-open-button:hover {
  color: #1d4ed8;
}

.activity-note-editor {
  min-width: 0;
}

.activity-note-editor :deep(.shared-note-editor) {
  background: transparent;
}

.activity-note-editor :deep(.panel-content) {
  gap: 10px;
}

.activity-note-editor :deep(.editor-header) {
  padding: 0;
  border: 0;
  background: transparent;
}

.activity-note-editor :deep(.editor-shell),
.activity-note-editor :deep(.editor-body),
.activity-note-editor :deep(.editor-main) {
  background: transparent;
}

.activity-challenge-stage-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 10px;
  color: rgba(247, 240, 223, 0.68);
  font-size: 12px;
}

.activity-challenge-stage-strip span {
  padding: 4px 7px;
  background: rgba(255, 244, 208, 0.06);
  border: 1px solid rgba(214, 196, 136, 0.2);
}

.activity-challenge-rarity-table {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 6px;
  margin-bottom: 10px;
}

.activity-challenge-rarity-card {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr);
  gap: 8px;
  align-items: center;
  min-width: 0;
  min-height: 52px;
  padding: 8px 10px;
  color: rgba(247, 240, 223, 0.78);
  text-decoration: none;
  background: rgba(255, 244, 208, 0.06);
  border: 1px solid rgba(214, 196, 136, 0.18);
  cursor: pointer;
}

.activity-challenge-rarity-card:hover,
.activity-challenge-rarity-card.active {
  color: #fff4ca;
  background: rgba(255, 212, 95, 0.1);
  border-color: rgba(255, 212, 95, 0.42);
}

.activity-challenge-rarity-icon {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  overflow: hidden;
  background: rgba(255, 251, 230, 0.08);
  border: 1px solid rgba(214, 196, 136, 0.28);
}

.activity-challenge-rarity-icon img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.activity-challenge-rarity-copy {
  display: grid;
  gap: 3px;
  min-width: 0;
}

.activity-challenge-rarity-title {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
  align-items: baseline;
  min-width: 0;
}

.activity-challenge-rarity-title strong,
.activity-challenge-rarity-title em,
.activity-challenge-rarity-copy small {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.activity-challenge-rarity-title strong {
  color: #efd98f;
  font-size: 13px;
}

.activity-challenge-rarity-title em {
  color: #fff0a8;
  font-size: 12px;
  font-style: normal;
  font-weight: 700;
}

.activity-challenge-rarity-copy small {
  color: rgba(247, 240, 223, 0.54);
  font-size: 11px;
}

.activity-challenge-threshold-summary {
  margin-bottom: 10px;
  color: rgba(247, 240, 223, 0.62);
  font-size: 12px;
  line-height: 1.45;
}

.activity-challenge-details {
  border: 1px solid rgba(214, 196, 136, 0.2);
  background: rgba(255, 244, 208, 0.04);
}

.activity-challenge-details summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 10px;
  color: #efd98f;
  font-size: 13px;
  font-weight: 740;
  cursor: pointer;
  user-select: none;
}

.activity-challenge-details summary small {
  color: rgba(247, 240, 223, 0.56);
  font-size: 12px;
  font-weight: 500;
}

.activity-challenge-table {
  display: grid;
  gap: 0;
  min-width: 0;
  overflow-x: auto;
  border-top: 1px solid rgba(214, 196, 136, 0.2);
}

.activity-challenge-row {
  display: grid;
  grid-template-columns: 118px minmax(220px, 0.95fr) minmax(260px, 1.2fr);
  min-width: 720px;
  border-top: 1px solid rgba(214, 196, 136, 0.14);
}

.activity-challenge-row:first-child {
  border-top: 0;
}

.activity-challenge-row > span,
.activity-challenge-row > div {
  min-width: 0;
  padding: 7px 9px;
  overflow: hidden;
  color: rgba(247, 240, 223, 0.82);
  font-size: 12px;
  line-height: 1.42;
  text-overflow: ellipsis;
  white-space: nowrap;
  border-left: 1px solid rgba(214, 196, 136, 0.12);
}

.activity-challenge-row > span:first-child,
.activity-challenge-row > div:first-child {
  border-left: 0;
}

.activity-challenge-row.head {
  background: rgba(255, 244, 208, 0.08);
}

.activity-challenge-row.head span {
  color: #efe2ad;
  font-weight: 700;
}

.activity-challenge-level {
  display: grid;
  gap: 2px;
}

.activity-challenge-level strong,
.activity-challenge-level small {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.activity-challenge-level strong {
  color: #fff5cf;
  font-size: 13px;
}

.activity-challenge-level small {
  color: rgba(247, 240, 223, 0.52);
  font-size: 11px;
}

.object-section h4 {
  width: max-content;
  min-width: 148px;
  margin: 0 0 12px;
  padding-bottom: 5px;
  color: #efe2ad;
  font-size: 20px;
  font-weight: 760;
  border-bottom: 2px solid rgba(214, 196, 136, 0.56);
}

.intro-section h4 {
  color: #8a6b33;
  border-bottom-color: rgba(138, 107, 51, 0.36);
}

.audio-player-section audio {
  width: 100%;
  margin-bottom: 14px;
}

.audio-player-toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 8px;
}

.homemake-static-section {
  background: rgba(57, 58, 66, 0.97);
}

.homemake-buff-section {
  background: #f7f0df;
  border-color: rgba(176, 132, 44, 0.28);
}

.homemake-formula-section {
  background: #fbf7eb;
  border-color: rgba(176, 132, 44, 0.28);
}

.special-faze-section {
  line-height: 1.35;
}

.special-faze-summary,
.special-faze-panel-head,
.special-faze-reason-head,
.special-faze-stage-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 7px;
}

.special-faze-summary {
  margin-bottom: 12px;
}

.special-faze-summary span,
.special-faze-panel-head span,
.special-faze-reason-head span,
.special-faze-stage-head span {
  padding: 2px 7px;
  color: #f3d37a;
  font-size: 12px;
  background: rgba(255, 212, 95, 0.1);
  border: 1px solid rgba(255, 212, 95, 0.26);
}

.special-faze-panel-list,
.special-faze-reason-list,
.special-faze-stage-list {
  display: grid;
  gap: 10px;
}

.special-faze-panel-list,
.special-faze-reason-list {
  margin-bottom: 12px;
}

.special-faze-panel,
.special-faze-reason,
.special-faze-stage {
  display: grid;
  gap: 6px;
  padding: 10px 0 11px;
  border-bottom: 1px solid rgba(214, 196, 136, 0.22);
}

.special-faze-panel:last-child,
.special-faze-reason:last-child,
.special-faze-stage:last-child {
  border-bottom: 0;
}

.special-faze-panel-head strong,
.special-faze-reason-head strong,
.special-faze-stage-head strong {
  color: #fff5cf;
  font-size: 17px;
  font-weight: 760;
}

.special-faze-text {
  color: #f7f0df;
  font-size: 15px;
  line-height: 1.62;
}

.homemake-buff-section h4,
.homemake-formula-section h4 {
  color: #8a6b33;
  border-bottom-color: rgba(138, 107, 51, 0.36);
}

.homemake-buff-section .section-count,
.homemake-formula-section .section-count {
  color: rgba(79, 60, 22, 0.68);
}

.homemake-buff-filter,
.homemake-formula-filter {
  max-width: 320px;
  margin: -2px 0 12px;
}

.homemake-static-list {
  display: grid;
  gap: 14px;
}

.homemake-static-row {
  display: grid;
  grid-template-columns: 118px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
  padding: 8px 0 10px;
  border-bottom: 1px solid rgba(226, 204, 138, 0.18);
}

.homemake-static-row:last-child {
  border-bottom: 0;
}

.homemake-static-row.state-base .homemake-static-label strong {
  color: #efe2ad;
}

.homemake-static-row.state-active .homemake-static-label strong {
  color: #35e0e0;
}

.homemake-static-label {
  display: grid;
  gap: 4px;
  color: rgba(247, 240, 223, 0.58);
  font-size: 12px;
  line-height: 1.35;
}

.homemake-static-label strong {
  color: #efe2ad;
  font-size: 17px;
  font-weight: 780;
}

.homemake-static-label span {
  overflow-wrap: anywhere;
}

.homemake-static-text {
  color: #f7f0df;
  font-size: 19px;
  line-height: 1.62;
  word-break: break-word;
}

.homemake-static-loading,
.homemake-static-warnings {
  color: rgba(247, 240, 223, 0.72);
  font-size: 14px;
  line-height: 1.6;
}

.homemake-static-warnings {
  display: grid;
  gap: 4px;
  margin-bottom: 12px;
  color: #ffd45f;
}

.homemake-buff-section .homemake-static-loading,
.homemake-formula-section .homemake-static-loading {
  color: rgba(79, 60, 22, 0.72);
}

.homemake-buff-list {
  display: grid;
  gap: 10px;
}

.homemake-buff-empty {
  color: rgba(79, 60, 22, 0.72);
  font-size: 14px;
  line-height: 1.6;
}

.homemake-buff-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(160px, 28%);
  gap: 14px;
  align-items: start;
  padding: 10px 0 12px;
  border-bottom: 1px solid rgba(176, 132, 44, 0.22);
}

.homemake-buff-row:last-child {
  border-bottom: 0;
}

.homemake-buff-main {
  display: grid;
  gap: 7px;
  min-width: 0;
}

.homemake-buff-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
}

.homemake-buff-head strong {
  color: #262633;
  font-size: 18px;
  font-weight: 780;
}

.homemake-buff-head span {
  color: #a36a00;
  font-size: 13px;
}

.homemake-buff-desc {
  color: #3f3a30;
  font-size: 16px;
  line-height: 1.55;
  word-break: break-word;
}

.homemake-buff-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.homemake-buff-tags span,
.homemake-buff-link-chip,
.homemake-buff-links em {
  border: 1px solid rgba(176, 132, 44, 0.32);
  background: rgba(255, 251, 238, 0.82);
  color: #8a5a00;
  font-size: 12px;
  line-height: 1.3;
}

.homemake-buff-tags span {
  padding: 3px 7px;
}

.homemake-buff-links {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 6px;
}

.homemake-buff-link-chip {
  appearance: none;
  display: grid;
  gap: 2px;
  max-width: 190px;
  padding: 5px 7px;
  text-align: left;
}

.homemake-buff-link-chip.actionable {
  cursor: pointer;
  border-color: rgba(176, 132, 44, 0.52);
}

.homemake-buff-link-chip.actionable:hover {
  background: #fff4ca;
}

.homemake-buff-link-chip:disabled {
  cursor: default;
}

.homemake-buff-link-chip b {
  overflow: hidden;
  color: #654000;
  font-size: 12px;
  font-weight: 700;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.homemake-buff-link-chip small {
  overflow: hidden;
  color: rgba(101, 64, 0, 0.66);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.homemake-buff-links em {
  align-self: start;
  padding: 5px 7px;
  font-style: normal;
}

.homemake-formula-list {
  display: grid;
  gap: 10px;
}

.homemake-formula-row {
  display: grid;
  gap: 7px;
  padding: 10px 0 12px;
  border-bottom: 1px solid rgba(176, 132, 44, 0.2);
}

.homemake-formula-row:last-child {
  border-bottom: 0;
}

.homemake-formula-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
}

.homemake-formula-head strong {
  color: #262633;
  font-size: 18px;
  font-weight: 780;
}

.homemake-formula-head span {
  color: #9b5a00;
  font-size: 13px;
}

.homemake-formula-text {
  color: #3f3a30;
  font-size: 16px;
  line-height: 1.58;
  white-space: pre-wrap;
  word-break: break-word;
}

.homemake-formula-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.homemake-formula-tags span {
  border: 1px solid rgba(176, 132, 44, 0.32);
  background: rgba(255, 251, 238, 0.82);
  color: #8a5a00;
  padding: 3px 7px;
  font-size: 12px;
  line-height: 1.3;
}

.section-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}

.section-row h4 {
  margin-bottom: 0;
}

.section-count {
  color: rgba(247, 240, 223, 0.62);
  font-size: 13px;
}

.skill-meta,
.skill-item-head,
.progression-title {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px 14px;
  color: rgba(247, 240, 223, 0.72);
  font-size: 13px;
}

.skill-item-head strong,
.progression-title strong {
  color: #f7f0df;
  font-size: 16px;
}

.progression-title-main {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 7px;
}

.game-rich-text,
.plain-rich-text {
  color: #f7f0df;
  font-size: 17px;
  line-height: 1.55;
  word-break: break-word;
}

.intro-section .plain-rich-text {
  color: #554733;
}

.game-rich-text {
  padding-top: 12px;
}

.item-effect-detail {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid rgba(239, 217, 143, 0.3);
}

.item-effect-detail-title {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: baseline;
  color: #f7f0df;
}

.item-effect-detail-title strong {
  font-size: 16px;
}

.item-effect-detail-title span {
  color: rgba(247, 240, 223, 0.68);
  font-size: 13px;
}

.item-effect-formula-intro {
  color: rgba(247, 240, 223, 0.84);
}

.item-effect-formula-list {
  display: grid;
  gap: 12px;
  padding-top: 12px;
}

.item-effect-formula-row {
  display: grid;
  gap: 4px;
  padding: 8px 0 10px 12px;
  border-left: 2px solid rgba(239, 217, 143, 0.38);
}

.item-effect-formula-title {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
}

.item-effect-formula-title strong {
  color: #ffd45f;
  font-size: 15px;
  font-weight: 780;
}

.item-effect-formula-title span {
  color: rgba(247, 240, 223, 0.58);
  font-size: 12px;
}

.item-effect-formula-row .game-rich-text {
  padding-top: 2px;
}

.plain-rich-text.compact {
  padding-top: 8px;
  font-size: 15px;
  line-height: 1.5;
}

.rich-section-list,
.progression-section-list {
  display: grid;
  gap: 14px;
  margin-top: 10px;
}

.rich-section-block,
.progression-section-block {
  display: grid;
  gap: 5px;
  padding: 2px 0 2px 10px;
  border-left: 2px solid rgba(239, 217, 143, 0.34);
}

.rich-section-title,
.progression-section-title {
  color: #ffd45f;
  font-size: 15px;
  font-weight: 760;
  line-height: 1.45;
}

.rich-section-body,
.progression-section-body {
  display: grid;
  gap: 2px;
}

.rich-section-body p,
.progression-section-body p {
  margin: 0;
  color: rgba(247, 240, 223, 0.9);
  font-size: 15px;
  line-height: 1.55;
  word-break: break-word;
}

.rich-section-body p.empty,
.progression-section-body p.empty {
  min-height: 1.35em;
}

.skill-section-list {
  padding-top: 12px;
}

.rich-section-list.compact {
  margin-top: 8px;
}

.rich-section-list.compact .rich-section-title,
.rich-section-list.compact .rich-section-body p {
  font-size: 14px;
}

.skill-list,
.progression-list,
.activity-text-list {
  display: grid;
  gap: 18px;
}

.activity-text-list article {
  display: grid;
  gap: 4px;
}

.item-field-section {
  color: #f7f0df;
}

.object-field-list {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 8px 14px;
  margin: 0;
  color: rgba(247, 240, 223, 0.82);
  font-size: 14px;
}

.object-field-list dt {
  color: #efd98f;
}

.object-field-list dd {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
}

.skill-item,
.progression-item,
.progression-item.merged {
  background: rgba(255, 212, 95, 0.06);
  border-left-color: rgba(68, 214, 223, 0.78);
}

.progression-item.merged .progression-title strong {
  color: #44d6df;
}

.inherit-strip {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}

.inherit-badge {
  display: inline-flex;
  padding: 2px 7px;
  color: rgba(247, 240, 223, 0.72);
  font-size: 12px;
  background: rgba(255, 244, 208, 0.06);
  border: 1px solid rgba(239, 217, 143, 0.18);
  cursor: default;
}

:global(.fanxiu-inherit-tooltip) {
  max-width: min(760px, calc(100vw - 48px));
  border: 1px solid rgba(239, 217, 143, 0.28) !important;
  background: #3f4149 !important;
  box-shadow: 0 12px 28px rgba(0, 0, 0, 0.28);
}

:global(.fanxiu-inherit-tooltip .el-popper__arrow::before) {
  border-color: rgba(239, 217, 143, 0.28) !important;
  background: #3f4149 !important;
}

:global(.fanxiu-inherit-tooltip .inherit-tooltip-content) {
  max-width: min(720px, calc(100vw - 72px));
  max-height: min(520px, 62vh);
  overflow: auto;
  color: #f7f0df;
  font-size: 14px;
  line-height: 1.55;
  white-space: normal;
  word-break: break-word;
}

:global(.fanxiu-inherit-tooltip .inherit-tooltip-title) {
  margin-bottom: 6px;
  color: #44d6df;
  font-weight: 700;
}

:global(.fanxiu-inherit-tooltip .inherit-tooltip-entry) {
  display: flex;
  gap: 7px;
  align-items: baseline;
}

:global(.fanxiu-inherit-tooltip .inherit-tooltip-entry + .inherit-tooltip-entry) {
  margin-top: 4px;
}

:global(.fanxiu-inherit-tooltip .inherit-tooltip-entry b) {
  flex: 0 0 auto;
  color: #ffd45f;
  font-weight: 700;
}

:global(.fanxiu-inherit-tooltip .wiki-term),
:global(.fanxiu-inherit-tooltip .fanxiu-rich-term) {
  color: #ffd45f;
  font-weight: 700;
}

:global(.fanxiu-inherit-tooltip .wiki-number),
:global(.fanxiu-inherit-tooltip .fanxiu-rich-number) {
  color: #b9f08f;
  font-weight: 700;
}

:global(.fanxiu-inherit-tooltip .wiki-variable),
:global(.fanxiu-inherit-tooltip .fanxiu-rich-variable) {
  color: #44d6df;
  font-weight: 800;
}

.attr-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.attr-strip span {
  display: inline-flex;
  gap: 4px;
  padding: 2px 8px;
  background: rgba(255, 244, 208, 0.08);
  border: 1px solid rgba(239, 217, 143, 0.22);
  color: rgba(247, 240, 223, 0.88);
  font-size: 13px;
}

.attr-strip b {
  color: #efd98f;
}

.feature-link {
  display: grid;
  gap: 7px;
  margin-top: 10px;
  padding: 9px 10px;
  background: rgba(68, 214, 223, 0.08);
  border: 1px solid rgba(68, 214, 223, 0.24);
}

.feature-link-title {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  color: rgba(247, 240, 223, 0.62);
  font-size: 13px;
}

.feature-link-title strong {
  color: #44d6df;
  font-size: 14px;
}

.feature-effects {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.feature-effects span {
  padding: 2px 6px;
  color: rgba(247, 240, 223, 0.82);
  font-size: 12px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.1);
}

.feature-static-text {
  color: rgba(247, 240, 223, 0.84);
  font-size: 13px;
  line-height: 1.45;
}

.activity-gift-value-table-wrap {
  margin-bottom: 12px;
  overflow-x: auto;
  border: 1px solid rgba(239, 217, 143, 0.24);
  background: rgba(255, 244, 208, 0.05);
}

.activity-gift-value-table {
  width: 100%;
  min-width: 620px;
  border-collapse: collapse;
  color: rgba(247, 240, 223, 0.88);
  font-size: 13px;
  table-layout: fixed;
}

.activity-gift-value-table th,
.activity-gift-value-table td {
  padding: 8px 10px;
  border-bottom: 1px solid rgba(239, 217, 143, 0.14);
  text-align: left;
  vertical-align: middle;
}

.activity-gift-value-table th {
  color: #efd98f;
  font-weight: 760;
  background: rgba(255, 244, 208, 0.08);
}

.activity-gift-value-table td:not(:first-child),
.activity-gift-value-table th:not(:first-child) {
  text-align: right;
}

.activity-gift-value-table td:first-child,
.activity-gift-value-table th:first-child,
.activity-gift-value-table td:last-child,
.activity-gift-value-table th:last-child {
  text-align: left;
}

.activity-gift-value-table tbody tr:last-child td {
  border-bottom: 0;
}

.activity-gift-value-table tbody tr:hover {
  background: rgba(255, 244, 208, 0.06);
}

.activity-rank-delta-table {
  display: grid;
  border: 1px solid rgba(239, 217, 143, 0.22);
  background: rgba(255, 244, 208, 0.04);
}

.activity-rank-delta-row {
  display: grid;
  grid-template-columns: minmax(190px, 0.34fr) minmax(360px, 1fr);
  min-width: 720px;
  border-top: 1px solid rgba(239, 217, 143, 0.14);
}

.activity-rank-delta-row:first-child {
  border-top: 0;
}

.activity-rank-delta-row.head {
  color: #efd98f;
  font-size: 13px;
  font-weight: 760;
  background: rgba(255, 244, 208, 0.08);
}

.activity-rank-capture-empty {
  min-width: 720px;
  padding: 8px 10px;
  color: rgba(247, 240, 223, 0.58);
  font-size: 12px;
  border-top: 1px solid rgba(239, 217, 143, 0.14);
}

.activity-rank-capture-summary {
  display: grid;
  gap: 3px;
  min-width: 720px;
  padding: 8px 10px;
  color: #fff0a8;
  font-size: 12px;
  font-weight: 700;
  border-top: 1px solid rgba(239, 217, 143, 0.18);
  background: rgba(255, 244, 208, 0.06);
}

.activity-rank-delta-row > span,
.activity-rank-delta-row > div {
  min-width: 0;
  padding: 8px 10px;
  border-left: 1px solid rgba(239, 217, 143, 0.12);
}

.activity-rank-delta-row > span:first-child,
.activity-rank-delta-row > div:first-child {
  border-left: 0;
}

.activity-rank-delta-title {
  display: grid;
  gap: 3px;
  align-content: start;
}

.activity-rank-delta-title strong,
.activity-rank-delta-title small {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.activity-rank-delta-title strong {
  color: #fff4ca;
  font-size: 14px;
}

.activity-rank-delta-title small,
.activity-rank-delta-empty {
  color: rgba(247, 240, 223, 0.56);
  font-size: 12px;
}

.activity-rank-delta-title small:not(.missing) {
  color: #d9e9ff;
}

.activity-rank-delta-title small.progress {
  color: rgba(247, 240, 223, 0.62);
}

.activity-rank-delta-title small.missing {
  color: rgba(247, 240, 223, 0.42);
}

.activity-rank-delta-items {
  align-content: start;
}

.activity-rank-delta-chip.positive {
  color: #fff0a8;
  border-color: rgba(239, 217, 143, 0.54);
  background: rgba(255, 244, 208, 0.08);
}

.activity-rank-delta-chip.negative {
  color: #9fd3ff;
  border-color: rgba(109, 166, 215, 0.5);
  background: rgba(109, 166, 215, 0.12);
}

.activity-reward-row {
  display: grid;
  gap: 8px;
}

.activity-raw-reward {
  padding-top: 4px;
  color: rgba(247, 240, 223, 0.64);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  overflow-wrap: anywhere;
}

.faze-resource {
  display: grid;
  gap: 8px;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid rgba(239, 217, 143, 0.2);
}

.faze-title {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  color: #44d6df;
  font-weight: 700;
}

.faze-title small {
  color: rgba(247, 240, 223, 0.5);
  font-size: 12px;
  font-weight: 500;
}

.faze-tips {
  display: grid;
  gap: 5px;
  color: rgba(247, 240, 223, 0.86);
  font-size: 13px;
  line-height: 1.45;
}

.faze-tips span {
  overflow-wrap: anywhere;
}

.faze-tips b {
  margin-right: 6px;
  color: #ffd45f;
}

:deep(.wiki-term),
:deep(.fanxiu-rich-term) {
  color: var(--wiki-term-color, #ffd45f);
  font-weight: 700;
}

:deep(.wiki-number),
:deep(.fanxiu-rich-number) {
  color: var(--wiki-number-color, #b9f08f);
  font-weight: 700;
}

:deep(.wiki-variable),
:deep(.fanxiu-rich-variable) {
  color: var(--wiki-variable-color, #44d6df);
  font-weight: 800;
}

:deep(.wiki-resource-link),
:deep(.fanxiu-resource-link) {
  color: inherit;
  font-weight: 800;
  text-decoration: underline;
  text-decoration-color: rgba(68, 214, 223, 0.65);
  text-decoration-thickness: 1px;
  text-underline-offset: 3px;
  cursor: pointer;
}

:deep(.wiki-resource-link:hover),
:deep(.fanxiu-resource-link:hover) {
  color: #44d6df;
  text-decoration-color: currentColor;
}

:deep(.wiki-rich-color .wiki-term),
:deep(.wiki-rich-color .wiki-number),
:deep(.wiki-rich-color .wiki-variable),
:deep(.wiki-rich-color .fanxiu-rich-term),
:deep(.wiki-rich-color .fanxiu-rich-number),
:deep(.wiki-rich-color .fanxiu-rich-variable) {
  color: inherit;
  font-weight: inherit;
}

.source-details {
  width: min(100%, 1080px);
  margin: 8px auto 0;
  color: #806f50;
  font-size: 12px;
}

.source-details summary {
  width: max-content;
  cursor: pointer;
}

.source-details dl {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 5px 12px;
  margin: 8px 0 0;
}

.source-details dt {
  color: #9a7a45;
}

.source-details dd {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
}

.empty-state {
  padding: 24px;
  color: #98a2b3;
  font-size: 14px;
}

@media (max-width: 1100px) {
  .object-workspace {
    grid-template-columns: clamp(300px, 32%, 380px) minmax(0, 1fr);
  }

  .object-detail {
    padding: 22px 24px 34px;
  }

  .detail-title h3 {
    font-size: 29px;
  }
}

@media (max-width: 900px) {
  .fanxiu-wiki-page {
    padding: 14px;
  }

  .toolbar {
    flex-wrap: wrap;
  }


  .facet-row {
    grid-template-columns: 58px minmax(0, 1fr);
    column-gap: 8px;
  }

  .facet-options {
    gap: 2px 12px;
  }

  .facet-panel {
    max-height: clamp(168px, 33vh, 300px);
  }

  .homemake-overview-head {
    grid-template-columns: 1fr;
    align-items: start;
  }

  .homemake-overview-filter {
    justify-self: stretch;
  }

  .homemake-overview-list {
    grid-template-columns: 1fr;
  }

  .homemake-overview-row {
    grid-template-columns: 1fr;
  }

  .homemake-overview-links {
    max-width: none;
    justify-content: flex-start;
  }

  .object-workspace {
    grid-template-columns: 1fr;
  }

  .object-list {
    max-height: 42vh;
    border-right: 0;
    border-bottom: 1px solid #dfe4ec;
  }

  .activity-time-workspace .object-list {
    max-height: none;
  }

  .detail-head {
    align-items: flex-start;
  }

  .object-icon {
    width: 66px;
    height: 66px;
    font-size: 27px;
  }

  .detail-title h3 {
    font-size: 25px;
  }

  .object-section {
    padding: 16px 18px 20px;
  }

  .homemake-static-row {
    grid-template-columns: 1fr;
    gap: 6px;
  }

  .homemake-buff-row {
    grid-template-columns: 1fr;
  }

  .homemake-buff-links {
    justify-content: flex-start;
  }

  .homemake-static-text {
    font-size: 17px;
  }

  .activity-view-tab {
    height: 26px;
    padding: 3px 8px;
    font-size: 12px;
  }
}
</style>
