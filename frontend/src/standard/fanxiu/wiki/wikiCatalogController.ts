import { compactText, formatCountLabel, formatRawValue, splitFanxiuList, uniqueLabels } from './wikiPresentation'
import {
  buildProgressionDisplayGroups, buildProgressionViewGroups, getProgressionDisplayTitle,
  getFeatureLinkTitle, getFeatureLinkStatus, getFeatureLinkEffects, getProgressionSummary, PROGRESSION_LABELS, PROGRESSION_ORDER,
  getProgressionRenderedText, getProgressionSectionLines, getProgressionSections, getProgressionSectionTitle,
  getProgressionTitleHint, hasFeatureLink, isBlankProgressionLine, progressionConsumeSignature,
  shouldRenderProgressionSections, splitProgressionSectionsFromText,
  type ProgressionInheritedBadge,
} from './wikiProgression'
import { withDynamicFacetCounts, type FacetCountOption, type FacetFilterMap } from './wikiFacetCounts'
import { getFirstTimelineHint, getFirstTimelineLabel, getFirstTimelineShortLabel, getTimelineHintLabel, getTimelineHintTitle,
  getTimelineHints, getTimelineValueHints } from './wikiTimeline'
import type { WikiCatalogActions, WikiCatalogFacetRow, WikiCatalogRow, WikiCatalogSidebarSnapshot, WikiCatalogSnapshot } from './wikiCatalogContract'
import type { WikiActivityDetailView } from './WikiActivityDetail'
import type { WikiGongfaDetailView, WikiGongfaOverviewView } from './WikiGongfaDetail'
import { isAuxiliaryWikiTab, normalizeWikiTab, PAGE_CONFIG_STORAGE_KEY, WIKI_TABS, type WikiTab } from './wikiTabs'
import { createWorkspaceState } from '@/utils/workspaceState'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref, type BrowserQuery } from '@/router/resolveCompatibility'
import { createNoteRepository, noteKey, type NoteNode } from '@/api/noteRepository'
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

interface WikiCatalogOptions {
  navigation: ReactRouteServices['navigation']
  route: ReactRouteServices['route']
  signal: AbortSignal
  publish(view: WikiCatalogSnapshot, actions: WikiCatalogActions): void
}

