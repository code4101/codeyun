import { computed, effect, setActiveSub, signal as cell } from 'alien-signals'
import type { CalendarControllerOptions } from './calendarControllerTypes'
import { getNoteTypePaletteState, subscribeNoteTypePalette } from '@/features/notes/noteTypePaletteState'
import { createNoteSelection } from './noteDetailsState';
import { createCalendarQueryController } from './calendarQueryController';
import {
  buildCalendarQueryPlan, isAllVisibleProgram, getEraSummaryBucketKey, getVolumeSummaryBucketKey, getYearSummaryBucketKey,
} from './calendarQueryPlan';
import { selectCalendarRepresentatives } from './selectCalendarRepresentatives';
import { compactCalendarDay, type CompactDayPlan, type CompactPlacement } from './compactCalendarLayout';
import { getCalendarWeightStyleLevel, getCalendarWeightVisual, normalizeCalendarWeightStyleStarts, type CalendarScale, type CalendarWeightStyleStarts } from './calendarWeightStyle';
import { getAnchorRgbFromCustomFields } from '@/features/color-tools/noteAnchorColor';
import { createCalendarDayComparator, defaultCalendarDaySort, type CalendarDaySortRule } from './calendarDaySort';
import {
  type NoteNode,
  type NoteProgramChannel,
  fetchNoteCalendarSummary,
  fetchLingnetWorkload,
  type CodexDiaryImportRunResponse as LingnetDiaryImportRunResponse,
  applyNoteProgramChannelLocally,
  cloneNoteProgramChannel,
  createIncludeAllProgram,
  normalizeNoteProgramRule,
  normalizeNoteProgramChannel,
  startCodexDiaryImportRun as startLingnetDiaryImportRun,
  fetchCodexDiaryImportRun as fetchLingnetDiaryImportRun,
  regenerateCalendarYearTitle,
  regenerateCalendarMonthTitle,
  fetchCalendarYearMonthMemos,
  noteKey,
  saveCalendarYearMonthMemos
} from '@/api/noteRepository';
import { noteWorkspaceOwner } from '@/features/notes/noteWorkspaceTabs';
import { Solar, HolidayUtil } from 'lunar-javascript';
import {
  derivePrimaryNodeType, ensureNoteTypePaletteLoaded, getNodeTheme, getNodeTypeConfig, getOrderedNodeTypes,
  getOrderedNoteForms, normalizeNoteTypeAssignments, NOTE_CATEGORY_UNCATEGORIZED, resolveNoteTypesColor,
} from '@/features/notes/nodeConfig';
import type { CalendarWorkspaceModel } from './calendarWorkspaceModel';
import { calendarEraStart, calendarEraEnd, calendarVolumeRanges, createCalendarViewState, dateFromTuple } from './calendarViewState';
import type { CalendarCardEntry } from './CalendarNoteCard';
import type { CalendarToolbarProps } from './CalendarToolbar';
import type { CalendarMonthGridProps } from './CalendarMonthGrid';
import type { CalendarSummaryGridProps } from './CalendarSummaryGrid';
import { formatNoteDateShort } from '@/utils/dateFormat';
import { parseNoteProgress, type NoteProgress } from '@/features/notes/noteProgress';
import { monitorPolledTask } from '@/utils/longTask';


/** Owns a single calendar session. React consumes immutable presentation snapshots. */
export function createCalendarController(options: CalendarControllerOptions) {
  const lifetime = new AbortController();
  const disposers: Array<() => void> = [];
  const collect = (cleanup: () => void) => { disposers.push(cleanup); };
  const dispose = () => {
    lifetime.abort();
    while (disposers.length) disposers.pop()?.();
  };
  try {
    const signal = AbortSignal.any([options.context.signal, lifetime.signal]);
    return { ...connectCalendar({ ...options, context: { ...options.context, signal } }, collect), dispose };
  } catch (error) {
    dispose();
    throw error;
  }
}

function connectCalendar({ context, source, initial, publish, prompt }: CalendarControllerOptions,
  collect: (cleanup: () => void) => void,
) {
  const { account, navigation, currentPath, repository, details, notice, signal: lifecycleSignal } = context;
  lifecycleSignal.throwIfAborted();
  const presentation = cell(initial);
  const openLogin = () => {
    if (!lifecycleSignal.aborted) navigation.push(`/login?${new URLSearchParams({ redirect: currentPath() })}`);
  };
  const notify = (kind: Parameters<typeof notice>[0]['kind'], message: string) => {
    if (!lifecycleSignal.aborted) notice({ kind, message });
  };
  const ask: typeof prompt = request => lifecycleSignal.aborted ? Promise.resolve(false) : prompt(request);
  function observe<T>(read: () => T, change: (value: T) => void) {
    let previous = read();
    collect(effect(() => {
      const next = read();
      if (Object.is(next, previous)) return;
      previous = next;
      const active = setActiveSub(undefined);
      try { change(next); } finally { setActiveSub(active); }
    }));
  }
  const allowCreate = computed(() => source.allowCreate !== false);
  const showLingnetWorkload = computed(() => source.showLingnetWorkload !== false);
  const isActive = computed(() => presentation().active !== false);

  const noteStore = repository;
  const identity = cell(account.getSnapshot());
  collect(account.subscribe(() => { identity(account.getSnapshot()); }));
  const isAuthenticated = computed(() => Boolean(identity().token));
  const cacheOwner = computed(() => noteWorkspaceOwner(identity().user?.id, identity().token));
  const tabDataRevision = cell(0);
  collect(noteStore.subscribeTabData(() => { tabDataRevision(tabDataRevision() + 1); }));
  const session = computed(() => {
    void tabDataRevision();
    return noteStore.getTabSession(source.tabId);
  });
  type YearMonthMemoMap = Record<string, string>;
  type YearTitleMap = Record<string, string>;
  type LingnetWorkloadDaySeconds = Record<string, number>;
  const YEAR_MONTH_SPARSE_TOTAL_LIMIT = 4;
  const NOTE_RENDER_META_CACHE_LIMIT = 40000;
  const CALENDAR_REFRESH_DEBOUNCE_MS = 120;
  const MONTH_WEEK_ROW_MIN_HEIGHT = 150; // 日期栏、内边距和五行普通日记卡片；所有周统一保底。
  const MONTH_WEEK_ROW_UNIT_HEIGHT = 16;
  const MONTH_WEEK_ROW_MAX_HEIGHT = 200;
  const LINGNET_WORKLOAD_AUTO_REFRESH_COOLDOWN_MS = 60_000;
  const LINGNET_WORKLOAD_HOUR_SECONDS = 3600;

  const calendarPerfEnabled = typeof window !== 'undefined' && new URLSearchParams(window.location.search).has('perf');
  const calendarPerfStart = calendarPerfEnabled ? performance.now() : 0;

  const recordCalendarPerf = (entry: Record<string, unknown>) => {
    ((window as any).__codeyunCalendarPerfEvents ||= []).push(entry);
    document.documentElement.setAttribute(
      'data-codeyun-calendar-perf',
      JSON.stringify((window as any).__codeyunCalendarPerfEvents),
    );
  };

  const logCalendarPerf = (label: string, startedAt: number) => {
    if (!calendarPerfEnabled) return;
    const duration = performance.now() - startedAt;
    recordCalendarPerf({ label, duration });
    console.info(`[CalendarNotes perf] ${label}: ${duration.toFixed(1)}ms`);
  };

  const logCalendarPerfSinceStart = (label: string) => {
    if (!calendarPerfEnabled) return;
    const duration = performance.now() - calendarPerfStart;
    recordCalendarPerf({ label, duration, sinceStart: true });
    console.info(`[CalendarNotes perf] ${label}: ${duration.toFixed(1)}ms since module setup`);
  };


  const formatVolumeLabelSegments = (label: string) => {
    const text = label.trim();
    const splitIndex = text.indexOf('~');
    if (splitIndex < 0) return [text];

    const prefix = text.slice(0, splitIndex).trim();
    const suffix = text.slice(splitIndex).trim();
    return [prefix, suffix].filter(Boolean);
  };

  const getVolumeTopicTitle = (volumeId: string) => {
    const volume = calendarVolumeRanges.find(item => item.id === volumeId);
    const label = volume?.label.trim() || '';
    return label
      .replace(/^卷[一二三四五六七八九十]+\s*/, '')
      .split('~')[0]
      .trim();
  };

  const normalizeYearMonthMemos = (value: unknown): YearMonthMemoMap => {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .filter((entry): entry is [string, string] => /^\d{4}-\d{2}$/.test(entry[0]) && typeof entry[1] === 'string')
        .map(([key, text]) => [key, text.trim()])
        .filter(([, text]) => text)
    );
  };
  const normalizeYearTitles = (value: unknown): YearTitleMap => {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .filter((entry): entry is [string, string] => /^\d{4}$/.test(entry[0]) && typeof entry[1] === 'string')
        .map(([key, text]) => [key, text.trim()])
        .filter(([, text]) => text)
    );
  };

  const calendarView = createCalendarViewState({
    owner: cacheOwner(),
    saved: session()?.viewState ?? {},
    persistTab: patch => noteStore.updateTabViewState(source.tabId, patch),
    onNavigate: () => scheduleCalendarRefresh(),
  });
  const calendarViewSnapshot = cell(calendarView.getSnapshot());
  collect(calendarView.subscribe(() => calendarViewSnapshot(calendarView.getSnapshot())));
  const calendarScale = computed(() => calendarViewSnapshot().scale);
  const monthLabelWidth = computed(() => calendarViewSnapshot().width);
  const monthAnchor = computed(() => calendarViewSnapshot().month);
  const calendarLayout = computed(() => calendarViewSnapshot().layout);
  const compactEntries = computed(() => calendarViewSnapshot().compact);
  const yearMonthVisibleLimit = computed(() => calendarViewSnapshot().yearMonthVisibleLimit);
  const volumeMonthVisibleLimit = computed(() => calendarViewSnapshot().volumeMonthVisibleLimit);
  const eraYearVisibleLimit = computed(() => calendarViewSnapshot().eraYearVisibleLimit);
  const defaultWeightStyleStarts = normalizeCalendarWeightStyleStarts();
  const weightStyleStart = computed(() => presentation().settings?.weightStyleStarts?.[calendarScale()] ?? defaultWeightStyleStarts[calendarScale()]);
  const viewProgram = cell(normalizeNoteProgramChannel(
    session()?.viewState.viewProgram ?? createIncludeAllProgram()
  ));
  const appliedDataProgram = cell(normalizeNoteProgramChannel(
    session()?.viewState.dataProgram ?? createIncludeAllProgram()
  ));
  const dataProgramDraft = cell(cloneNoteProgramChannel(appliedDataProgram()));
  const yearMonthMemos = cell<YearMonthMemoMap>(normalizeYearMonthMemos(session()?.viewState.yearMonthMemos));
  const yearTitles = cell<YearTitleMap>(normalizeYearTitles(session()?.viewState.yearTitles));
  const yearMonthMemosLoaded = cell(false);
  const weekDays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
  const selection = createNoteSelection();
  const lingnetDiaryImporting = cell(false);
  const lingnetHistoricalSecondsByDay = cell<LingnetWorkloadDaySeconds>({});
  const lingnetWorkloadError = cell('');
  const LINGNET_DIARY_IMPORT_POLL_INTERVAL_MS = 1500;
  const LINGNET_DIARY_IMPORT_WAIT_TIMEOUT_MS = 16 * 60 * 1000;
  let latestLingnetWorkloadRequestId = 0;
  let scheduledLingnetWorkloadRefreshTimer: ReturnType<typeof setTimeout> | null = null;
  const compactDayWidth = cell(180);
  const compactWeekHeights = cell<number[]>([]);
  function setCompactDaySize(width: number, weekHeights: number[]) {
    if (width > 0 && Math.abs(width - compactDayWidth()) > .5) compactDayWidth(width);
    const current = compactWeekHeights();
    if (weekHeights.length !== current.length || weekHeights.some((height, index) => Math.abs(height - current[index]!) > .5)) {
      compactWeekHeights([...weekHeights]);
    }
  }
  const formatDateShort = formatNoteDateShort;
  const formatDateFull = (value: number) => new Date(value).toLocaleDateString('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit'
  });

  const pad2 = (n: number) => String(n).padStart(2, '0');

  const toDateStr = (d: Date) => {
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
  };

  const palette = cell(getNoteTypePaletteState());
  collect(subscribeNoteTypePalette(() => palette(getNoteTypePaletteState())));
  const notePaletteRenderSignature = computed(() => JSON.stringify(
    Object.values(palette().items)
      .map((item: any) => [
        String(item?.key || ''),
        String(item?.color || ''),
        String(item?.label || ''),
        Number(item?.order ?? 0),
      ])
      .sort((left, right) => String(left[0]).localeCompare(String(right[0]), 'zh-Hans-CN'))
  ));

  const currentYear = computed(() => monthAnchor().getFullYear());
  const currentYearTitleKey = computed(() => String(currentYear()));
  const currentVolume = computed(() => calendarView.volumeForMonth(monthAnchor()));
  const calendarVolumeOptions = computed(() => calendarView.volumeOptions(monthAnchor()));
  const volumeStartTs = computed(() => currentVolume().startTs);
  const volumeEndTs = computed(() => currentVolume().endTs);
  const yearStartTs = computed(() => new Date(currentYear(), 0, 1).getTime());
  const yearEndTs = computed(() => new Date(currentYear() + 1, 0, 1).getTime());
  const monthStartTs = computed(() => monthAnchor().getTime());
  const monthEndTs = computed(() => new Date(monthAnchor().getFullYear(), monthAnchor().getMonth() + 1, 1).getTime());
  const activeMonthVisibleLimit = computed(() => {
    if (calendarScale() === 'era') return eraYearVisibleLimit();
    return calendarScale() === 'volume' ? volumeMonthVisibleLimit() : yearMonthVisibleLimit();
  });
  const activeVisibleLimitLabel = computed(() => (calendarScale() === 'era' ? '每年' : '每月'));
  const prevPeriodTitle = computed(() => {
    if (calendarScale() === 'year') return '上一年';
    if (calendarScale() === 'volume') return '上一卷';
    return '上个月';
  });
  const nextPeriodTitle = computed(() => {
    if (calendarScale() === 'year') return '下一年';
    if (calendarScale() === 'volume') return '下一卷';
    return '下个月';
  });
  const monthVisibleLimitTitle = computed(() => {
    if (calendarScale() === 'era') return '控制纪视图每年最多直接显示的代表性文档节点数';
    return calendarScale() === 'volume'
      ? '控制卷视图每个月最多直接显示的节点数'
      : '控制年度视图每个月最多直接显示的节点数';
  });
  const backendFilterHelp = computed(() => {
    if (calendarScale() === 'era') return '纪视图按全部分卷时间范围从后端加载节点；按卷和年份展示代表性文档节点。';
    if (calendarScale() === 'volume') return '卷视图按当前卷的时间范围从后端加载节点；每月按配置数量展示高价值节点。';
    if (calendarScale() === 'year') return '年视图仅统计权重≥1的节点；每月按配置数量展示，其余可原位加载更多。';
    return '日历按当前月视图可见日期范围从后端加载节点；切换月份会立即重载并保存。';
  });
  const frontFilterHelp = computed(() => {
    if (calendarScale() === 'era') return '基于当前纪视图已加载的节点实时筛选并渲染代表性文档节点，修改后立即生效并保存。';
    if (calendarScale() === 'volume') return '基于当前卷已加载的节点实时筛选并渲染月度节点，修改后立即生效并保存。';
    if (calendarScale() === 'year') return '基于当前年份已加载的节点实时筛选并渲染年度摘要，修改后立即生效并保存。';
    return '基于当前月份已加载的节点实时筛选并渲染日历，修改后立即生效并保存。';
  });

  const requireLoginForLingnetDiary = () => {
    if (!isAuthenticated()) {
      void ask({ title: '提示', message: '该功能需要登录账号后才可用。是否前往登录？', confirmText: '前往登录', cancelText: '取消' })
        .then(confirmed => { if (confirmed) openLogin(); });
      return false;
    }
    return true;
  };

  const createNoteForDay = async (date: Date, format: 'html' | 'plate' = 'html') => {
    const now = new Date();
    const isTargetToday = isToday(date);
    
    const yy = String(date.getFullYear()).slice(-2);
    const mm = pad2(date.getMonth() + 1);
    const dd = pad2(date.getDate());
    
    let hh = '00';
    let min = '00';
    let startAt: number;

    if (isTargetToday) {
      hh = pad2(now.getHours());
      min = pad2(now.getMinutes());
      // 如果是今天，保留当前时分秒
      startAt = new Date(date.getFullYear(), date.getMonth(), date.getDate(), now.getHours(), now.getMinutes(), now.getSeconds()).getTime();
    } else {
      // 非今天，时分秒归零
      startAt = new Date(date.getFullYear(), date.getMonth(), date.getDate(), 0, 0, 0, 0).getTime();
    }
    
    const defaultTitle = `${yy}${mm}${dd}_${hh}${min}`;

    const newNote = await noteStore.createDocument({ title: defaultTitle, format, startAt });
    if (newNote && !lifecycleSignal.aborted) {
      noteStore.addNoteToTab(source.tabId, newNote.id);
      selection.setNoteId(noteKey(newNote.id));
      notify('success', '已创建节点');
    }
  };

  const isLingnetDiaryImportActive = (status: string | undefined | null) => status === 'pending' || status === 'running';
  const showLingnetDiaryImportError = async (message?: string | null) => {
    await ask({ title: '灵网日记导入失败', message: message || '灵网日记导入失败', confirmText: '知道了' });
  };

  const waitForLingnetDiaryImportRun = async (runId: string): Promise<LingnetDiaryImportRunResponse> => {
    const initial = await fetchLingnetDiaryImportRun(runId);
    lifecycleSignal.throwIfAborted();
    return monitorPolledTask<LingnetDiaryImportRunResponse>({
      initial,
      poll: () => {
        lifecycleSignal.throwIfAborted();
        return fetchLingnetDiaryImportRun(runId);
      },
      isRunning: (run) => isLingnetDiaryImportActive(run.status),
      getUpdatedAt: (run) => run.heartbeat_at ?? run.updated_at,
      getError: (run) => run.status === 'failed' ? (run.error_message || '灵网日记导入失败') : '',
      pollIntervalMs: LINGNET_DIARY_IMPORT_POLL_INTERVAL_MS,
      idleTimeoutMs: LINGNET_DIARY_IMPORT_WAIT_TIMEOUT_MS,
    });
  };

  const startLingnetDiaryImport = async (date: Date, confirmDuplicate = false): Promise<LingnetDiaryImportRunResponse | null> => {
    try {
      return await startLingnetDiaryImportRun({
        date: toDateStr(date),
        confirm_duplicate: confirmDuplicate
      });
    } catch (error) {
      const maybeError = error as {
        response?: {
          status?: number;
          data?: {
            detail?: string | { code?: string; message?: string; run_id?: string; duplicate_count?: number };
          };
        };
        message?: string;
      };
      const detail = maybeError.response?.data?.detail;
      if (typeof detail === 'object' && detail?.code === 'active_import') {
        const activeRunId = typeof detail.run_id === 'string' ? detail.run_id.trim() : '';
        if (activeRunId) {
          notify('info', detail.message || '灵网日记仍在导入中，继续等待当前任务');
          return await fetchLingnetDiaryImportRun(activeRunId);
        }
        await showLingnetDiaryImportError(detail.message || '该日期的 灵网日记仍在导入中，请稍后再试。');
        return null;
      }
      if (maybeError.response?.status === 409 && !confirmDuplicate) {
        const message = typeof detail === 'object' && detail?.message
          ? detail.message
          : '该日期已导入过 灵网日记，继续会重复生成一批新节点。';
        const confirmed = await ask({ title: '重复导入确认', message, confirmText: '继续导入', cancelText: '取消' });
        if (!confirmed || lifecycleSignal.aborted) return null;
        return startLingnetDiaryImport(date, true);
      }
      await showLingnetDiaryImportError(
        (typeof maybeError.response?.data?.detail === 'string' && maybeError.response.data.detail)
        || maybeError.message
      );
      return null;
    }
  };

  const importLingnetDiaryForDay = async (date: Date) => {
    if (!requireLoginForLingnetDiary() || lingnetDiaryImporting()) return;
    lingnetDiaryImporting(true);
    const targetDate = new Date(date);
    try {
      const startedRun = await startLingnetDiaryImport(targetDate);
      if (!startedRun || lifecycleSignal.aborted) return;
      notify('info', '正在导入 灵网日记');
      const completedRun = await waitForLingnetDiaryImportRun(startedRun.id);
      if (lifecycleSignal.aborted) return;
      if (completedRun.status === 'failed') {
        await showLingnetDiaryImportError(completedRun.error_message);
        return;
      }
      if (isLingnetDiaryImportActive(completedRun.status)) {
        notify('warning', '灵网日记仍在运行，请稍后刷新日历查看结果');
        return;
      }
      if (completedRun.status !== 'completed') {
        await showLingnetDiaryImportError(completedRun.error_message || `灵网日记状态异常：${completedRun.status}`);
        return;
      }
      clearCalendarQueryCache();
      await refreshData({ silent: true });
      if (lifecycleSignal.aborted) return;
      completedRun.created_note_ids.forEach(noteId => noteStore.addNoteToTab(source.tabId, noteId));
      if (completedRun.created_note_ids.length > 0) {
        selection.setNoteId(noteKey(completedRun.created_note_ids[0]));
        notify('success', completedRun.stage_label || `已创建 ${completedRun.created_note_ids.length} 个节点`);
      } else {
        notify('info', completedRun.stage_label || '当天没有可导入的 灵网任务记录');
      }
    } catch (error) {
      const maybeError = error as {
        response?: { data?: { detail?: string; message?: string } };
        message?: string;
      };
      await showLingnetDiaryImportError(
        maybeError.response?.data?.detail
        || maybeError.response?.data?.message
        || maybeError.message
      );
    } finally {
      lingnetDiaryImporting(false);
    }
  };

  const refreshLingnetWorkloadStats = async () => {
    if (lifecycleSignal.aborted || !showLingnetWorkload() || !isAuthenticated()) return;
    const requestId = ++latestLingnetWorkloadRequestId;
    lingnetWorkloadError('');
    try {
      const response = await fetchLingnetWorkload();
      if (lifecycleSignal.aborted || requestId !== latestLingnetWorkloadRequestId) return;
      const available = response.lingnet_available !== false;
      lingnetHistoricalSecondsByDay(available
        ? response.day_seconds
        : { ...lingnetHistoricalSecondsByDay(), ...response.day_seconds });
      if (!available) lingnetWorkloadError('读取灵网统计失败');
    } catch (error: any) {
      if (lifecycleSignal.aborted || requestId !== latestLingnetWorkloadRequestId) return;
      lingnetWorkloadError(error?.response?.data?.detail || error?.message || '读取灵网统计失败');
    } finally {
      if (!lifecycleSignal.aborted && requestId === latestLingnetWorkloadRequestId && isActive() && isAuthenticated()) {
        scheduleLingnetWorkloadRefresh(LINGNET_WORKLOAD_AUTO_REFRESH_COOLDOWN_MS);
      }
    }
  };
  const scheduleLingnetWorkloadRefresh = (delay = 300) => {
    if (scheduledLingnetWorkloadRefreshTimer !== null) clearTimeout(scheduledLingnetWorkloadRefreshTimer);
    scheduledLingnetWorkloadRefreshTimer = setTimeout(() => {
      scheduledLingnetWorkloadRefreshTimer = null;
      if (isActive()) void refreshLingnetWorkloadStats();
      else inactiveCalendarRefreshPending = true;
    }, delay);
  };

  let scheduledCalendarRefreshToken = 0;
  let scheduledCalendarRefreshTimer: ReturnType<typeof setTimeout> | null = null;
  let inactiveCalendarRefreshPending = false;

  const scheduleCalendarRefresh = () => {
    if (!isActive()) {
      inactiveCalendarRefreshPending = true;
      return;
    }
    const token = ++scheduledCalendarRefreshToken;
    if (scheduledCalendarRefreshTimer !== null) {
      clearTimeout(scheduledCalendarRefreshTimer);
    }
    scheduledCalendarRefreshTimer = setTimeout(() => {
      scheduledCalendarRefreshTimer = null;
      if (token !== scheduledCalendarRefreshToken) return;
      void refreshData({ silent: true });
    }, CALENDAR_REFRESH_DEBOUNCE_MS);
  };

  const isToday = (d: Date) => {
    const now = new Date();
    return d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  };

  type CalendarDay = {
    date: Date;
    dateStr: string;
    dayNum: number;
    isCurrentMonth: boolean;
    lunarDay: string;
    festival?: string;
    jieQi?: string;
    holidayName?: string;
    isRest?: boolean | null;
  };

  const buildDayMeta = (date: Date) => {
    let lunarDay = '';
    let festival: string | undefined;
    let jieQi: string | undefined;
    let holidayName: string | undefined;
    let isRest: boolean | null | undefined;

    try {
      const solar = Solar.fromDate(date as any);
      const lunar = solar.getLunar?.();
      const dayInChinese = lunar?.getDayInChinese?.();
      const monthInChinese = lunar?.getMonthInChinese?.();
      lunarDay = dayInChinese === '初一' && monthInChinese ? `${monthInChinese}月` : (dayInChinese || '');

      const lunarFestivals: string[] = lunar?.getFestivals?.() || [];
      const solarFestivals: string[] = solar.getFestivals?.() || [];
      festival = [...lunarFestivals, ...solarFestivals][0];
      jieQi = lunar?.getJieQi?.() || undefined;

      const h = HolidayUtil.getHoliday?.(date.getFullYear(), date.getMonth() + 1, date.getDate());
      if (h) {
        holidayName = h.getName?.() || h.getName || undefined;
        if (typeof h.isWork === 'function') isRest = !h.isWork();
        else if (typeof h.isRest === 'function') isRest = h.isRest();
        else if (typeof h.getWork === 'function') isRest = h.getWork() !== 1;
        else isRest = true;
      }
    } catch (e) {
      lunarDay = '';
    }

    return { lunarDay, festival, jieQi, holidayName, isRest: isRest ?? null };
  };

  const startPadding = computed(() => {
    const first = new Date(monthAnchor().getFullYear(), monthAnchor().getMonth(), 1);
    const day = first.getDay();
    return (day + 6) % 7;
  });

  const gridDays = computed<CalendarDay[]>(() => {
    const d = monthAnchor();
    const year = d.getFullYear();
    const month = d.getMonth();
    const dayCount = new Date(year, month + 1, 0).getDate();

    const totalCells = Math.ceil((startPadding() + dayCount) / 7) * 7;
    const gridStart = new Date(year, month, 1 - startPadding());

    const list: CalendarDay[] = [];
    for (let i = 0; i < totalCells; i += 1) {
      const date = new Date(gridStart);
      date.setDate(gridStart.getDate() + i);
      const meta = buildDayMeta(date);
      list.push({
        date,
        dateStr: toDateStr(date),
        dayNum: date.getDate(),
        isCurrentMonth: date.getFullYear() === year && date.getMonth() === month,
        lunarDay: meta.lunarDay,
        festival: meta.festival,
        jieQi: meta.jieQi,
        holidayName: meta.holidayName,
        isRest: meta.isRest
      });
    }
    return list;
  });

  // 每周都预留五行普通日记的阅读和书写位置，避免稀疏周被压成一行。
  const WEEK_BASE_WEIGHT = 2;

  const getWeekLevelFromCount = (count: number) => {
    if (count <= 0) return 0;
    // 1, 3, 6, 10... 条对应 1, 2, 3, 4 级；中间数量平滑落在小数级别。
    return (Math.sqrt(1 + 8 * count) - 1) / 2;
  };

  const isCurrentWeekRow = (week: CalendarDay[]) => week.some(day => isToday(day.date));

  const gridTemplateRows = computed(() => {
    const days = gridDays();
    if (!days.length) return '';

    const rowsCount = days.length / 7;
    const weekRows = Array.from({ length: rowsCount }, (_, i) => days.slice(i * 7, i * 7 + 7));
    if (calendarLayout() === 'expanded') {
      return weekRows.map(() => `minmax(${MONTH_WEEK_ROW_MIN_HEIGHT}px, max-content)`).join(' ');
    }
    const expandsInCompact = (week: CalendarDay[]) => compactEntries()
      && week.some(day => expandedCompactDays().has(day.dateStr));
    if (calendarLayout() === 'uniform') {
      return weekRows.map(week => expandsInCompact(week)
        ? `minmax(${MONTH_WEEK_ROW_MIN_HEIGHT}px, max-content)`
        : `${MONTH_WEEK_ROW_MIN_HEIGHT}px`).join(' ');
    }
    const weekNoteCounts = weekRows.map(week => week.reduce((sum, day) => sum + getNotesForDay(day.date).length, 0));
    const maxWeekNoteCount = Math.max(...weekNoteCounts, 0);

    return weekRows.map((week, index) => {
      const weekNoteCount = weekNoteCounts[index];
      const effectiveCount = isCurrentWeekRow(week) ? Math.max(weekNoteCount, maxWeekNoteCount) : weekNoteCount;
      const level = getWeekLevelFromCount(effectiveCount);
      const weight = Number((WEEK_BASE_WEIGHT + level).toFixed(3));
      const height = Math.min(
        MONTH_WEEK_ROW_MAX_HEIGHT,
        Math.max(MONTH_WEEK_ROW_MIN_HEIGHT, Math.round(weight * MONTH_WEEK_ROW_UNIT_HEIGHT))
      );
      return expandsInCompact(week) ? `minmax(${height}px, max-content)` : `${height}px`;
    }).join(' ');
  });

  const gridStartTs = computed(() => gridDays()[0]?.date.getTime() ?? monthStartTs());
  const gridEndTs = computed(() => {
    const last = gridDays()[gridDays().length - 1]?.date;
    if (!last) return monthEndTs();
    return new Date(last.getFullYear(), last.getMonth(), last.getDate() + 1).getTime();
  });
  const periodStartTs = computed(() => {
    if (calendarScale() === 'era') return calendarEraStart;
    if (calendarScale() === 'volume') return volumeStartTs();
    if (calendarScale() === 'year') return yearStartTs();
    return gridStartTs();
  });
  const periodEndTs = computed(() => {
    if (calendarScale() === 'era') return calendarEraEnd;
    if (calendarScale() === 'volume') return volumeEndTs();
    if (calendarScale() === 'year') return yearEndTs();
    return gridEndTs();
  });

  const fixedViewProgram = computed(() => ({
    default: true,
    rules: (source.rules || []).map(rule => normalizeNoteProgramRule(rule))
  }));

  const applyCalendarViewProgram = (notes: NoteNode[], program: NoteProgramChannel) => (
    isAllVisibleProgram(program) ? notes : applyNoteProgramChannelLocally(notes, program)
  );

  const visibleNotes = computed(() => {
    void tabDataRevision();
    const tabNotes = noteStore.getTabNotes(source.tabId);
    const fixedNotes = applyCalendarViewProgram(tabNotes, fixedViewProgram());
    return applyCalendarViewProgram(fixedNotes, viewProgram());
  });

  const notesByDay = computed(() => {
    const map = new Map<string, NoteNode[]>();

    for (const note of visibleNotes()) {
      const ts = note.start_at || note.created_at;
      if (!ts) continue;
      const key = toDateStr(new Date(ts));
      const arr = map.get(key) || [];
      arr.push(note);
      map.set(key, arr);
    }

    const compare = createCalendarDayComparator(presentation().settings?.daySortRules ?? defaultCalendarDaySort());
    for (const arr of map.values()) arr.sort(compare);

    return map;
  });

  const getNotesForDay = (date: Date) => {
    return notesByDay().get(toDateStr(date)) || [];
  };

  const openNote = (id: string, event: MouseEvent) => {
    details.select(source.tabId, id, event.ctrlKey || event.metaKey);
  };

  type NoteRenderMeta = {
    signature: string;
    visual: ReturnType<typeof getCalendarWeightVisual>;
    progress: NoteProgress;
  };

  const noteRenderMetaCache = new Map<string, NoteRenderMeta>();
  const buildNoteRenderSignature = (note: NoteNode) => {
    const rawNote = note;
    return JSON.stringify([
      rawNote.primary_category,
      rawNote.note_categories,
      rawNote.completion_progress_expr ?? null,
      rawNote.weight ?? 0,
      getAnchorRgbFromCustomFields(rawNote.custom_fields),
      notePaletteRenderSignature(),
      presentation().settings?.nodeStyles?.category,
      weightStyleStart(),
    ]);
  };

  const pruneNoteRenderMetaCache = () => {
    while (noteRenderMetaCache.size > NOTE_RENDER_META_CACHE_LIMIT) {
      const firstKey = noteRenderMetaCache.keys().next().value;
      if (!firstKey) break;
      noteRenderMetaCache.delete(firstKey);
    }
  };

  const getNoteRenderMeta = (note: NoteNode): NoteRenderMeta => {
    const rawNote = note;
    const key = noteKey(rawNote.id);
    const signature = buildNoteRenderSignature(rawNote);
    const cached = noteRenderMetaCache.get(key);
    if (cached?.signature === signature) return cached;

    const progress = parseNoteProgress(rawNote.completion_progress_expr);
    const category = rawNote.primary_category || NOTE_CATEGORY_UNCATEGORIZED;
    const weight = Number(rawNote.weight ?? 0);
    const categoryEnabled = presentation().settings?.nodeStyles?.category !== false;
    const level = getCalendarWeightStyleLevel(weight, weightStyleStart());
    let anchorKey: string | undefined;
    let categoryColor: string | undefined;
    if (categoryEnabled && weight >= 2) {
      const ownKey = `anchor:${key}`;
      if (palette().items[ownKey]) {
        anchorKey = ownKey;
        categoryColor = getNodeTypeConfig(ownKey).baseColor;
      } else {
        const theme = getNodeTheme(category, null, rawNote.note_categories);
        if (!theme.colorless) categoryColor = theme.baseColor;
      }
    } else if (categoryEnabled && weight === 1) {
      const anchors = normalizeNoteTypeAssignments(rawNote.note_categories, category).filter(assignment =>
        assignment.weight > 0 && assignment.key.startsWith('anchor:') && palette().items[assignment.key]);
      if (anchors.length) {
        anchorKey = derivePrimaryNodeType(anchors);
        categoryColor = resolveNoteTypesColor(anchors) ?? undefined;
      }
    }
    const meta: NoteRenderMeta = {
      signature,
      visual: getCalendarWeightVisual(level, categoryColor, weight, categoryEnabled ? rawNote.custom_fields ?? null : null, anchorKey),
      progress,
    };
    noteRenderMetaCache.set(key, meta);
    pruneNoteRenderMetaCache();
    return meta;
  };

  const expandedCompactDays = cell(new Set<string>());
  observe(periodStartTs, () => expandedCompactDays(new Set()));
  const compactMonthPlans = computed(() => {
    const result = new Map<string, Omit<CompactDayPlan, 'items'> & { items: Map<string, CompactPlacement> }>();
    if (!compactEntries() || calendarScale() !== 'month') return result;
    const expandWeeks = calendarLayout() === 'expanded';
    const weekHeights = compactWeekHeights();
    for (const [index, day] of gridDays().entries()) {
      const items = getNotesForDay(day.date).map(note => {
        const { height, fontSize } = getNoteRenderMeta(note).visual;
        return { id: String(note.id), title: note.title || '', weight: Number(note.weight ?? 0), height, fontSize,
          badge: presentation().settings?.nodeStyles?.form !== false && ['document', 'memo', 'music', 'video', 'game', 'book'].includes(note.note_form || '') };
      });
      const availableHeight = expandWeeks ? Infinity : weekHeights[Math.floor(index / 7)] ?? Infinity;
      const plan = compactCalendarDay(items, compactDayWidth(), expandedCompactDays().has(day.dateStr),
        presentation().settings?.compactDayRows, availableHeight);
      result.set(day.dateStr, { ...plan, items: new Map(plan.items.map(item => [item.id, item])) });
    }
    return result;
  });
  const getDisplayedDayNotes = (date: Date, key: string) => {
    const notes = getNotesForDay(date);
    const plan = compactMonthPlans().get(key);
    return plan?.hiddenCount ? notes.slice(0, plan.items.size) : notes;
  };
  const getCompactPlacement = (note: NoteNode, date: string) => compactMonthPlans().get(date)?.items.get(String(note.id));

  const clearCalendarRenderCaches = () => {
    noteRenderMetaCache.clear();
  };

  const getNoteTime = (note: NoteNode) => note.start_at || note.created_at || 0;


  const lingnetSecondsByDay = computed(() => new Map<string, number>(Object.entries(lingnetHistoricalSecondsByDay())));

  const lingnetSecondsByMonth = computed(() => {
    const map = new Map<string, number>();
    for (const [dateKey, seconds] of lingnetSecondsByDay().entries()) {
      const monthKey = dateKey.slice(0, 7);
      map.set(monthKey, (map.get(monthKey) || 0) + seconds);
    }
    return map;
  });

  const getLingnetSecondsForDate = (date: Date) => lingnetSecondsByDay().get(toDateStr(date)) || 0;
  const getLingnetSecondsForYearMonth = (year: number, monthIndex: number) => (
    lingnetSecondsByMonth().get(`${year}-${pad2(monthIndex + 1)}`) || 0
  );

  const shouldShowLingnetHours = (seconds: number) => Math.round(seconds / LINGNET_WORKLOAD_HOUR_SECONDS) > 0;
  const formatLingnetHours = (seconds: number) => `${Math.round(seconds / LINGNET_WORKLOAD_HOUR_SECONDS)}h`;
  const shouldShowLingnetDailyMetric = (date: Date) => shouldShowLingnetHours(getLingnetSecondsForDate(date));
  const formatLingnetDailyMetric = (date: Date) => formatLingnetHours(getLingnetSecondsForDate(date));
  const lingnetWorkloadStatusText = computed(() => {
    if (!showLingnetWorkload()) return '';
    if (lingnetWorkloadError()) {
      return isAuthenticated() ? '灵网统计读取失败' : '登录后显示灵网统计';
    }
    return '';
  });
  const lingnetWorkloadStatusType = computed(() => (
    lingnetWorkloadError() && isAuthenticated() ? 'warning' : 'info'
  ));



  type RepresentativeBucket = {
    totalCount: number;
    rankedNotes: NoteNode[];
  };

  const createRepresentativeBucket = (): RepresentativeBucket => ({
    totalCount: 0,
    rankedNotes: [],
  });

  const compareNoteTimeAsc = (a: NoteNode, b: NoteNode) => getNoteTime(a) - getNoteTime(b);

  const compareYearRepresentativePriority = (a: NoteNode, b: NoteNode) => Number(b.weight || 0) - Number(a.weight || 0);

  const addRepresentativeNote = (bucket: RepresentativeBucket, note: NoteNode) => {
    bucket.totalCount += 1;
    bucket.rankedNotes.push(note);
  };

  const takeRepresentativeNotes = (notes: NoteNode[], key: string, pageSize: number) => (
    selectCalendarRepresentatives(
      notes, bucketVisibleLimit(key, pageSize), compareYearRepresentativePriority, compareNoteTimeAsc, getNoteTime, pageSize,
    )
  );

  const monthLabels = Array.from({ length: 12 }, (_, index) => `${index + 1}月`);
  const getYearMonthMemoKey = (year: number, monthIndex: number) => `${year}-${pad2(monthIndex + 1)}`;
  const getYearMonthMemo = (key: string) => yearMonthMemos()[key]?.trim() || '';
  const getYearTitle = (key: string) => yearTitles()[key]?.trim() || '';

  let yearMonthMemosLoadPromise: Promise<void> | null = null;

  const loadYearMonthMemos = async () => {
    if (yearMonthMemosLoaded()) return;
    if (yearMonthMemosLoadPromise) return yearMonthMemosLoadPromise;

    const perfStartedAt = calendarPerfEnabled ? performance.now() : 0;
    yearMonthMemosLoadPromise = (async () => {
      try {
        const response = await fetchCalendarYearMonthMemos();
        if (lifecycleSignal.aborted) return;
        const remoteMemos = normalizeYearMonthMemos(response.memos);
        const remoteYearTitles = normalizeYearTitles(response.year_titles);
        yearMonthMemosLoaded(true);
        if (Object.keys(remoteMemos).length === 0 && Object.keys(remoteYearTitles).length === 0) return;

        const mergedMemos = normalizeYearMonthMemos({
          ...yearMonthMemos(),
          ...remoteMemos
        });
        const mergedYearTitles = normalizeYearTitles({
          ...yearTitles(),
          ...remoteYearTitles
        });
        yearMonthMemos(mergedMemos);
        yearTitles(mergedYearTitles);
        noteStore.updateTabViewState(source.tabId, {
          yearMonthMemos: { ...mergedMemos },
          yearTitles: { ...mergedYearTitles }
        });
      } catch (error) {
        console.warn('Failed to load calendar year-month memos:', error);
      } finally {
        yearMonthMemosLoadPromise = null;
        logCalendarPerf('loadYearMonthMemos', perfStartedAt);
      }
    })();

    return yearMonthMemosLoadPromise;
  };

  const persistCalendarTextSettings = (errorMessage: string) => {
    noteStore.updateTabViewState(source.tabId, {
      yearMonthMemos: { ...yearMonthMemos() },
      yearTitles: { ...yearTitles() }
    });
    void saveCalendarYearMonthMemos(yearMonthMemos(), yearTitles()).catch(error => {
      console.warn('Failed to save calendar text settings:', error);
      notify('error', errorMessage);
    });
  };

  const generatingYearTitles = cell(new Set<string>());
  const regenerateYearTitle = async (year: string) => {
    if (generatingYearTitles().has(year)) return;
    generatingYearTitles(new Set([...generatingYearTitles(), year]));
    try {
      const result = await regenerateCalendarYearTitle(year);
      if (lifecycleSignal.aborted) return;
      yearTitles({ ...yearTitles(), ...result.year_titles });
      yearMonthMemos({ ...yearMonthMemos(), ...result.memos });
      noteStore.updateTabViewState(source.tabId, { yearTitles: { ...yearTitles() }, yearMonthMemos: { ...yearMonthMemos() } });
      notify('success', '年度标题已更新');
    } catch (error: any) {
      notify('error', error?.response?.data?.detail || error?.message || '生成失败，原标题已保留');
    } finally { generatingYearTitles(new Set([...generatingYearTitles()].filter(key => key !== year))); }
  };
  const generatingMonthTitles = cell(new Set<string>());
  const regenerateMonthTitle = async (month: string) => {
    if (generatingMonthTitles().has(month)) return;
    generatingMonthTitles(new Set([...generatingMonthTitles(), month]));
    try {
      const result = await regenerateCalendarMonthTitle(month);
      if (lifecycleSignal.aborted) return;
      yearMonthMemos({ ...yearMonthMemos(), [month]: result.title });
      noteStore.updateTabViewState(source.tabId, { yearMonthMemos: { ...yearMonthMemos() } });
      notify('success', '月份标题已更新');
    } catch (error: any) {
      notify('error', error?.response?.data?.detail || error?.message || '生成失败，原标题已保留');
    } finally { generatingMonthTitles(new Set([...generatingMonthTitles()].filter(key => key !== month))); }
  };
  const persistYearMonthMemos = () => persistCalendarTextSettings('保存月总结失败');
  const persistYearTitles = () => persistCalendarTextSettings('保存年标题失败');

  const saveYearMonthMemo = (key: string, draft: string) => {
    const next = draft.trim();
    if (next === getYearMonthMemo(key)) return;
    const memos = { ...yearMonthMemos() };
    if (next) memos[key] = next;
    else delete memos[key];
    yearMonthMemos(memos);
    persistYearMonthMemos();
  };

  const saveYearTitle = (key: string, draft: string) => {
    const next = draft.trim();
    if (next === getYearTitle(key)) return;
    const titles = { ...yearTitles() };
    if (next) titles[key] = next;
    else delete titles[key];
    yearTitles(titles);
    persistYearTitles();
  };

  type YearMonthSummary = {
    monthIndex: number;
    monthLabel: string;
    memoKey: string;
    totalCount: number;
    visibleNotes: NoteNode[];
    hiddenCount: number;
    lingnetSeconds: number;
    isCurrentMonth: boolean;
    isSparse: boolean;
  };

  const yearMonthRepresentativeBuckets = computed(() => {
    const buckets = Array.from({ length: 12 }, () => createRepresentativeBucket());
    const start = yearStartTs();
    const end = yearEndTs();

    for (const note of visibleNotes()) {
      const ts = getNoteTime(note);
      if (!ts || ts < start || ts >= end) continue;
      const date = new Date(ts);
      const bucket = buckets[date.getMonth()];
      if (bucket) addRepresentativeNote(bucket, note);
    }
    return buckets;
  });

  const yearMonthSummaries = computed<YearMonthSummary[]>(() => {
    const now = new Date();
    const hasSummary = calendarScale() === 'year'
      && hasCalendarSummaryBucket(getYearSummaryBucketKey(currentYear(), 0));
    if (hasSummary) {
      return Array.from({ length: 12 }, (_, monthIndex) => {
        const summaryBucket = getCalendarSummaryBucket(getYearSummaryBucketKey(currentYear(), monthIndex));
        const totalCount = summaryBucket?.total_nodes ?? 0;
        const visible = (summaryBucket?.nodes || []).slice().sort(compareNoteTimeAsc);
        return {
          monthIndex,
          monthLabel: monthLabels[monthIndex] || `${monthIndex + 1}月`,
          memoKey: getYearMonthMemoKey(currentYear(), monthIndex),
          totalCount,
          visibleNotes: visible,
          hiddenCount: Math.max(0, totalCount - visible.length),
          lingnetSeconds: getLingnetSecondsForYearMonth(currentYear(), monthIndex),
          isCurrentMonth: currentYear() === now.getFullYear() && monthIndex === now.getMonth(),
          isSparse: totalCount > 0 && totalCount <= YEAR_MONTH_SPARSE_TOTAL_LIMIT
        };
      });
    }
    return yearMonthRepresentativeBuckets().map((bucket, monthIndex) => {
      const totalCount = bucket.totalCount;
      const visible = takeRepresentativeNotes(bucket.rankedNotes, getYearSummaryBucketKey(currentYear(), monthIndex), yearMonthVisibleLimit());

      return {
        monthIndex,
        monthLabel: monthLabels[monthIndex] || `${monthIndex + 1}月`,
        memoKey: getYearMonthMemoKey(currentYear(), monthIndex),
        totalCount,
        visibleNotes: visible,
        hiddenCount: Math.max(0, totalCount - visible.length),
        lingnetSeconds: getLingnetSecondsForYearMonth(currentYear(), monthIndex),
        isCurrentMonth: currentYear() === now.getFullYear() && monthIndex === now.getMonth(),
        isSparse: totalCount > 0 && totalCount <= YEAR_MONTH_SPARSE_TOTAL_LIMIT
      };
    });
  });

  const yearVisibleNoteCount = computed(() => yearMonthSummaries().reduce((sum, month) => sum + month.totalCount, 0));
  const yearDisplayedNoteCount = computed(() => yearMonthSummaries().reduce((sum, month) => sum + month.visibleNotes.length, 0));

  type VolumeMonthSummary = {
    hiddenCount: number;
    monthIndex: number;
    monthLabel: string;
    visibleNotes: NoteNode[];
  };

  type VolumeYearSummary = {
    year: number;
    yearLabel: string;
    periodLabel: string;
    titleKey: string;
    title: string;
    months: VolumeMonthSummary[];
    isCurrentYear: boolean;
  };

  type CalendarYearSegment = {
    volumeId: string;
    year: number;
    index: number;
    count: number;
    startTs: number;
    endTs: number;
  };

  const volumeYearSegmentMap = computed(() => {
    const map = new Map<string, CalendarYearSegment>();
    const yearSegments = new Map<number, Omit<CalendarYearSegment, 'index' | 'count'>[]>();
    for (const volume of calendarVolumeRanges) {
      const start = new Date(volume.startTs);
      const end = new Date(volume.endTs - 1);
      for (let year = start.getFullYear(); year <= end.getFullYear(); year += 1) {
        const yearStartTs = new Date(year, 0, 1).getTime();
        const yearEndTs = new Date(year + 1, 0, 1).getTime();
        const startTs = Math.max(volume.startTs, yearStartTs);
        const endTs = Math.min(volume.endTs, yearEndTs);
        if (startTs >= endTs) continue;
        const segments = yearSegments.get(year) || [];
        segments.push({ volumeId: volume.id, year, startTs, endTs });
        yearSegments.set(year, segments);
      }
    }

    for (const segments of yearSegments.values()) {
      segments.sort((a, b) => a.startTs - b.startTs);
      segments.forEach((segment, index) => {
        map.set(`${segment.volumeId}:${segment.year}`, {
          ...segment,
          index,
          count: segments.length,
        });
      });
    }
    return map;
  });

  const getYearSegment = (volumeId: string, year: number) => (
    volumeYearSegmentMap().get(`${volumeId}:${year}`)
  );

  const getYearSegmentSuffix = (segment?: CalendarYearSegment) => {
    if (!segment || segment.count <= 1) return '';
    if (segment.count === 2) return segment.index === 0 ? '上' : '下';
    return String(segment.index + 1);
  };

  const getYearSegmentLabel = (volumeId: string, year: number) => {
    const suffix = getYearSegmentSuffix(getYearSegment(volumeId, year));
    return suffix ? `${year}${suffix}` : `${year}年`;
  };

  const getYearSegmentPeriodLabel = (volumeId: string, year: number) => {
    const segment = getYearSegment(volumeId, year);
    if (!segment || segment.count <= 1) return `${year}年`;
    return `${getYearSegmentLabel(volumeId, year)}（${formatDateShort(segment.startTs)} - ${formatDateShort(segment.endTs - 1)}）`;
  };

  const getYearSegmentTitle = (volumeId: string, year: number) => {
    const title = getYearTitle(String(year));
    const segment = getYearSegment(volumeId, year);
    if (!title || !segment || segment.count <= 1) return title;

    const parts = title.split(/\s*[\/／]\s*/).map(part => part.trim()).filter(Boolean);
    if (parts.length < segment.count) {
      return segment.index > 0 ? getVolumeTopicTitle(volumeId) || title : title;
    }
    return parts[Math.min(segment.index, parts.length - 1)] || title;
  };

  const volumeYears = computed(() => {
    const start = dateFromTuple(currentVolume().start);
    const end = new Date(volumeEndTs() - 1);
    const years: number[] = [];
    for (let year = start.getFullYear(); year <= end.getFullYear(); year += 1) {
      years.push(year);
    }
    return years;
  });

  const volumeYearMonthRepresentativeBuckets = computed(() => {
    const start = volumeStartTs();
    const end = volumeEndTs();
    const bucketsByYear = new Map<number, RepresentativeBucket[]>();

    for (const note of visibleNotes()) {
      const ts = getNoteTime(note);
      if (!ts || ts < start || ts >= end) continue;
      const date = new Date(ts);
      const year = date.getFullYear();
      const monthIndex = date.getMonth();
      let buckets = bucketsByYear.get(year);
      if (!buckets) {
        buckets = Array.from({ length: 12 }, () => createRepresentativeBucket());
        bucketsByYear.set(year, buckets);
      }
      const bucket = buckets[monthIndex];
      if (bucket) addRepresentativeNote(bucket, note);
    }

    return bucketsByYear;
  });

  const buildVolumeMonthSummaries = (monthBuckets: RepresentativeBucket[], year: number) => (
    monthBuckets.flatMap((bucket, monthIndex) => {
      if (bucket.totalCount === 0) return [];

      const source = bucket.rankedNotes;
      const visibleNotes = takeRepresentativeNotes(source, getVolumeSummaryBucketKey(currentVolume().id, year, monthIndex), volumeMonthVisibleLimit());

      if (visibleNotes.length === 0) return [];
      return [{
        monthIndex,
        monthLabel: `${pad2(monthIndex + 1)}月`,
        hiddenCount: Math.max(0, bucket.totalCount - visibleNotes.length),
        visibleNotes
      }];
    })
  );

  const volumeYearSummaries = computed<VolumeYearSummary[]>(() => {
    const now = new Date();
    const hasSummary = calendarScale() === 'volume'
      && Object.keys(calendarSummaryBuckets()).some(key => key.startsWith(`volume:${currentVolume().id}:`));
    return volumeYears().map(year => {
      const monthBuckets = hasSummary
        ? null
        : volumeYearMonthRepresentativeBuckets().get(year)
          || Array.from({ length: 12 }, () => createRepresentativeBucket());
      return {
        year,
        yearLabel: getYearSegmentLabel(currentVolume().id, year),
        periodLabel: getYearSegmentPeriodLabel(currentVolume().id, year),
        titleKey: String(year),
        title: getYearSegmentTitle(currentVolume().id, year),
        months: hasSummary
          ? Array.from({ length: 12 }, (_, monthIndex) => {
            const summaryBucket = getCalendarSummaryBucket(getVolumeSummaryBucketKey(currentVolume().id, year, monthIndex));
            if (!summaryBucket?.total_nodes) return null;
            const visibleNotes = summaryBucket.nodes.slice().sort(compareNoteTimeAsc);
            if (visibleNotes.length === 0) return null;
            return {
              monthIndex,
              monthLabel: `${pad2(monthIndex + 1)}月`,
              hiddenCount: Math.max(0, summaryBucket.total_nodes - visibleNotes.length),
              visibleNotes,
            };
          }).filter((month): month is VolumeMonthSummary => Boolean(month))
          : buildVolumeMonthSummaries(monthBuckets || [], year),
        isCurrentYear: year === now.getFullYear()
      };
    });
  });

  type EraYearSummary = {
    year: number;
    yearLabel: string;
    periodLabel: string;
    title: string;
    visibleNotes: NoteNode[];
    hiddenCount: number;
  };

  type EraVolumeSummary = {
    id: string;
    label: string;
    years: EraYearSummary[];
  };

  const findVolumeDefinitionByTime = (ts: number) => (
    calendarVolumeRanges.find(item => ts >= item.startTs && ts < item.endTs)
  );

  const eraVolumeYearRepresentativeBuckets = computed(() => {
    const bucketsByVolumeYear = new Map<string, Map<number, RepresentativeBucket>>();

    for (const note of visibleNotes()) {
      const ts = getNoteTime(note);
      if (!ts || ts < calendarEraStart || ts >= calendarEraEnd) continue;
      const volume = findVolumeDefinitionByTime(ts);
      if (!volume) continue;

      const year = new Date(ts).getFullYear();
      let yearMap = bucketsByVolumeYear.get(volume.id);
      if (!yearMap) {
        yearMap = new Map<number, RepresentativeBucket>();
        bucketsByVolumeYear.set(volume.id, yearMap);
      }
      let bucket = yearMap.get(year);
      if (!bucket) {
        bucket = createRepresentativeBucket();
        yearMap.set(year, bucket);
      }
      addRepresentativeNote(bucket, note);
    }

    return bucketsByVolumeYear;
  });

  const eraVolumeSummaries = computed<EraVolumeSummary[]>(() => {
    const hasSummary = calendarScale() === 'era'
      && Object.keys(calendarSummaryBuckets()).some(key => key.startsWith('era:'));
    return calendarVolumeRanges.flatMap(volume => {
      const start = new Date(volume.startTs);
      const end = new Date(volume.endTs - 1);
      const yearMap = hasSummary
        ? new Map<number, RepresentativeBucket>()
        : eraVolumeYearRepresentativeBuckets().get(volume.id) || new Map<number, RepresentativeBucket>();
      const years: EraYearSummary[] = [];

      for (let year = start.getFullYear(); year <= end.getFullYear(); year += 1) {
        const title = getYearTitle(String(year));
        const bucket = yearMap.get(year);
        const summaryBucket = hasSummary ? getCalendarSummaryBucket(getEraSummaryBucketKey(volume.id, year)) : undefined;
        const totalCount = summaryBucket?.total_nodes ?? bucket?.totalCount ?? 0;
        if (!title && !totalCount) continue;

        const source = bucket?.rankedNotes || [];
        const candidateCount = totalCount;
        const visibleYearNotes = summaryBucket
          ? summaryBucket.nodes.slice().sort(compareNoteTimeAsc)
          : takeRepresentativeNotes(source, getEraSummaryBucketKey(volume.id, year), eraYearVisibleLimit());

        years.push({
          year,
          yearLabel: getYearSegmentLabel(volume.id, year),
          periodLabel: getYearSegmentPeriodLabel(volume.id, year),
          title: getYearSegmentTitle(volume.id, year),
          visibleNotes: visibleYearNotes,
          hiddenCount: Math.max(0, candidateCount - visibleYearNotes.length)
        });
      }

      return years.length > 0 ? [{ id: volume.id, label: volume.label, years }] : [];
    });
  });

  const formatYearEventDay = (note: NoteNode) => pad2(new Date(getNoteTime(note)).getDate());
  const getYearEventDateKey = (note: NoteNode) => {
    const date = new Date(getNoteTime(note));
    return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
  };

  const shouldShowYearEventDay = (notes: NoteNode[], index: number) => {
    if (index <= 0) return true;
    const note = notes[index];
    const previous = notes[index - 1];
    if (!note || !previous) return true;
    return getYearEventDateKey(note) !== getYearEventDateKey(previous);
  };

  const getNoteCardProps = (note: NoteNode, monthDay?: string) => {
    const { visual, progress } = getNoteRenderMeta(note);
    const title = note.title?.trim() || '无标题';
    return {
      label: title.replace(/^w\d{6}\s*[:：]\s*/i, '').trim() || title,
      visual,
      progress,
      showProgress: presentation().settings?.nodeStyles?.progress !== false,
      form: presentation().settings?.nodeStyles?.form === false ? undefined : note.note_form,
      ...(monthDay === undefined
        ? { tooltip: `${title}\n权重：${note.weight || 0}` }
        : { maxLines: Math.max(1, Math.floor(visual.height / (visual.fontSize * 1.25))) }),
    };
  };

  const getMonthCardPlacementStyle = (note: NoteNode, date: string) => {
    const placement = getCompactPlacement(note, date);
    return placement ? {
      position: 'absolute' as const,
      left: `${placement.x}px`,
      top: `${placement.y}px`,
      width: `${placement.width}px`,
      marginBottom: 0,
    } : undefined;
  };

  const getSummaryCards = (notes: NoteNode[], showDays = false): CalendarCardEntry[] => notes.map((note, index) => ({
    id: noteKey(note.id),
    ...getNoteCardProps(note),
    day: showDays && shouldShowYearEventDay(notes, index) ? formatYearEventDay(note) : undefined,
  }));

  const monthGridModel = computed<Omit<CalendarMonthGridProps, 'onContext'>>(() => ({
    weekdays: weekDays,
    gridTemplateRows: gridTemplateRows(),
    allowCreate: allowCreate(),
    days: gridDays().map(day => {
      const plan = compactMonthPlans().get(day.dateStr);
      return {
        ...day,
        key: day.dateStr,
        isToday: isToday(day.date),
        workload: showLingnetWorkload() && shouldShowLingnetDailyMetric(day.date) ? formatLingnetDailyMetric(day.date) : undefined,
        compactExpanded: compactEntries() && expandedCompactDays().has(day.dateStr),
        compactHeight: plan?.height,
        compactMoreTop: plan?.moreTop,
        hiddenCount: plan?.hiddenCount ?? 0,
        cards: getDisplayedDayNotes(day.date, day.dateStr).map(note => ({
          id: noteKey(note.id),
          ...getNoteCardProps(note, day.dateStr),
          placement: getMonthCardPlacementStyle(note, day.dateStr),
        })),
      };
    }),
    onOpenNote: openNote,
    onCreateNote: createNoteForDay,
    onCompactExpand: (day, expanded) => {
      const days = new Set(expandedCompactDays());
      if (expanded) days.add(day);
      else days.delete(day);
      expandedCompactDays(days);
    },
  }));

  const queryPlan = computed(() => buildCalendarQueryPlan({
    scale: calendarScale(), startTs: periodStartTs(), endTs: periodEndTs(),
    year: currentYear(), volumeId: currentVolume().id, eraVolumes: calendarVolumeRanges,
    limit: activeMonthVisibleLimit(), data: appliedDataProgram(), view: viewProgram(),
    fixedData: source.rules ?? [], fixedView: fixedViewProgram(),
  }));
  const query = createCalendarQueryController({
    owner: cacheOwner(),
    signal: lifecycleSignal,
    getPlan: () => queryPlan(),
    isActive: () => isActive(),
    onInactive: () => { inactiveCalendarRefreshPending = true; },
    fetchSummary: fetchNoteCalendarSummary,
    queryTab: async (request, signal) => (await noteStore.queryNoteProgramForTab(source.tabId, request, { signal }))?.data,
    applyTab: (request, data) => noteStore.applyQueryResponseToTab(source.tabId, request, data),
    notice: notify,
    perf: calendarPerfEnabled ? logCalendarPerf : undefined,
  });
  const querySnapshot = cell(query.getSnapshot());
  collect(query.subscribe(() => querySnapshot(query.getSnapshot())));
  observe(() => queryPlan().key, query.changePlan);
  const calendarSummaryBuckets = computed(() => querySnapshot().buckets);
  const getCalendarSummaryBucket = (key: string) => calendarSummaryBuckets()[key];
  const hasCalendarSummaryBucket = (key: string) => Object.prototype.hasOwnProperty.call(calendarSummaryBuckets(), key);
  const bucketVisibleLimit = (key: string, pageSize: number) => pageSize * (querySnapshot().fallbackPages[key] ?? 1);
  const refreshData = query.refresh;
  const clearCalendarQueryCache = query.invalidate;
  const loadMoreCalendarBucket = query.loadMore;

  // Notes can be written by backend workers while this workspace stays open.
  // Refresh when the user returns to the tab; otherwise stale in-memory query
  // results make a completed diary write look like it never happened.
  let returnRefreshTimer: ReturnType<typeof setTimeout> | null = null;
  const refreshWhenVisible = () => {
    if (typeof document === 'undefined' || document.visibilityState !== 'visible') return;
    if (!isActive()) {
      inactiveCalendarRefreshPending = true;
      return;
    }
    if (returnRefreshTimer !== null) clearTimeout(returnRefreshTimer);
    returnRefreshTimer = setTimeout(() => {
      returnRefreshTimer = null;
      clearCalendarQueryCache();
      void refreshData({ skipCache: true, silent: true });
    }, CALENDAR_REFRESH_DEBOUNCE_MS);
  };
  if (typeof window !== 'undefined' && typeof document !== 'undefined') {
    window.addEventListener('focus', refreshWhenVisible);
    document.addEventListener('visibilitychange', refreshWhenVisible);
    collect(() => {
      window.removeEventListener('focus', refreshWhenVisible);
      document.removeEventListener('visibilitychange', refreshWhenVisible);
      if (returnRefreshTimer !== null) {
        clearTimeout(returnRefreshTimer);
        returnRefreshTimer = null;
      }
    });
  }

  function summaryCards(key: string, notes: NoteNode[], hiddenCount: number, showDays = false) {
    return { key, cards: getSummaryCards(notes, showDays), hiddenCount, loadingMore: querySnapshot().loadingMore.has(key) };
  }

  const summaryGridModel = computed<CalendarSummaryGridProps>(() => {
    const actions = { onOpenNote: openNote, onLoadMore: loadMoreCalendarBucket };
    if (calendarScale() === 'year') {
      const year = currentYear();
      const titleKey = currentYearTitleKey();
      return {
        ...actions, scale: 'year', year, title: getYearTitle(titleKey),
        generatingTitle: generatingYearTitles().has(titleKey),
        displayedCount: yearDisplayedNoteCount(), totalCount: yearVisibleNoteCount(),
        monthLabelWidth: monthLabelWidth(), onSetMonthLabelWidth: calendarView.setWidth,
        months: yearMonthSummaries().map(month => ({
          ...summaryCards(getYearSummaryBucketKey(year, month.monthIndex), month.visibleNotes, month.hiddenCount, true),
          month: month.monthIndex, label: month.monthLabel, memoKey: month.memoKey, memo: getYearMonthMemo(month.memoKey),
          current: month.isCurrentMonth, sparse: month.isSparse,
          workload: showLingnetWorkload() && shouldShowLingnetHours(month.lingnetSeconds)
            ? formatLingnetHours(month.lingnetSeconds) : undefined,
          generating: generatingMonthTitles().has(month.memoKey),
        })),
        onOpenMonth: month => calendarView.openMonth(year, month), onSaveYearTitle: draft => saveYearTitle(titleKey, draft),
        onSaveMonthMemo: saveYearMonthMemo, onRegenerateYearTitle: () => regenerateYearTitle(titleKey),
        onRegenerateMonthTitle: regenerateMonthTitle,
      };
    }
    if (calendarScale() === 'volume') {
      const volume = currentVolume();
      return {
        ...actions, scale: 'volume', id: volume.id, label: volume.label,
        dateRange: `${formatDateFull(volumeStartTs())} - ${formatDateFull(volumeEndTs() - 1)}`,
        years: volumeYearSummaries().map(year => ({
          year: year.year, label: year.yearLabel, period: year.periodLabel, title: year.title,
          fullTitle: getYearTitle(year.titleKey), current: year.isCurrentYear,
          months: year.months.map(month => ({
            ...summaryCards(getVolumeSummaryBucketKey(volume.id, year.year, month.monthIndex), month.visibleNotes, month.hiddenCount),
            month: month.monthIndex, label: month.monthLabel,
          })),
        })),
        onOpenYear: calendarView.openYear, onOpenMonth: calendarView.openMonth,
        onSaveYearTitle: (year, draft) => saveYearTitle(String(year), draft),
      };
    }
    return {
      ...actions, scale: 'era', dateRange: `${formatDateFull(calendarEraStart)} - ${formatDateFull(calendarEraEnd - 1)}`,
      volumes: eraVolumeSummaries().map(volume => ({
        id: volume.id, label: volume.label, labelSegments: formatVolumeLabelSegments(volume.label),
        years: volume.years.map(year => ({
          ...summaryCards(getEraSummaryBucketKey(volume.id, year.year), year.visibleNotes, year.hiddenCount),
          year: year.year, label: year.yearLabel, period: year.periodLabel, title: year.title,
        })),
      })),
      onOpenVolume: id => calendarView.selectVolume(id, 'volume'), onOpenYear: calendarView.openYear,
    };
  });

  observe(cacheOwner, owner => {
    query.changeOwner(owner);
    appliedDataProgram(normalizeNoteProgramChannel(session()?.viewState.dataProgram ?? createIncludeAllProgram()));
    dataProgramDraft(cloneNoteProgramChannel(appliedDataProgram()));
    scheduleCalendarRefresh();
  });
  observe(activeMonthVisibleLimit, () => { if (calendarScale() !== 'month') scheduleCalendarRefresh(); });

  const applyDataProgram = () => {
    appliedDataProgram(normalizeNoteProgramChannel(dataProgramDraft()));
    noteStore.updateTabViewState(source.tabId, { dataProgram: appliedDataProgram() });
    void refreshData({ skipCache: true, silent: true });
  };

  const resetDataProgram = () => {
    dataProgramDraft(createIncludeAllProgram());
    applyDataProgram();
  };

  const resetViewProgram = () => {
    viewProgram(createIncludeAllProgram());
  };

  const handleNoteUpdate = () => {
    clearCalendarQueryCache();
    clearCalendarRenderCaches();
    if (calendarScale() !== 'month') scheduleCalendarRefresh();
  };

  const handleNoteDelete = (noteId: string) => {
    clearCalendarQueryCache();
    clearCalendarRenderCaches();
    if (selection.getNoteId() === noteId) selection.setNoteId('');
  };

  const handleNoteCreate = (note: NoteNode) => {
    clearCalendarQueryCache();
    clearCalendarRenderCaches();
    noteStore.addNoteToTab(source.tabId, note.id);
    selection.setNoteId(noteKey(note.id));
  };

  collect(details.register(source.tabId, {
    ...selection, update: handleNoteUpdate, remove: handleNoteDelete, create: handleNoteCreate,
  }));

  function start() {
    logCalendarPerfSinceStart('mounted');
    ensureNoteTypePaletteLoaded()
      .then(() => {
        clearCalendarRenderCaches();
      })
      .catch(error => {
        console.warn('Failed to load note category palette:', error);
      });
    if (calendarScale() !== 'month') {
      void loadYearMonthMemos();
    }
    if (showLingnetWorkload()) {
      if (isActive()) {
        scheduleLingnetWorkloadRefresh();
      } else {
        inactiveCalendarRefreshPending = true;
      }
    }
    if (isActive()) {
      refreshData({ silent: true });
    } else {
      inactiveCalendarRefreshPending = true;
    }
  }

  collect(() => {
    query.dispose();
    if (scheduledCalendarRefreshTimer !== null) {
      clearTimeout(scheduledCalendarRefreshTimer);
      scheduledCalendarRefreshTimer = null;
    }
    if (scheduledLingnetWorkloadRefreshTimer !== null) {
      clearTimeout(scheduledLingnetWorkloadRefreshTimer);
      scheduledLingnetWorkloadRefreshTimer = null;
    }
  });

  observe(calendarScale, value => {
    if (value !== 'month') void loadYearMonthMemos();
  });
  observe(() => JSON.stringify([calendarScale(), periodStartTs(), periodEndTs()]), scheduleCalendarRefresh);

  observe(() => viewProgram(), (value) => {
    noteStore.updateTabViewState(source.tabId, {
      viewProgram: normalizeNoteProgramChannel(value)
    });
    if (calendarScale() !== 'month') scheduleCalendarRefresh();
  });

  observe(isAuthenticated, (signedIn) => {
    if (!showLingnetWorkload()) return;
    if (!isActive()) {
      inactiveCalendarRefreshPending = true;
      return;
    }
    if (signedIn) {
      scheduleLingnetWorkloadRefresh();
    } else {
      if (scheduledLingnetWorkloadRefreshTimer !== null) {
        clearTimeout(scheduledLingnetWorkloadRefreshTimer);
        scheduledLingnetWorkloadRefreshTimer = null;
      }
      latestLingnetWorkloadRequestId += 1;
      lingnetHistoricalSecondsByDay({});
      lingnetWorkloadError('');
    }
  });

  observe(isActive, (active) => {
    if (!active) {
      if (scheduledLingnetWorkloadRefreshTimer !== null) {
        clearTimeout(scheduledLingnetWorkloadRefreshTimer);
        scheduledLingnetWorkloadRefreshTimer = null;
      }
      return;
    }
    if (inactiveCalendarRefreshPending) {
      inactiveCalendarRefreshPending = false;
      void refreshData({ silent: true });
    } else if (noteStore.getTabNotes(source.tabId).length === 0) {
      void refreshData({ silent: true });
    }
    if (showLingnetWorkload()) {
      scheduleLingnetWorkloadRefresh();
    }
  });

  const calendarToolbarModel = computed<CalendarToolbarProps>(() => ({
    workbench: Boolean(source.workbench),
    scale: calendarScale(),
    year: currentYear(),
    month: monthAnchor().getMonth() + 1,
    volumeId: currentVolume().id,
    volumes: calendarVolumeOptions(),
    help: backendFilterHelp(),
    previousPeriodTitle: prevPeriodTitle(),
    nextPeriodTitle: nextPeriodTitle(),
    limit: {
      value: activeMonthVisibleLimit(),
      label: activeVisibleLimitLabel(),
      title: monthVisibleLimitTitle(),
    },
    workload: {
      text: lingnetWorkloadStatusText(),
      error: lingnetWorkloadError(),
      tone: lingnetWorkloadStatusType(),
    },
    onScaleChange: calendarView.setScale,
    onPeriodChange: calendarView.setPeriod,
    onVolumeChange: calendarView.selectVolume,
    onPreviousPeriod: () => calendarView.shiftPeriod(-1),
    onNextPeriod: () => calendarView.shiftPeriod(1),
    onPreviousYear: () => calendarView.shiftYear(-1),
    onNextYear: () => calendarView.shiftYear(1),
    onToday: calendarView.goToToday,
    onLimitChange: calendarView.setLimit,
    onRetryWorkload: refreshLingnetWorkloadStats,
  }));

  const filterFields = computed(() => {
    void palette();
    return {
      categories: getOrderedNodeTypes().map(({ id, label }) => ({ value: id, label })),
      forms: getOrderedNoteForms().map(({ id, label }) => ({ value: id, label })),
    };
  });
  const setDataDraft = (value: NoteProgramChannel) => { dataProgramDraft(value); };
  const setViewProgram = (value: NoteProgramChannel) => { viewProgram(value); };

  const workspaceModel = computed(() => {
    const workbench = Boolean(source.workbench);
    return {
      toolbar: calendarToolbarModel(),
      grid: calendarScale() === 'month' ? { month: monthGridModel() } : { summary: summaryGridModel() },
      loading: querySnapshot().loading,
      layout: calendarLayout(),
      compact: compactEntries(),
      active: isActive(),
      filters: !workbench || presentation().filterTarget ? {
        target: workbench ? presentation().filterTarget : undefined,
        fields: filterFields(),
        draft: dataProgramDraft(),
        view: viewProgram(),
        help: workbench ? undefined : frontFilterHelp(),
        setDraft: setDataDraft,
        setView: setViewProgram,
        applyDraft: applyDataProgram,
        resetDraft: resetDataProgram,
        resetView: resetViewProgram,
      } : undefined,
      dayActions: {
        allowCreate: allowCreate(),
        importing: lingnetDiaryImporting(),
        setLayout: calendarView.setLayout,
        setCompact: calendarView.setCompact,
        create: createNoteForDay,
        importDiary: importLingnetDiaryForDay,
      },
      setDaySize: setCompactDaySize,
    } satisfies CalendarWorkspaceModel;
  });

  let pendingModel: CalendarWorkspaceModel | undefined;
  collect(effect(() => {
    const first = pendingModel === undefined;
    pendingModel = workspaceModel();
    if (!first) return;
    queueMicrotask(() => {
      const model = pendingModel;
      pendingModel = undefined;
      if (!lifecycleSignal.aborted && model) publish(model);
    });
  }));
  start();
  return {
    update: (next: typeof initial) => presentation(next),
  };
}