export function createWikiCatalogController(options: WikiCatalogOptions) {
  options.signal.throwIfAborted()
  const workspace = createWorkspaceState()
  const { cell: ref, computed, watch, afterUpdate: nextTick } = workspace
  const route = ref(options.route)
  const props = {
    signal: options.signal, publish: options.publish, resolveHref: options.navigation.resolve,
    get route() { return route.value },
    replaceQuery(query: BrowserQuery) {
      if (options.signal.aborted) return
      const { fullPath, path, hash } = route.value
      options.navigation.replaceCurrent?.(fullPath, compatibilityHref({ path, hash, query }))
    },
  }
  const notice = ref<WikiCatalogSnapshot['notice']>(undefined)
  let noticeTimer: number | undefined
  function notify(kind: NonNullable<WikiCatalogSnapshot['notice']>['kind'], message: string) {
    if (props.signal.aborted) return
    window.clearTimeout(noticeTimer)
    notice.value = { kind, message }
    noticeTimer = window.setTimeout(() => { notice.value = undefined }, 3000)
  }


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
  const GONGFA_QUALITY_GRADE_ORDER = ['上品', '珍品', '绝品', '仙品', '神品', '圣品']
  const AUDIO_KIND_FILTER_OPTIONS = [
    { value: '', label: '全部' },
    { value: 'bgm', label: 'BGM' },
    { value: 'ambient', label: 'AMB' },
    { value: 'ui', label: 'UI' },
    { value: 'audio', label: '音效' },
  ] as const
  const CURRENT_ACTIVITY_SERVER_SCOPE = 'current'
  const ACTIVITY_SERVER_SCOPE_OPTIONS = [
    { value: '', label: '全部区服' },
    { value: CURRENT_ACTIVITY_SERVER_SCOPE, label: '当前服：岁序更替' },
  ] as const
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
  const noteRepository = createNoteRepository({
    onError: message => { notify('error', message) },
  })
  props.signal.addEventListener('abort', noteRepository.dispose, { once: true })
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
  const activityStats = ref<FanxiuActivityStats>({})
  const catalogPath = ref('')
  const gongfaQualityGradeOptions = ref<FanxiuGongfaQualityPartOption[]>([])
  const gongfaQualityFamilyOptions = ref<FanxiuGongfaQualityPartOption[]>([])
  const gongfaSkillTypeOptions = ref<FanxiuGongfaSkillTypeOption[]>([])
  const activityKindOptions = ref<FanxiuActivityOption[]>([])
  const activityTimeOptions = ref<FanxiuActivityOption[]>([])
  const activityTypeOptions = ref<FanxiuActivityOption[]>([])
  const gongfaFacetIndex = ref<FanxiuFacetIndex | null>(null)
  const activityFacetIndex = ref<FanxiuFacetIndex | null>(null)
  const gongfaItems = ref<FanxiuGongfaSearchItem[]>([])
  const activityItems = ref<FanxiuActivitySearchItem[]>([])
  const selectedId = ref('')
  const selectedCard = ref<FanxiuGongfaCard | null>(null)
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
    const routeMatches = queryValue(props.route.query.tab) === activeTab.value
      && queryValue(props.route.query.id) === selectedId.value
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

  const gongfaFacetFilters = computed<FacetFilterMap>(() => ({
    quality_grade_name: gongfaQualityGradeFilter.value,
    quality_family_name: gongfaQualityFamilyFilter.value,
    skill_type_name: gongfaSkillTypeFilter.value,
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

  const shouldLoadActivityFacetIndex = computed(() => Boolean(
    normalizeSearchQuery(query.value)
    || activityKindFilter.value
    || activityTimeFilter.value
    || activityTypeFilter.value
    || activityServerScope.value,
  ))

  const selectedListItem = computed(() => {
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

  function getWorldlineActivityDisplayName(row: FanxiuWorldlineActivityItem, fallbackName?: string | number) {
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
    if (props.signal.aborted) return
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

  function buildActivityPeriodSegments(entry: ActivityScheduleEntry, blockStartMs: number, blockEndMs: number): ActivityPeriodSegment[] {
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
    ].filter(range => range !== null)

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
      .filter(segment => segment !== null)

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

  const selectedTerms = computed(() => {
    if (activeTab.value === 'activity') {
      return selectedActivity.value?.terms?.slice(0, 12) ?? selectedListItem.value?.terms?.slice(0, 8) ?? []
    }
    return selectedCard.value?.terms?.slice(0, 12) ?? selectedListItem.value?.terms?.slice(0, 8) ?? []
  })

  const searchPlaceholder = computed(() => {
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
    if (activeTab.value === 'player_profile') return '面板'
    if (activeTab.value === 'audio') return '音乐'
    if (activeTab.value === 'activity') return '活动'
    return '功法'
  })

  const selectedProgressionSource = computed(() => {
    if (
      activeTab.value === 'player_profile'
    ) return {}
    return selectedCard.value?.progression ?? {}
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


    FanxiuActivitySearchItem |
    FanxiuActivityCard

  function getObjectIconText(item: WikiObjectItem | null) {
    const name = String(item?.name || '').replace(/[【】\s]/g, '')
    return Array.from(name || '凡')[0] ?? '凡'
  }

  function getObjectIconUrl(item: WikiObjectItem | null) {
    return getFanxiuResourceIconUrl(item?.icon || (item && 'small_icon' in item ? String(item.small_icon || '') : ''))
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

  function getQualityLabel(item: WikiObjectItem | null | undefined) {
    const qualityItem = item as Partial<FanxiuGongfaCard> | null | undefined
    const richName = String(qualityItem?.quality_rich_name || '').trim()
    if (richName) return richName
    const name = String((item as { quality_name?: unknown } | null | undefined)?.quality_name || '').trim()
    if (name) return name
    const value = item && 'quality' in item ? item.quality : undefined
    if (value === null || value === undefined || value === '') return '品质未知'
    return `品质 ${value}`
  }

  function getQualityTitle(item: WikiObjectItem | null | undefined) {
    const qualityItem = item as Partial<FanxiuGongfaCard & { quality_tab?: string }> | null | undefined
    const quality = item && 'quality' in item ? item.quality : undefined
    const values = [
      quality ? `品质ID ${quality}` : '',
      qualityItem?.quality_rank ? `阶级 ${qualityItem.quality_rank}` : '',
      qualityItem?.quality_type_name ? `类型 ${qualityItem.quality_type_name}` : '',
      qualityItem?.quality_tab ? `品质 ${qualityItem.quality_tab}` : '',
    ]
    return values.filter(Boolean).join(' / ')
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
      version: 1,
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
    noteRepository.ensureVirtualTab({
      id: ACTIVITY_NOTE_QUERY_TAB_ID,
      label: '凡修活动文档',
      type: 'list',
      closable: false,
    })
  }

  function ensureActivityNoteIndexQueryTab() {
    noteRepository.ensureVirtualTab({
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
      const result = await noteRepository.queryNotesForTab(ACTIVITY_NOTE_INDEX_QUERY_TAB_ID, {
        scope: { mode: 'all' },
        rules: [
          { field: `custom_fields.${ACTIVITY_NOTE_FIELD_SOURCE}`, op: 'eq', value: 'fanxiu_activity' },
        ],
        order_by: 'updated_at',
        order_desc: true,
        limit: 5000,
        include_edges: false,
      })
      if (props.signal.aborted || requestSeq !== activityDocumentRequestSeq) return
      activityDocumentNotes.value = indexActivityDocumentNotes(result ? noteRepository.getTabNotes(ACTIVITY_NOTE_INDEX_QUERY_TAB_ID) : [])
    } catch (error: any) {
      if (requestSeq === activityDocumentRequestSeq) {
        console.warn('Failed to load Fanxiu activity document index:', error)
        notify('error', error?.response?.data?.detail || error?.message || '读取活动文档索引失败')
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
      const result = await noteRepository.queryNotesForTab(ACTIVITY_NOTE_QUERY_TAB_ID, {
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
      if (props.signal.aborted || requestSeq !== activityNoteRequestSeq) return
      const summary = result ? noteRepository.getTabNotes(ACTIVITY_NOTE_QUERY_TAB_ID)[0] : undefined
      if (!summary) {
        activityNoteCache.set(activityId, null)
        selectedActivityNote.value = buildVirtualActivityNote(activity)
        return
      }
      const detail = await noteRepository.fetchNoteDetail(summary.id)
      if (props.signal.aborted || requestSeq !== activityNoteRequestSeq) return
      const note = detail ?? summary
      activityNoteCache.set(activityId, note)
      activityDocumentNotes.value = { ...activityDocumentNotes.value, [activityId]: note }
      selectedActivityNote.value = { ...note }
    } catch (error: any) {
      if (requestSeq === activityNoteRequestSeq) {
        console.warn('Failed to load Fanxiu activity note:', error)
        notify('error', error?.response?.data?.detail || error?.message || '读取活动笔记失败')
      }
    } finally {
      if (requestSeq === activityNoteRequestSeq) {
        loadingActivityNote.value = false
      }
    }
  }

  async function saveActivityNote(activity: FanxiuActivityCard, note: NoteNode, patch: EditableNotePatch = {}) {
    const activityId = getActivityNoteCacheKey(activity)
    if (!activityId || props.signal.aborted) throw new Error('活动笔记已关闭')
    const payload = {
      ...(Object.keys(patch).length ? patch : note),
      title: String(activity.name || note.title || `活动 ${activity.id}`),
      custom_fields: buildActivityNoteCustomFields(activity, (Object.keys(patch).length ? patch.custom_fields : note.custom_fields) ?? note.custom_fields),
    }

    if (isVirtualActivityNote(note)) {
      if (!shouldCreateActivityNote(note, payload)) {
        return { ...note, ...payload }
      }
      const created = await noteRepository.createNote(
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
      if (getActivityNoteCacheKey(selectedActivity.value) === activityId) selectedActivityNote.value = { ...created }
      return created
    }

    const updated = await noteRepository.updateNote(noteKey(note.id), payload)
    if (!updated) throw new Error('保存活动笔记失败')
    activityNoteCache.set(activityId, updated)
    activityDocumentNotes.value = { ...activityDocumentNotes.value, [activityId]: updated }
    if (getActivityNoteCacheKey(selectedActivity.value) === activityId) selectedActivityNote.value = { ...updated }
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

  function renderInheritedBadgeContent(badge: ProgressionInheritedBadge) {
    return badge.html || renderFanxiuText(badge.title)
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

  function renderFacetOptionLabel(option: FacetOption) {
    return renderFanxiuText(getFacetOptionLabel(option), { mapColors: false })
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
      activityItems.value = []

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
        clearHomeMakeStaticDetail()
      }
    } catch (error: any) {
      if (requestSeq === listRequestSeq) {
        notify('error', error?.response?.data?.detail || error?.message || '读取功法图鉴失败')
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

      selectedCard.value = null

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
        notify('error', error?.response?.data?.detail || error?.message || '读取活动表失败')
      }
    } finally {
      if (requestSeq === listRequestSeq) {
        loadingList.value = false
      }
    }
  }

  let detailObserver: MutationObserver | undefined
  let detailFrame = 0
  function scheduleVisibleWikiLinks() {
    if (detailFrame || props.signal.aborted) return
    detailFrame = window.requestAnimationFrame(() => {
      detailFrame = 0
      void refreshVisibleWikiLinkTargets()
    })
  }
  function setDetailElement(element: HTMLElement | null) {
    detailObserver?.disconnect()
    if (detailFrame) window.cancelAnimationFrame(detailFrame)
    detailFrame = 0
    objectDetailRef.value = element
    if (!element) return
    detailObserver = new MutationObserver(scheduleVisibleWikiLinks)
    detailObserver.observe(element, { childList: true, subtree: true, characterData: true })
    scheduleVisibleWikiLinks()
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
    if (loadingDetail.value || props.signal.aborted) return
    if (!texts.length) {
      if (resolvedWikiLinkTargetSignature) ++wikiLinkTargetRequestSeq
      resolvedWikiLinkTargetSignature = ''
      if (wikiLinkIndexItems.value.length) wikiLinkIndexItems.value = []
      return
    }

    const signature = `${activeTab.value}|${selectedId.value}|${texts.join('\n')}`
    if (signature === resolvedWikiLinkTargetSignature) return

    const requestSeq = ++wikiLinkTargetRequestSeq
    resolvedWikiLinkTargetSignature = signature
    try {
      const response = await getFanxiuWikiLinkTargets({ texts, limit: 400 })
      if (requestSeq !== wikiLinkTargetRequestSeq) return
      resolvedWikiLinkTargetSignature = signature
      wikiLinkIndexItems.value = response.items ?? []
    } catch (error) {
      if (requestSeq === wikiLinkTargetRequestSeq) {
        resolvedWikiLinkTargetSignature = ''
        console.warn('Failed to load visible Fanxiu wiki link targets:', error)
      }
    }
  }

  function loadCurrentCards(options: { keepSelection?: boolean } = {}) {
    if (props.signal.aborted) return Promise.resolve()
    if (activeTab.value === 'lingquan_quiz' || activeTab.value === 'xianyuan' || activeTab.value === 'guide_video') {
      return Promise.resolve()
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
        notify('error', error?.response?.data?.detail || error?.message || '读取功法详情失败')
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

      clearHomeMakeStaticDetail()
    } catch (error: any) {
      if (requestSeq === detailRequestSeq) {
        notify('error', error?.response?.data?.detail || error?.message || '读取活动详情失败')
      }
    } finally {
      if (requestSeq === detailRequestSeq) {
        loadingDetail.value = false
      }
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
    activityDetailCache.clear()
    activityNoteCache.clear()
    activityDocumentNotes.value = {}

  }

  function clearSelectedDetailsForReload() {
    selectedCard.value = null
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
    [activeTab, activityViewMode, () => activityPeriodDays.value.map(day => day.key).join(','),
      () => activityVisibleScheduledEntries.value.length],
    () => {
      scheduleActivityPeriodInitialScroll(true)
    },
    { phase: 'afterRender' },
  )
  watch(
    () => selectedActivity.value,
    activity => {
      void loadActivityNote(activity)
    },
  )
  watch([activeTab, selectedId, loadingDetail], () => {
    ++wikiLinkTargetRequestSeq
    resolvedWikiLinkTargetSignature = ''
    wikiLinkIndexItems.value = []
  })
  watch(
    [() => props.route.query.tab, () => props.route.query.id, () => props.route.query.q],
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

  function getFacetRow(
    key: string, label: string, value: string, options: FacetOption[], choose: (value: string) => void, rich = false,
  ): WikiCatalogFacetRow {
    return {
      kind: 'options', key, label, value, choose,
      options: getVisibleFacetOptions(key, options, value).map(option => ({
        value: option.value,
        label: option.label || option.value,
        count: option.count,
        ...(rich ? { html: renderFacetOptionLabel(option), color: normalizeCssColor(option.color || option.quality_color) } : {}),
      })),
      more: shouldShowFacetToggle(key, options, value)
        ? { label: getFacetToggleLabel(key, options, value), toggle: () => toggleFacetRow(key) }
        : undefined,
    }
  }

  const catalogFacetRows = computed<WikiCatalogFacetRow[]>(() => {
    const mode = activityViewMode.value
    if (activeTab.value === 'gongfa') {
      const rows = [
        getFacetRow('gongfa:quality-family', '体系', gongfaQualityFamilyFilter.value, gongfaQualityFamilyFacetOptions.value, applyGongfaQualityFamilyFilter, true),
        getFacetRow('gongfa:skill-type', '技能类型', gongfaSkillTypeFilter.value, gongfaSkillTypeFacetOptions.value, applyGongfaSkillTypeFilter, true),
      ]
      if (mode === 'period') rows.unshift(
        getFacetRow('gongfa:quality-grade', '品阶', gongfaQualityGradeFilter.value, gongfaQualityGradeFacetOptions.value, applyGongfaQualityGradeFilter, true),
      )
      return rows
    }
    if (activeTab.value !== 'activity') return []
    const rows: WikiCatalogFacetRow[] = [
      { kind: 'server', value: activityServerScope.value, options: ACTIVITY_SERVER_SCOPE_OPTIONS, choose: applyActivityServerScope },
      { kind: 'view', value: mode, options: ACTIVITY_VIEW_MODE_OPTIONS.map(option => ({
        ...option, choose: () => applyActivityViewMode(option.value),
      })) },
    ]
    if (mode === 'list') rows.push(
      getFacetRow('activity:kind', '形态', activityKindFilter.value, activityKindFacetOptions.value, applyActivityKindFilter),
      getFacetRow('activity:time', '时间', activityTimeFilter.value, activityTimeFacetOptions.value, applyActivityTimeFilter),
      getFacetRow('activity:type', '玩法', activityTypeFilter.value, activityTypeFacetOptions.value, applyActivityTypeFilter),
    )
    else rows.push({
      kind: 'range',
      scheduleCount: mode === 'period' ? (activityWorldlineSchedule.value?.available ? activityWorldlineSchedule.value.count : 0) : undefined,
      hideOlder: activityHideOver30Days.value,
      visibleCount: activityVisibleScheduledEntries.value.length,
      toggleOlder: toggleActivityHideOver30Days,
    })
    return rows
  })

  function catalogRow(item: WikiObjectItem): Omit<WikiCatalogRow, 'meta' | 'preview'> {
    return { id: String(item.id), name: item.name, iconText: getObjectIconText(item), iconUrl: getObjectIconUrl(item) }
  }

  const catalogSidebarContent = computed<WikiCatalogSidebarSnapshot['content']>(() => {
    if (activeTab.value === 'gongfa') return { kind: 'gongfa', rows: gongfaItems.value.map(item => {
      const tail = [getGongfaMetaTail(item), getFirstTimelineShortLabel(item)].filter(Boolean).join(' · ')
      return { ...catalogRow(item), quality: { title: getQualityTitle(item), html: renderFanxiuText(getQualityLabel(item)) },
        meta: tail ? ` · ${tail}` : '', preview: compactText(item.effect_preview || item.description_preview, 96) }
    }) }
    if (activityViewMode.value === 'period') return {
      kind: 'period',
      period: activityVisibleScheduledEntries.value.length ? {
        title: activityPeriodTitle.value,
        days: activityPeriodDays.value,
        gridStyle: activityPeriodGridStyle.value,
        rows: activityPeriodRows.value.map(row => ({
          key: row.entry.id, id: String(row.entry.selectId), name: row.entry.item.name, rangeLabel: row.rangeLabel,
          left: row.left, width: row.width, top: row.lane * ACTIVITY_PERIOD_LANE_HEIGHT + 7,
          labelLeft: row.labelLeft, labelTop: row.labelTop, labelWidth: row.labelWidth, segments: row.segments,
        })),
        setScrollElement: setActivityPeriodScrollRef,
      } : null,
    }
    const document = activityViewMode.value === 'document'
    const items = document ? activityDocumentItems.value : activityDisplayItems.value
    return { kind: document ? 'document' : 'activity', rows: items.map(item => {
      const note = document ? getActivityDocumentNote(item.id) : undefined
      const timeline = getFirstTimelineShortLabel(item)
      const activity = getActivityMeta(item)
      const meta = document ? [`文档 ${noteKey(note?.id)}`, timeline, activity].filter(Boolean).join(' · ')
        : activity + (timeline ? ` · ${timeline}` : '') + (item.is_stale ? ' · 旧版保留' : '')
      return { ...catalogRow(item), stale: item.is_stale, meta, documentHref: document ? getActivityNoteDocHref(note) : undefined,
        preview: compactText(item.reward_preview || item.description_preview, 96) }
    }) }
  })

  function activityChallengeView(section: FanxiuActivityChallengeSection): WikiActivityDetailView['challenges'][number] {
    const rarityMode = isActivityChallengeRarityMode(section)
    return {
      key: section.key, title: section.title, count: getActivityChallengeCountText(section),
      summary: getActivityChallengeThresholdSummary(section), stage: getActivityChallengeStageText(section),
      rarity: rarityMode ? getActivityChallengeRarityCards(section).map(item => ({
        key: String(item.item_id), icon: getActivityChallengeRarityIconUrl(item), name: getActivityChallengeRarityItemName(item),
        title: getActivityChallengeRarityCardTitle(item), count: getActivityChallengeRarityCountText(item),
        meta: getActivityChallengeRarityCardMeta(item), href: getActivityChallengeRarityItemHref(item),
        selected: isActivityChallengeRarityCardActive(section, item),
        select: () => setActivityChallengeSelectedRank(section, item.rarity_rank),
      })) : [],
      levels: getActivityChallengeDisplayLevels(section).map((level, index) => ({
        key: getActivityChallengeLevelKey(section.key, level, index),
        title: getActivityChallengeLevelTitle(level), meta: getActivityChallengeLevelMeta(level),
        clear: (rarityMode ? getActivityChallengeVisibleRewardText(level, section, 'clear') : getActivityChallengeRewardText(level, 'clear')) || '-',
        find: (rarityMode ? getActivityChallengeVisibleRewardText(level, section, 'find') : getActivityChallengeRewardText(level, 'find')) || '-',
      })),
    }
  }

  function activityRewardView(section: FanxiuActivityRewardSection): WikiActivityDetailView['rewards'][number] {
    return {
      key: section.key, title: section.title, count: section.count, gifts: getActivityGiftValueRows(section),
      content: isActivityRankRewardSection(section) ? {
        kind: 'rank', captured: getActivityRankGatekeeperCount(section),
        self: getActivityRankSelfText(section), gatekeeper: getActivityRankSelfGatekeeperText(section),
        rows: getActivityRankRewardRows(section).map((row, index) => ({
          key: getActivityRewardRowKey(section, row, index), title: getActivityRewardRowTitle(row, index),
          capture: getActivityRankRewardCaptureText(row), missing: !getActivityRankRewardRowMeta(row),
          progress: getActivityRankRewardCaptureProgress(row),
          items: getActivityRankRewardDeltaItemsForSection(section, index),
        })),
      } : {
        kind: 'ordinary',
        rows: section.rows.map((row, index) => ({
          key: getActivityRewardRowKey(section, row, index), title: getActivityRewardRowTitle(row, index),
          meta: getActivityRewardRowMeta(row), costs: row.costs ?? [], items: row.reward_items ?? [],
          raw: getActivityRawRewardText(row),
        })),
      },
    }
  }

  const activityDetailView = computed<WikiActivityDetailView | undefined>(() => {
    const activity = selectedActivity.value
    if (!activity) return
    const id = getActivityNoteCacheKey(activity)
    const note = selectedActivityNote.value
    return {
      id: String(activity.id), name: activity.name, iconText: getObjectIconText(activity), iconUrl: getObjectIconUrl(activity),
      stale: Boolean(activity.is_stale),
      metadata: [
        { key: 'kind', label: getActivityMeta(activity) },
        { key: 'time-kind', label: activity.time_kind_name || '' },
        { key: 'timeline', label: getFirstTimelineLabel(activity) },
      ].filter(item => item.label),
      terms: selectedTerms.value,
      strips: [
        { label: '服务端日程', hints: getActivityWorldlineRows(activity).map(row => ({
          key: String(row.key), text: formatWorldlineActivityRange(row), title: getWorldlineActivityMeta(row),
        })) },
        { label: '时间线索', hints: getTimelineValueHints(activity).map(hint => ({
          key: `${hint.date}-${hint.time}-${hint.time_code}-${hint.source}-${hint.activity_id}-${hint.relation}`,
          text: getTimelineHintLabel(hint), title: getTimelineHintTitle(hint),
        })) },
        { label: '当前服轮换', hints: getActivityLoopRows(activity).map(row => ({
          key: row.key, text: `${row.label} · ${row.value}`,
        })) },
      ],
      note: {
        note, loading: loadingActivityNote.value, draftKey: getActivityNoteDraftStorageKey(activity),
        documentHref: getActivityNoteDocHref(note), pending: isVirtualActivityNote(note),
        save: (value, patch) => saveActivityNote(activity, value, patch),
        notice: ({ kind, message }) => { if (!props.signal.aborted) notify(kind, message) },
        onChange: value => { if (getActivityNoteCacheKey(selectedActivity.value) === id) onActivityNoteChange(value) },
      },
      introduction: getActivityDescriptionRows(activity).map(row => ({
        label: row.label, html: renderFanxiuText(row.value, { tone: 'light' }),
      })),
      timings: [
        ...getActivityTimeRows(activity).map(row => ({ ...row, key: `time-${row.label}` })),
        ...getActivityConditionRows(activity).map(row => ({ ...row, key: `condition-${row.label}` })),
      ],
      entrance: getActivityJumpTargetRows(activity),
      challenges: (activity.challenge_sections ?? []).map(activityChallengeView),
      rewards: (activity.reward_sections ?? []).map(activityRewardView),
      fields: getActivityFieldRows(activity),
      source: String(activity.source_row_key || '-'),
      catalog: catalogPath.value,
    }
  })

  function gongfaMechanismView(group: FanxiuGongfaHomeMakeBuffParameterGroup, limit: number) {
    return {
      key: group.group_key, name: group.buff_name, meta: group.side_jie_names || '',
      html: renderFanxiuText(group.buff_desc),
      tags: getHomeMakeBuffTags(group),
      links: group.links.slice(0, limit).map(link => ({
        key: `${link.field}-${link.target_table}-${link.target_id}`,
        label: getHomeMakeBuffLinkLabel(link), meta: getHomeMakeBuffLinkMeta(link),
        title: getHomeMakeBuffLinkTitle(link), disabled: !canNavigateHomeMakeBuffLink(link),
        open: () => { void navigateHomeMakeBuffLink(link) },
      })),
      extra: group.link_count - limit,
    }
  }

  const gongfaOverviewView = computed<WikiGongfaOverviewView>(() => ({
    loading: loadingHomeMakeBuffOverview.value, count: homeMakeBuffOverviewCountText.value,
    filter: { value: homeMakeBuffOverviewQuery.value, change: value => { homeMakeBuffOverviewQuery.value = value } },
    groups: homeMakeBuffOverviewGroups.value.map(group => ({
      ...gongfaMechanismView(group, 4), tags: [...(group.gongfa_names ? [group.gongfa_names] : []), ...getHomeMakeBuffTags(group)],
    })),
  }))

  function gongfaRichSections(sections: FanxiuGongfaProgressionSection[]) {
    return sections.map(section => ({
      title: renderFanxiuText(getProgressionSectionTitle(section)),
      lines: getProgressionSectionLines(section).map(line => ({
        empty: isBlankProgressionLine(line), html: renderFanxiuText(line),
      })),
    }))
  }

  function gongfaSkillView(skill: FanxiuGongfaSkill, index: number) {
    const sections = gongfaRichSections(getSkillSections(skill))
    return { key: String(skill.row_key ?? skill.id ?? index), title: getSkillTitle(skill, index), meta: getSkillMeta(skill),
      sections, html: sections.length ? '' : renderFanxiuText(getSkillText(skill)) }
  }

  const gongfaDetailView = computed<WikiGongfaDetailView | undefined>(() => {
    const card = selectedCard.value
    if (!card) return
    const special = specialFazeGroup.value
    const staticDetail = selectedHomeMakeStaticDetail.value
    return {
      id: String(card.id), name: card.name, icon: getObjectIconUrl(card), iconText: getObjectIconText(card),
      quality: { title: getQualityTitle(card), html: renderFanxiuText(getQualityLabel(card)) },
      meta: getGongfaMetaTail(card), timeline: getFirstTimelineLabel(card),
      consume: getDisplayLinkedItems(card.consume_items), conditions: getDisplayLinkedItems(card.show_condition_items),
      terms: selectedTerms.value,
      hints: getTimelineValueHints(card).map(hint => ({
        key: `${hint.date}-${hint.time}-${hint.time_code}-${hint.source}-${hint.activity_id}-${hint.relation}-${hint.via_item_id}`,
        title: getTimelineHintTitle(hint), label: getTimelineHintLabel(hint),
      })),
      introduction: renderFanxiuText(getCardDescriptionText(card), { tone: 'light' }),
      special: (loadingSpecialFazeCatalog.value || special) ? {
        loading: loadingSpecialFazeCatalog.value, count: specialFazeCountText.value,
        summary: special ? [
          ...splitSpecialFazeTokens(special.effect_types).map(type => `Type ${type}`),
          ...splitSpecialFazeTokens(special.reason_codes).map(reason => `Reason ${reason}`),
          ...(special.consume_items ? [special.consume_items] : []),
        ] : undefined,
        effects: specialFazeEffectTypes.value.map(effect => ({
          key: effect.effect_type, title: `Type ${effect.effect_type}`, tags: getSpecialFazeEffectTags(effect),
          html: renderFanxiuText(effect.tip_texts, { tone: 'light' }),
        })),
        reasons: specialFazeReasons.value.map(reason => ({
          key: reason.reason, title: reason.reason, tags: getSpecialFazeReasonTags(reason),
          html: renderFanxiuText(reason.tip_texts, { tone: 'light' }),
        })),
        stages: specialFazeStages.value.map(stage => ({
          key: `${stage.source_id}-${stage.faze_id}`, title: stage.source_name || stage.stage || stage.source_id,
          tags: getSpecialFazeStageTags(stage), html: renderFanxiuText(stage.tip_texts, { tone: 'light' }),
        })),
      } : undefined,
      staticDetail: (loadingHomeMakeStaticDetail.value || homeMakeStaticRows.value.length || homeMakeStaticWarnings.value.length) ? {
        loading: loadingHomeMakeStaticDetail.value, count: staticDetail ? `${staticDetail.counts.rows} 条 · ${staticDetail.source}` : '',
        warnings: homeMakeStaticWarnings.value,
        rows: homeMakeStaticRows.value.map((row, index) => ({
          key: `${row.section}-${row.active_state}-${row.effect_id || index}`, state: row.active_state || 'unknown',
          title: getHomeMakeStaticSectionTitle(row), meta: getHomeMakeStaticRowMeta(row), html: renderFanxiuText(row.rich_text),
        })),
      } : undefined,
      formula: (loadingHomeMakeFormulaCatalog.value || homeMakeFormulaRawGroups.value.length) ? {
        loading: loadingHomeMakeFormulaCatalog.value, count: homeMakeFormulaCountText.value,
        empty: Boolean(homeMakeFormulaRawGroups.value.length && homeMakeFormulaQuery.value),
        filter: homeMakeFormulaRawGroups.value.length > 8
          ? { value: homeMakeFormulaQuery.value, change: value => { homeMakeFormulaQuery.value = value } } : undefined,
        groups: homeMakeFormulaGroups.value.map(group => ({
          key: String(group.feature_group), title: group.side_feature_names || `特性组 ${group.feature_group}`,
          meta: group.buff_names || '', html: renderFanxiuText(group.sample_rendered_plain), tags: getHomeMakeFormulaTags(group),
        })),
      } : undefined,
      mechanism: (loadingHomeMakeBuffParameterSemantics.value || homeMakeBuffParameterRawGroups.value.length) ? {
        loading: loadingHomeMakeBuffParameterSemantics.value, count: homeMakeBuffParameterCountText.value,
        empty: Boolean(homeMakeBuffParameterRawGroups.value.length && homeMakeBuffParameterQuery.value),
        filter: homeMakeBuffParameterRawGroups.value.length > 8
          ? { value: homeMakeBuffParameterQuery.value, change: value => { homeMakeBuffParameterQuery.value = value } } : undefined,
        groups: homeMakeBuffParameterGroups.value.map(group => gongfaMechanismView(group, 5)),
      } : undefined,
      primary: primarySkill.value ? gongfaSkillView(primarySkill.value, 0) : undefined,
      secondary: secondarySkills.value.map((skill, index) => gongfaSkillView(skill, index + 1)),
      progression: {
        choices: progressionTabs.value.map(tab => ({ key: tab.key, label: `${tab.label} ${tab.count}` })),
        value: selectedProgressionType.value,
        change: key => { selectedProgressionType.value = key },
        stages: progressionViewGroups.value.map(group => ({
          key: group.key, title: getProgressionDisplayTitle(group), hint: getProgressionTitleHint(group), merged: group.merged,
          badges: group.inheritedBadges.map(badge => ({ key: badge.key, label: badge.label, html: renderInheritedBadgeContent(badge) })),
          attributes: group.displayAttrEntries,
          items: shouldShowProgressionItems(group.first, group.startIndex) ? getProgressionDisplayItems(group.first) : [],
          sections: shouldRenderProgressionSections(group) ? gongfaRichSections(getProgressionSections(group.first)) : [],
          html: renderFanxiuText(getProgressionRenderedText(group)),
          feature: hasFeatureLink(group.first) ? {
            label: getFeatureLinkStatus(group.first), title: getFeatureLinkTitle(group.first),
            effects: getFeatureLinkEffects(group.first), html: renderFanxiuText(group.first.feature_link?.source_describe || ''),
          } : undefined,
          faze: group.displayFazeSummary,
        })),
      },
      source: String(card.source_row_key || '-'), catalog: catalogPath.value,
    }
  })

  const snapshot = computed<WikiCatalogSnapshot>(() => ({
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
    facets: catalogFacetRows.value,
    activityDetail: activityDetailView.value,
    gongfaDetail: gongfaDetailView.value,
    gongfaOverview: activeTab.value === 'gongfa' && (loadingHomeMakeBuffOverview.value || homeMakeBuffOverviewRawGroups.value.length)
      ? gongfaOverviewView.value : undefined,
    sidebar: {
      content: catalogSidebarContent.value,
      loading: loadingList.value,
      selectedId: selectedId.value,
      select: activeTab.value === 'activity' && activityViewMode.value === 'period' ? selectActivity : selectObject,
      showContextMenu: handleObjectContextMenu,
      pagination: total.value > 0 && (activeTab.value === 'gongfa' || activityViewMode.value === 'list') ? {
        page: page.value, pageSize: pageSize.value, pageCount: pageCount.value, total: total.value,
        pageSizeOptions: PAGE_SIZE_OPTIONS, onPageChange: handlePageChange, onPageSizeChange: handlePageSizeChange,
      } : undefined,
    },
    detailLoading: loadingDetail.value,
    objectLabel: activeObjectLabel.value,
    period: activeTab.value === 'activity' && activityViewMode.value === 'period'
      ? { height: activityPeriodPaneHeight.value, resizing: isActivityPeriodPaneResizing.value } : undefined,
    contextMenu: contextMenu.value.visible ? contextMenu.value : undefined,
    notice: notice.value,
  }))
  function start() {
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
  }

  function dispose() {
    props.signal.removeEventListener('abort', noteRepository.dispose)
    noteRepository.dispose()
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
    setDetailElement(null)
    window.clearTimeout(noticeTimer)
    workspace.dispose()
  }
  try {
    start()
    watch(snapshot, view => { if (!props.signal.aborted) props.publish(view, catalogActions) },
      { phase: 'afterRender', immediate: true })
  } catch (error) {
    dispose()
    throw error
  }
  return {
    dispose, setDetailElement, scheduleVisibleWikiLinks, closeContextMenu, openContextMenuTarget,
    startActivityPeriodPaneResizing,
    setWorkspaceElement(element: HTMLDivElement | null) { activityWorkspaceRef.value = element },
    setListElement(element: HTMLElement | null) { activityPeriodListRef.value = element },
    setLocation(next: ReactRouteServices['route']) { if (!props.signal.aborted) route.value = next },
  }
}
