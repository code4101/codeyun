import { migrateNoteProgressPreferences } from '@/features/notes/migrateNoteProgressPreferences';
import type { NoteBodyFormat } from '@/components/rich-text/plateDocument';
import api from '@/api';
import { requestNoteDetail } from '@/features/notes/noteDetailRequest';
import axios from 'axios';
import { restoreNoteResource, subscribeToNoteRestorations } from '@/api/noteTrash';
import { createNoteWorkspaceState, getPresetNoteView, noteWorkspaceOwner, noteWorkspaceStorageKey,
  type NoteWorkspaceState, type TabState } from '@/features/notes/noteWorkspaceTabs';
export type { TabState } from '@/features/notes/noteWorkspaceTabs';
import { NOTE_WEIGHT_DEFAULT } from '@/features/notes/noteWeight';
import { isBootPerfEnabled, markBootPerf } from '@/utils/bootPerf';
import { createEffectiveNoteTypes, type NoteTypeAssignment } from '@/features/notes/nodeConfig';
import { NOTE_FORM_DEFAULT, NOTE_SCENE_DEFAULT } from '@/features/notes/noteSemantics';
import {
  parseNoteProgress,
} from '@/features/notes/noteProgress';

export * from './noteDocAccess';

import {
  isFiniteNumber, normalizeApiTimestamp, normalizeInteger, normalizeNote, normalizeNoteId,
  normalizeNullableApiTimestamp, noteKey, type NoteId, type NoteKey, type NoteNode, type NoteRef,
} from './noteModel'
import { fetchNoteDoc, updateNoteDoc, type NoteDocUpdatePayload } from './noteDocuments'
import { requestCreateNote, requestCreateNoteEdge, type NoteCreateDraft } from './noteWrites'
import { NOTE_SYNC_CHANNEL_NAME, NOTE_SYNC_SOURCE_ID, NOTE_SYNC_STORAGE_KEY, postNoteSyncMessage, subscribeLocalNoteSync, type NoteSyncMessage } from '@/features/notes/noteSync'
export { normalizeNote, noteKey, type NoteId, type NoteKey, type NoteNode, type NoteRef } from './noteModel'
export { fetchNoteDoc, updateNoteDoc, type NoteDocUpdatePayload } from './noteDocuments'

export interface NoteEdge {
  id: string;
  source_id: NoteId;
  target_id: NoteId;
  source_handle?: string;
  target_handle?: string;
  label?: string;
  created_at: number;
}

export interface NoteQueryParams {
  created_start?: number;
  created_end?: number;
  updated_start?: number;
  updated_end?: number;
  limit?: number;
}

export interface NoteFilterRule {
  field: string;
  op: 'eq' | 'neq' | 'in' | 'not_in' | 'contains' | 'not_contains' | 'regex_search' | 'gte' | 'lte' | 'between';
  value?: any;
  values?: any[];
}

export interface NoteQueryRequest {
  scope?: {
    mode: 'all' | 'planetary' | 'satellite';
    seed_note_id?: NoteRef;
  };
  rules?: NoteFilterRule[];
  order_by?: string;
  order_desc?: boolean;
  skip?: number;
  limit?: number;
  include_edges?: boolean;
}

export interface NoteQueryResponse {
  nodes: NoteNode[];
  edges: NoteEdge[];
  total_nodes: number;
  total_edges: number;
}

export type NoteProgramMatcherKind = 'all' | 'none' | 'id' | 'field' | 'title_contains' | 'full_text_contains' | 'seed' | 'depth' | 'relative_month_window';
export type NoteProgramRuleAction = 'include' | 'exclude' | 'filter';

export type NoteTimePointExprKind = 'absolute' | 'relative';
export type NoteTimePointUnit = 'day' | 'week' | 'month' | 'year';
export type NoteTimePointBoundary = 'start' | 'end';

export interface NoteTimePointExpr {
  kind: NoteTimePointExprKind;
  value?: number | null;
  unit?: NoteTimePointUnit;
  offset?: number;
  boundary?: NoteTimePointBoundary;
}

export interface NoteProgramMatcher {
  kind: NoteProgramMatcherKind;
  ids?: NoteRef[];
  field?: string | null;
  op?: 'eq' | 'neq' | 'in' | 'not_in' | 'contains' | 'not_contains' | 'regex_search' | 'gte' | 'lte' | 'between' | null;
  value?: any;
  values?: any[];
  ignore_case?: boolean;
  min_depth?: number;
  max_depth?: number | null;
  start_month_offset?: number;
  end_month_offset?: number;
  time_value?: NoteTimePointExpr | null;
  time_values?: NoteTimePointExpr[];
}

export interface NoteProgramRule {
  action: NoteProgramRuleAction;
  matcher: NoteProgramMatcher;
  enabled?: boolean;
}

export interface NoteProgramChannel {
  default: boolean;
  rules: NoteProgramRule[];
}

export interface NoteProgramRequest {
  executor?: {
    kind: 'scan' | 'component';
    seed_ids?: NoteRef[];
    mode?: 'planetary' | 'satellite';
    max_depth?: number | null;
  };
  program?: {
    select: NoteProgramChannel;
    expand: NoteProgramChannel;
  };
  result?: {
    include_edges?: boolean;
    include_custom_fields?: boolean;
    order_by?: string;
    order_desc?: boolean;
    skip?: number;
    limit?: number;
  };
}

export interface NoteProgramResponse {
  nodes: NoteNode[];
  edges: NoteEdge[];
  total_nodes: number;
  total_edges: number;
}

export type NoteCalendarSummaryBucketMode = 'year' | 'volume' | 'era';

export interface NoteCalendarSummaryBucketRequest {
  exclude_ids?: Array<number | string>;
  key: string;
  start_at: number;
  end_at: number;
  mode?: NoteCalendarSummaryBucketMode;
  limit?: number;
}

export interface NoteCalendarSummaryRequest {
  min_weight?: number;
  query: NoteProgramRequest;
  buckets: NoteCalendarSummaryBucketRequest[];
  include_flat_nodes?: boolean;
  compact?: boolean;
}

export interface NoteCalendarSummaryBucketResponse {
  key: string;
  total_nodes: number;
  nodes: NoteNode[];
}

export interface NoteCalendarSummaryResponse {
  buckets: NoteCalendarSummaryBucketResponse[];
  nodes: NoteNode[];
  total_nodes: number;
}

const collectCalendarSummaryNodes = (data: NoteCalendarSummaryResponse): NoteNode[] => {
  const deduped = new Map<string, NoteNode>();
  for (const bucket of data.buckets || []) {
    for (const note of bucket.nodes || []) {
      deduped.set(String(note.id), note);
    }
  }
  if (deduped.size > 0) {
    return Array.from(deduped.values());
  }
  return data.nodes || [];
};

/** 独立日历预览，不将精简属性合入完整笔记/正文缓存。 */
export async function fetchNoteCalendarSummary(request: NoteCalendarSummaryRequest, signal?: AbortSignal): Promise<NoteCalendarSummaryResponse> {
  const data = (await api.post('/notes/query-program/calendar-summary', request, { signal })).data as NoteCalendarSummaryResponse;
  return { ...data, nodes: (data.nodes || []).map(normalizeNote),
    buckets: (data.buckets || []).map(bucket => ({ ...bucket, nodes: (bucket.nodes || []).map(normalizeNote) })) };

}

export interface NoteBatchUpdateRequest {
  ids: NoteRef[];
  patch: {
    private_level?: number;
    weight?: number;
    weight_delta?: number;
    note_categories?: NoteTypeAssignment[];
    primary_category?: string;
    note_form?: string;
    completion_progress_expr?: string | null;
  };
}

export interface NoteBatchUpdateResponse {
  updated_count: number;
  notes: NoteNode[];
}

export interface CodexDiaryImportRunRequest {
  date: string;
  entry_ids?: string[];
  confirm_duplicate?: boolean;
}

export interface CodexDiaryImportRunResponse {
  id: string;
  date: string;
  timezone: string;
  scope_key: string;
  entry_ids: string[];
  entry_snapshot: Array<Record<string, any>>;
  confirm_duplicate: boolean;
  status: 'pending' | 'running' | 'completed' | 'failed' | string;
  stage: string;
  stage_label: string;
  source_thread_count: number;
  source_turn_count: number;
  source_user_message_count: number;
  source_assistant_message_count: number;
  created_note_count: number;
  created_note_ids: NoteId[];
  duplicate_note_ids: NoteId[];
  error_message?: string | null;
  result?: Record<string, any> | null;
  created_notes: NoteNode[];
  heartbeat_at?: number | null;
  created_at: number;
  finished_at?: number | null;
  updated_at: number;
}

export interface NoteScopeState {
  titleKeyword: string;
  primaryCategory: string;
  progressState: string;
  startRange: number[];
  updatedRange: number[];
}

type NoteScopeStateInput = Partial<NoteScopeState> & {
  nodeType?: string;
};

export interface TabSession {
  tabId: string;
  noteIds: string[];
  edgeIds: string[];
  loading: boolean;
  requestVersion: number;
  dataVersion: number;
  noteDataVersion: number;
  edgeDataVersion: number;
  lastLoadedAt?: number;
  lastQuery?: NoteQueryRequest | NoteProgramRequest | null;
  viewState: Record<string, any>;
}

const NOTE_SUMMARY_CACHE_LIMIT = 4000;
const NOTE_DETAIL_CACHE_LIMIT = 64;
const EDGE_CACHE_LIMIT = 12000;
const NOTE_TAB_VIEW_STATE_STORAGE_KEY = 'codeyun.notes.tab-view-state';
const NOTE_TAB_VIEW_STATE_STORAGE_VERSION = 3;
const NOTE_TAB_VIEW_STATE_LEGACY_KEYS = [
  'codeyun.notes.tab-view-state.v1',
  'codeyun.notes.tab-view-state.v2'
];
const dedupeIds = (ids: string[]) => Array.from(new Set(ids));
const areStringArraysEqual = (left: string[], right: string[]) => (
  left.length === right.length && left.every((item, index) => item === right[index])
);

const normalizeNoteKey = (value: NoteRef | null | undefined): NoteKey => noteKey(value);

const normalizeEdge = (raw: any): NoteEdge => ({
  ...raw,
  id: String(raw.id),
  source_id: normalizeNoteId(raw.source_id),
  target_id: normalizeNoteId(raw.target_id),
  created_at: normalizeApiTimestamp(raw.created_at)
});

const normalizeCodexDiaryImportRun = (raw: any): CodexDiaryImportRunResponse => ({
  ...raw,
  id: String(raw.id),
  entry_ids: Array.isArray(raw.entry_ids) ? raw.entry_ids.map((id: any) => String(id)) : [],
  entry_snapshot: Array.isArray(raw.entry_snapshot) ? raw.entry_snapshot : [],
  created_note_ids: Array.isArray(raw.created_note_ids) ? raw.created_note_ids.map((id: any) => normalizeNoteId(id)).filter(Boolean) : [],
  duplicate_note_ids: Array.isArray(raw.duplicate_note_ids) ? raw.duplicate_note_ids.map((id: any) => normalizeNoteId(id)).filter(Boolean) : [],
  created_notes: Array.isArray(raw.created_notes) ? raw.created_notes.map((note: any) => normalizeNote(note)) : [],
  created_at: normalizeApiTimestamp(raw.created_at),
  updated_at: normalizeApiTimestamp(raw.updated_at),
  finished_at: normalizeNullableApiTimestamp(raw.finished_at),
  heartbeat_at: normalizeNullableApiTimestamp(raw.heartbeat_at)
});

const CODEX_DIARY_IMPORT_REQUEST_TIMEOUT_MS = 60_000;

export const startCodexDiaryImportRun = async (
  payload: CodexDiaryImportRunRequest
): Promise<CodexDiaryImportRunResponse> => {
  const response = await api.post('/notes/diary/import-runs', { ...payload, source_kind: 'lingnet', replace_existing: true }, {
    timeout: CODEX_DIARY_IMPORT_REQUEST_TIMEOUT_MS,
  });
  return normalizeCodexDiaryImportRun(response.data);
};

export const fetchCodexDiaryImportRun = async (
  runId: string
): Promise<CodexDiaryImportRunResponse> => {
  const response = await api.get(`/notes/diary/import-runs/${runId}`, {
    timeout: CODEX_DIARY_IMPORT_REQUEST_TIMEOUT_MS,
  });
  return normalizeCodexDiaryImportRun(response.data);
};

export interface CodexWeeklyQuotaSnapshot {
  date: string;
  remaining_percent: number;
  observed_at: string;
  reset_at?: string;
  source_url?: string;
}

export const fetchCodexWeeklyQuotaSnapshots = async (): Promise<CodexWeeklyQuotaSnapshot[]> => {
  const response = await api.get<{ snapshots?: CodexWeeklyQuotaSnapshot[] }>('/notes/codex-weekly-quota');
  return Array.isArray(response.data?.snapshots) ? response.data.snapshots : [];
};

export interface CalendarYearMonthMemosResponse {
  memos: Record<string, string>;
  year_titles: Record<string, string>;
  updated_at?: number | null;
}

const normalizeCalendarYearMonthMemos = (value: unknown): Record<string, string> => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>)
      .filter((entry): entry is [string, string] => /^\d{4}-\d{2}$/.test(entry[0]) && typeof entry[1] === 'string')
      .map(([key, text]) => [key, text.trim()])
      .filter(([, text]) => text)
  );
};

const normalizeCalendarYearTitles = (value: unknown): Record<string, string> => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>)
      .filter((entry): entry is [string, string] => /^\d{4}$/.test(entry[0]) && typeof entry[1] === 'string')
      .map(([key, text]) => [key, text.trim()])
      .filter(([, text]) => text)
  );
};

const normalizeCalendarYearMonthMemosResponse = (raw: any): CalendarYearMonthMemosResponse => ({
  memos: normalizeCalendarYearMonthMemos(raw?.memos),
  year_titles: normalizeCalendarYearTitles(raw?.year_titles),
  updated_at: normalizeNullableApiTimestamp(raw?.updated_at)
});

export async function fetchLingnetWorkload(): Promise<{
  day_seconds: Record<string, number>;
  codex_history_days?: string[];
  lingnet_available?: boolean;
}> {
  return (await api.get('/notes/calendar/workload')).data;
}

interface CalendarTitleResult { period: string; title: string; memos: Record<string, string>; year_titles: Record<string, string> }
async function regenerateCalendarTitle(kind: 'months' | 'years', period: string): Promise<CalendarTitleResult> {
  const response = await api.post(`/notes/calendar/${kind}/${encodeURIComponent(period)}/regenerate-title`, {});
  const id = response.data.id;
  if (!id) throw new Error('生成任务未能创建');
  // AI 在后台执行，HTTP 只提交与查询，避免穿透/代理的长连接超时。
  for (;;) {
    const { data } = await api.get(`/local-jobs/runs/${id}`);
    if (data.status === 'succeeded') return data.result;
    if (['failed', 'cancelled', 'interrupted'].includes(data.status)) throw new Error(data.error || data.message || '标题生成中断');
    await new Promise(resolve => setTimeout(resolve, 2000));
  }
}
export const regenerateCalendarMonthTitle = (month: string) => regenerateCalendarTitle('months', month);
export const regenerateCalendarYearTitle = (year: string) => regenerateCalendarTitle('years', year);

export const fetchCalendarYearMonthMemos = async (): Promise<CalendarYearMonthMemosResponse> => {
  const response = await api.get('/notes/calendar/year-month-memos');
  return normalizeCalendarYearMonthMemosResponse(response.data);
};

export const saveCalendarYearMonthMemos = async (
  memos: Record<string, string>,
  yearTitles?: Record<string, string>
): Promise<CalendarYearMonthMemosResponse> => {
  const response = await api.put('/notes/calendar/year-month-memos', {
    memos: normalizeCalendarYearMonthMemos(memos),
    ...(yearTitles ? { year_titles: normalizeCalendarYearTitles(yearTitles) } : {})
  });
  return normalizeCalendarYearMonthMemosResponse(response.data);
};

const patchNoteDetails = (detailMap: Record<string, NoteNode>, incomingNotes: NoteNode[]) => {
  incomingNotes.forEach(note => {
    const key = normalizeNoteKey(note.id);
    if (!detailMap[key]) return;
    const existing = detailMap[key];
    detailMap[key] = {
      ...existing,
      ...note,
      inherited_fields: note.inherited_fields ?? existing.inherited_fields
    };
  });
};

const stripNoteDetail = (note: NoteNode): NoteNode => {
  const { content, history, inherited_fields, ...summary } = note;
  return summary;
};

const areNoteSummaryValuesEqual = (left: unknown, right: unknown): boolean => {
  if (left === right) return true;
  if (Array.isArray(left) || Array.isArray(right) || (left && typeof left === 'object') || (right && typeof right === 'object')) {
    return JSON.stringify(left ?? null) === JSON.stringify(right ?? null);
  }
  return false;
};

const areNoteSummariesEqual = (left: NoteNode | undefined, right: NoteNode): boolean => {
  if (!left) return false;
  return Object.entries(right).every(([key, value]) => (
    areNoteSummaryValuesEqual(left[key as keyof NoteNode], value)
  ));
};

const areNoteEdgesEqual = (left: NoteEdge | undefined, right: NoteEdge): boolean => {
  if (!left) return false;
  return left.id === right.id
    && left.source_id === right.source_id
    && left.target_id === right.target_id
    && left.source_handle === right.source_handle
    && left.target_handle === right.target_handle
    && left.label === right.label
    && left.created_at === right.created_at;
};

const cloneViewState = (value: Record<string, any>) => JSON.parse(JSON.stringify(value));
const canUseLocalStorage = () => typeof window !== 'undefined' && typeof window.localStorage !== 'undefined';

const toApiTimestamp = (value: number) => value / 1000;

const normalizeRangeInput = (value: unknown): number[] => {
  if (!Array.isArray(value)) return [];

  const numbers = value
    .map(item => {
      if (typeof item === 'string') return Number(item);
      if (item instanceof Date) return item.getTime();
      return item;
    })
    .filter(isFiniteNumber);

  if (numbers.length < 2) return [];
  const [start, end] = numbers;
  return start <= end ? [start, end] : [end, start];
};

const appendRangeRules = (rules: NoteFilterRule[], field: 'start_at' | 'updated_at', range: number[]) => {
  const normalized = normalizeRangeInput(range);
  if (normalized.length !== 2) return;

  rules.push({
    field,
    op: 'between',
    values: normalized.map(toApiTimestamp)
  });
};

const normalizeProgramIds = (value: unknown): string[] => {
  if (!Array.isArray(value)) return [];
  return value
    .map(item => String(item ?? '').trim())
    .filter(Boolean);
};

export const createNoteProgramMatcher = (kind: NoteProgramMatcherKind = 'all'): NoteProgramMatcher => ({
  kind,
  ids: [],
  field: kind === 'field' ? 'progress_state' : kind === 'relative_month_window' ? 'start_at' : null,
  op: kind === 'field' ? 'eq' : kind === 'relative_month_window' ? 'between' : null,
  value: kind === 'title_contains' || kind === 'full_text_contains' ? '' : undefined,
  values: [],
  ignore_case: true,
  min_depth: 0,
  max_depth: null,
  start_month_offset: kind === 'relative_month_window' ? -1 : 0,
  end_month_offset: kind === 'relative_month_window' ? 1 : 0,
  time_value: null,
  time_values: []
});

export const createAbsoluteTimePoint = (value?: number | null): NoteTimePointExpr => ({
  kind: 'absolute',
  value: isFiniteNumber(value) ? value : null
});

export const createRelativeTimePoint = (
  unit: NoteTimePointUnit = 'month',
  offset: number = 0,
  boundary: NoteTimePointBoundary = 'start'
): NoteTimePointExpr => ({
  kind: 'relative',
  unit,
  offset,
  boundary
});

export const normalizeNoteTimePointExpr = (value?: Partial<NoteTimePointExpr> | null): NoteTimePointExpr => {
  const kind = value?.kind === 'relative' ? 'relative' : 'absolute';
  let numericValue: number | null = null;
  if (kind === 'absolute') {
    if (isFiniteNumber(value?.value)) {
      numericValue = Number(value?.value);
    } else if (typeof value?.value === 'string') {
      const parsed = Number(value.value);
      numericValue = Number.isFinite(parsed) ? parsed : null;
    }
  }

  return {
    kind,
    value: numericValue,
    unit: value?.unit === 'day' || value?.unit === 'week' || value?.unit === 'month' || value?.unit === 'year' ? value.unit : 'month',
    offset: isFiniteNumber(value?.offset) ? Number(value?.offset) : 0,
    boundary: value?.boundary === 'end' ? 'end' : 'start'
  };
};

const normalizeNoteTimePointExprForApi = (value?: Partial<NoteTimePointExpr> | null): NoteTimePointExpr => {
  const normalized = normalizeNoteTimePointExpr(value);
  if (normalized.kind !== 'absolute') return normalized;

  const numericValue = typeof normalized.value === 'string' ? Number(normalized.value) : normalized.value;
  return {
    ...normalized,
    value: isFiniteNumber(numericValue) ? toApiTimestamp(Number(numericValue)) : null
  };
};

export const normalizeNoteProgramMatcher = (value?: Partial<NoteProgramMatcher> | null): NoteProgramMatcher & {
  time_values: NoteTimePointExpr[];
} => {
  const kind = value?.kind ?? 'all';
  const base = createNoteProgramMatcher(kind);
  const normalized = {
    ...base,
    ...value,
    kind,
    ids: normalizeProgramIds(value?.ids ?? base.ids),
    field: typeof value?.field === 'string' ? value.field : base.field,
    op: value?.op ?? base.op,
    values: Array.isArray(value?.values) ? [...value!.values] : [...(base.values ?? [])],
    ignore_case: typeof value?.ignore_case === 'boolean' ? value.ignore_case : base.ignore_case,
    min_depth: isFiniteNumber(value?.min_depth) ? Number(value?.min_depth) : base.min_depth,
    max_depth: isFiniteNumber(value?.max_depth) ? Number(value?.max_depth) : base.max_depth,
    start_month_offset: isFiniteNumber(value?.start_month_offset) ? Number(value?.start_month_offset) : base.start_month_offset,
    end_month_offset: isFiniteNumber(value?.end_month_offset) ? Number(value?.end_month_offset) : base.end_month_offset,
    time_value: value?.time_value ? normalizeNoteTimePointExpr(value.time_value) : null,
    time_values: Array.isArray(value?.time_values) ? value.time_values.map(item => normalizeNoteTimePointExpr(item)) : []
  } satisfies NoteProgramMatcher;

  if (normalized.kind === 'title_contains') {
    return {
      ...normalized,
      kind: 'field',
      field: 'title',
      op: 'contains',
      value: typeof normalized.value === 'string' ? normalized.value : '',
      values: [],
      time_value: null,
      time_values: []
    };
  }

  if (normalized.kind === 'relative_month_window') {
    return {
      ...normalized,
      kind: 'field',
      field: normalized.field === 'updated_at' ? 'updated_at' : 'start_at',
      op: 'between',
      time_value: null,
      time_values: [
        createRelativeTimePoint('month', normalized.start_month_offset ?? -1, 'start'),
        createRelativeTimePoint('month', normalized.end_month_offset ?? 1, 'end')
      ],
      value: undefined,
      values: []
    };
  }

  return normalized;
};

export const createNoteProgramRule = (
  action: NoteProgramRuleAction = 'include',
  kind: NoteProgramMatcherKind = 'all'
): NoteProgramRule => ({
  action,
  matcher: createNoteProgramMatcher(kind)
});

export const normalizeNoteProgramRule = (value?: Partial<NoteProgramRule> | null): NoteProgramRule => ({
  action: value?.action === 'exclude' || value?.action === 'filter' ? value.action : 'include',
  matcher: normalizeNoteProgramMatcher(value?.matcher),
  ...(value?.enabled === false ? { enabled: false } : {}),
});

export const getEnabledNoteProgramRules = (channel: NoteProgramChannel) =>
  channel.rules.filter(rule => rule.enabled !== false);

export const createEmptyNoteProgramChannel = (defaultDecision: boolean = false): NoteProgramChannel => ({
  default: defaultDecision,
  rules: []
});

export const normalizeNoteProgramChannel = (value?: Partial<NoteProgramChannel> | null): NoteProgramChannel => ({
  default: typeof value?.default === 'boolean' ? value.default : false,
  rules: Array.isArray(value?.rules) ? value.rules.map(rule => normalizeNoteProgramRule(rule)) : []
});

export const cloneNoteProgramChannel = (value?: Partial<NoteProgramChannel> | null): NoteProgramChannel =>
  JSON.parse(JSON.stringify(normalizeNoteProgramChannel(value)));

export const createDefaultRecentMonthProgram = (
  field: 'start_at' | 'updated_at' = 'start_at'
): NoteProgramChannel => {
  return {
    default: false,
    rules: [
      {
        action: 'include',
        matcher: {
          kind: 'field',
          field,
          op: 'between',
          time_values: [
            createRelativeTimePoint('month', -1, 'start'),
            createRelativeTimePoint('month', 1, 'end')
          ]
        }
      }
    ]
  };
};

export const createFixedRangeProgram = (
  start: number,
  end: number,
  field: 'start_at' | 'updated_at' = 'start_at'
): NoteProgramChannel => {
  const normalizedStart = Math.min(start, end);
  const normalizedEnd = Math.max(start, end);

  return {
    default: false,
    rules: [
      {
        action: 'include',
        matcher: {
          kind: 'field',
          field,
          op: 'between',
          time_values: [
            createAbsoluteTimePoint(normalizedStart),
            createAbsoluteTimePoint(normalizedEnd)
          ]
        }
      }
    ]
  };
};

export const createFixedMonthProgram = (
  anchor: Date | number,
  field: 'start_at' | 'updated_at' = 'start_at'
): NoteProgramChannel => {
  const date = anchor instanceof Date ? anchor : new Date(anchor);
  const start = new Date(date.getFullYear(), date.getMonth(), 1).getTime();
  const end = new Date(date.getFullYear(), date.getMonth() + 1, 1).getTime() - 1;
  return createFixedRangeProgram(start, end, field);
};

const normalizeMatcherForApi = (matcher: NoteProgramMatcher): NoteProgramMatcher => {
  const normalized = normalizeNoteProgramMatcher(matcher);

  if (normalized.kind === 'field') {
    const field = normalized.field ?? '';
    const isTimeField = field === 'start_at' || field === 'updated_at';

    if (isTimeField && normalized.time_value) {
      normalized.time_value = normalizeNoteTimePointExprForApi(normalized.time_value);
      normalized.time_values = [];
      normalized.value = undefined;
      normalized.values = [];
      return normalized;
    }

    if (isTimeField && normalized.time_values && normalized.time_values.length > 0) {
      normalized.time_values = normalized.time_values.map(item => normalizeNoteTimePointExprForApi(item));
      normalized.time_value = null;
      normalized.value = undefined;
      normalized.values = [];
      return normalized;
    }

    if (normalized.op === 'between') {
      const range = normalizeRangeInput(normalized.values);
      normalized.values = isTimeField ? range.map(toApiTimestamp) : range;
      normalized.value = undefined;
    } else if (isTimeField) {
      const numericValue = typeof normalized.value === 'string' ? Number(normalized.value) : normalized.value;
      if (isFiniteNumber(numericValue)) {
        normalized.value = toApiTimestamp(numericValue);
      }
      normalized.values = [];
    }
  }

  if (normalized.kind === 'id') {
    normalized.ids = normalizeProgramIds(normalized.ids);
  }

  return normalized;
};

const shiftMonth = (year: number, month: number, offset: number): [number, number] => {
  const monthIndex = (year * 12 + (month - 1)) + offset;
  const shiftedYear = Math.floor(monthIndex / 12);
  const shiftedMonthIndex = ((monthIndex % 12) + 12) % 12;
  return [shiftedYear, shiftedMonthIndex + 1];
};

const resolveRelativeTimePoint = (
  unit: NoteTimePointUnit,
  offset: number,
  boundary: NoteTimePointBoundary,
  baseDate: Date = new Date()
): number => {
  if (unit === 'year') {
    const targetYear = baseDate.getFullYear() + offset;
    const startAt = new Date(targetYear, 0, 1, 0, 0, 0, 0).getTime();
    const endAt = new Date(targetYear + 1, 0, 1, 0, 0, 0, 0).getTime() - 1;
    return boundary === 'start' ? startAt : endAt;
  }

  if (unit === 'month') {
    const [startYear, startMonth] = shiftMonth(baseDate.getFullYear(), baseDate.getMonth() + 1, offset);
    const [endYear, endMonth] = shiftMonth(baseDate.getFullYear(), baseDate.getMonth() + 1, offset + 1);
    const startAt = new Date(startYear, startMonth - 1, 1, 0, 0, 0, 0).getTime();
    const endAt = new Date(endYear, endMonth - 1, 1, 0, 0, 0, 0).getTime() - 1;
    return boundary === 'start' ? startAt : endAt;
  }

  if (unit === 'week') {
    const weekStart = new Date(baseDate.getFullYear(), baseDate.getMonth(), baseDate.getDate(), 0, 0, 0, 0);
    const weekday = weekStart.getDay();
    const mondayOffset = weekday === 0 ? -6 : 1 - weekday;
    weekStart.setDate(weekStart.getDate() + mondayOffset + offset * 7);
    const weekEnd = new Date(weekStart.getTime());
    weekEnd.setDate(weekEnd.getDate() + 7);
    weekEnd.setMilliseconds(weekEnd.getMilliseconds() - 1);
    return boundary === 'start' ? weekStart.getTime() : weekEnd.getTime();
  }

  const dayStart = new Date(baseDate.getFullYear(), baseDate.getMonth(), baseDate.getDate(), 0, 0, 0, 0);
  dayStart.setDate(dayStart.getDate() + offset);
  const dayEnd = new Date(dayStart.getTime());
  dayEnd.setDate(dayEnd.getDate() + 1);
  dayEnd.setMilliseconds(dayEnd.getMilliseconds() - 1);
  return boundary === 'start' ? dayStart.getTime() : dayEnd.getTime();
};

const resolveNoteTimePointExpr = (expr?: Partial<NoteTimePointExpr> | null): number | null => {
  const normalized = normalizeNoteTimePointExpr(expr);
  if (normalized.kind === 'absolute') {
    return isFiniteNumber(normalized.value) ? Number(normalized.value) : null;
  }
  return resolveRelativeTimePoint(
    normalized.unit || 'month',
    normalized.offset || 0,
    normalized.boundary || 'start'
  );
};

const getNoteMatcherValue = (note: NoteNode, field: string) => {
  if (field === 'progress_state') {
    const progress = parseNoteProgress(note.completion_progress_expr);
    return progress.discarded ? 'discarded' : progress.kind;
  }
  if (field.startsWith('custom_fields.')) {
    const key = field.split('.', 2)[1];
    const customFields = note.custom_fields || [];
    if (Array.isArray(customFields)) {
      for (const item of customFields) {
        if (Array.isArray(item) && item.length >= 3 && item[0] === key) {
          return item[2];
        }
      }
    }
    return null;
  }

  return (note as any)[field];
};

const htmlToPlainText = (value: unknown): string => String(value ?? '')
  .replace(/<\s*\/?\s*(br|p|div|li|tr|h[1-6])\b[^>]*>/gi, '\n')
  .replace(/<[^>]+>/g, ' ')
  .replace(/&nbsp;/g, ' ')
  .replace(/\s+/g, ' ')
  .trim();

const isSystemCustomFieldKey = (key: unknown): boolean => typeof key === 'string' && key.startsWith('__');

const appendFullTextPart = (parts: string[], value: unknown) => {
  if (value === undefined || value === null) return;
  if (Array.isArray(value)) {
    value.forEach(item => appendFullTextPart(parts, item));
    return;
  }
  if (typeof value === 'object') {
    Object.entries(value as Record<string, unknown>).forEach(([key, item]) => {
      appendFullTextPart(parts, key);
      appendFullTextPart(parts, item);
    });
    return;
  }

  const text = htmlToPlainText(value);
  if (text) parts.push(text);
};

const appendCustomFieldText = (parts: string[], key: unknown, value: unknown) => {
  if (isSystemCustomFieldKey(key)) return;
  appendFullTextPart(parts, key);
  appendFullTextPart(parts, value);
};

const getCustomFieldsFullTextParts = (customFields: unknown): string[] => {
  const parts: string[] = [];
  if (Array.isArray(customFields)) {
    customFields.forEach(item => {
      if (Array.isArray(item) && item.length >= 3) {
        appendCustomFieldText(parts, item[0], item[2]);
      } else if (item && typeof item === 'object' && 'key' in item) {
        const row = item as { key?: unknown; value?: unknown };
        appendCustomFieldText(parts, row.key, row.value);
      }
    });
    return parts;
  }

  if (customFields && typeof customFields === 'object') {
    Object.entries(customFields as Record<string, unknown>).forEach(([key, value]) => {
      appendCustomFieldText(parts, key, value);
    });
  }
  return parts;
};

const getNoteFullText = (note: NoteNode): string => [
  note.title || '',
  htmlToPlainText(note.content || ''),
  ...getCustomFieldsFullTextParts(note.custom_fields)
].filter(Boolean).join('\n');

const compareProgramValue = (
  fieldValue: any,
  op: NonNullable<NoteProgramMatcher['op']>,
  value?: any,
  values: any[] = []
) => {
  if (op === 'eq') return fieldValue === value;
  if (op === 'neq') return fieldValue !== value;
  if (op === 'in') return values.includes(fieldValue);
  if (op === 'not_in') return !values.includes(fieldValue);
  if (op === 'contains') {
    if (fieldValue === undefined || fieldValue === null) return false;
    return String(fieldValue).toLowerCase().includes(String(value ?? '').toLowerCase());
  }
  if (op === 'not_contains') {
    if (fieldValue === undefined || fieldValue === null) return true;
    return !String(fieldValue).toLowerCase().includes(String(value ?? '').toLowerCase());
  }
  if (op === 'regex_search') {
    if (fieldValue === undefined || fieldValue === null) return false;
    try {
      return new RegExp(String(value ?? '')).test(String(fieldValue));
    } catch {
      return false;
    }
  }
  if (op === 'gte') return fieldValue !== undefined && fieldValue !== null && fieldValue >= value;
  if (op === 'lte') return fieldValue !== undefined && fieldValue !== null && fieldValue <= value;
  if (op === 'between') {
    if (!Array.isArray(values) || values.length < 2 || fieldValue === undefined || fieldValue === null) return false;
    const [start, end] = values;
    return start <= fieldValue && fieldValue <= end;
  }
  return false;
};

export const matchNoteProgramMatcherLocally = (
  note: NoteNode,
  matcher: NoteProgramMatcher
): boolean => {
  const normalized = normalizeNoteProgramMatcher(matcher);

  if (normalized.kind === 'all') return true;
  if (normalized.kind === 'none') return false;
  if (normalized.kind === 'id') return normalizeProgramIds(normalized.ids).includes(noteKey(note.id));
  if (normalized.kind === 'field') {
    const field = normalized.field ?? '';
    const fieldValue = getNoteMatcherValue(note, field);
    const isTimeField = field === 'start_at' || field === 'updated_at';
    if (isTimeField && normalized.time_value) {
      return compareProgramValue(fieldValue, normalized.op || 'eq', resolveNoteTimePointExpr(normalized.time_value));
    }
    if (isTimeField && normalized.time_values.length > 0) {
      const resolved = normalized.time_values
        .map(item => resolveNoteTimePointExpr(item))
        .filter((item): item is number => isFiniteNumber(item));
      return compareProgramValue(fieldValue, normalized.op || 'between', undefined, resolved);
    }
    return compareProgramValue(fieldValue, normalized.op || 'eq', normalized.value, Array.isArray(normalized.values) ? normalized.values : []);
  }

  if (normalized.kind === 'full_text_contains') {
    const keyword = String(normalized.value ?? '').toLowerCase();
    const fullText = getNoteFullText(note).toLowerCase();
    return fullText.includes(keyword);
  }

  return false;
};

export const applyNoteProgramChannelLocally = (
  notes: NoteNode[],
  channel?: Partial<NoteProgramChannel> | null
): NoteNode[] => {
  const normalizedChannel = normalizeNoteProgramChannel(channel);
  const rules = getEnabledNoteProgramRules(normalizedChannel);

  return notes.filter(note => {
    let decision = normalizedChannel.default;

    for (const rule of rules) {
      const matched = matchNoteProgramMatcherLocally(note, rule.matcher);
      if (rule.action === 'include') {
        if (!decision && matched) decision = true;
      } else if (rule.action === 'filter') {
        if (decision && !matched) decision = false;
      } else if (decision && matched) {
        decision = false;
      }
    }

    return decision;
  });
};

export const noteProgramChannelNeedsCustomFieldsLocally = (
  channel?: Partial<NoteProgramChannel> | null
): boolean => {
  const normalizedChannel = normalizeNoteProgramChannel(channel);
  return getEnabledNoteProgramRules(normalizedChannel).some(rule => {
    const matcher = normalizeNoteProgramMatcher(rule.matcher);
    if (matcher.kind === 'full_text_contains') return true;
    return matcher.kind === 'field' && typeof matcher.field === 'string' && matcher.field.startsWith('custom_fields.');
  });
};

export const createIncludeAllProgram = (): NoteProgramChannel => ({
  default: false,
  rules: [
    createNoteProgramRule('include', 'all')
  ]
});

export const buildScanNoteProgramRequest = (
  channel: NoteProgramChannel,
  overrides: Partial<NonNullable<NoteProgramRequest['result']>> = {}
): NoteProgramRequest => ({
  executor: {
    kind: 'scan'
  },
  program: {
    select: {
      default: normalizeNoteProgramChannel(channel).default,
      rules: getEnabledNoteProgramRules(normalizeNoteProgramChannel(channel)).map(rule => ({
        action: rule.action,
        matcher: normalizeMatcherForApi(rule.matcher)
      }))
    },
    expand: createEmptyNoteProgramChannel(false)
  },
  result: {
    include_edges: false,
    order_by: 'updated_at',
    order_desc: true,
    skip: 0,
    limit: 1000,
    ...overrides
  }
});

export const areNoteRequestsEquivalent = (
  left: NoteQueryRequest | NoteProgramRequest | null | undefined,
  right: NoteQueryRequest | NoteProgramRequest | null | undefined
) => {
  if (!left || !right) return false;
  return JSON.stringify(left) === JSON.stringify(right);
};

export const createEmptyNoteScopeState = (): NoteScopeState => ({
  titleKeyword: '',
  primaryCategory: '',
  progressState: '',
  startRange: [],
  updatedRange: []
});

export const normalizeNoteScopeState = (value?: NoteScopeStateInput | null): NoteScopeState => ({
  titleKeyword: typeof value?.titleKeyword === 'string' ? value.titleKeyword : '',
  primaryCategory: typeof value?.primaryCategory === 'string'
    ? value.primaryCategory
    : typeof value?.nodeType === 'string'
      ? value.nodeType
      : '',
  progressState: typeof value?.progressState === 'string' ? value.progressState : '',
  startRange: normalizeRangeInput(value?.startRange),
  updatedRange: normalizeRangeInput(value?.updatedRange)
});

export const buildNoteQueryFromScope = (
  scope: NoteScopeStateInput,
  overrides: Partial<NoteQueryRequest> = {}
): NoteQueryRequest => {
  const normalizedScope = normalizeNoteScopeState(scope);
  const rules: NoteFilterRule[] = [];

  if (normalizedScope.titleKeyword.trim()) {
    rules.push({
      field: 'title',
      op: 'contains',
      value: normalizedScope.titleKeyword.trim()
    });
  }

  if (normalizedScope.primaryCategory) {
    rules.push({
      field: 'primary_category',
      op: 'eq',
      value: normalizedScope.primaryCategory
    });
  }

  if (normalizedScope.progressState) {
    rules.push({
      field: 'progress_state',
      op: 'eq',
      value: normalizedScope.progressState
    });
  }

  appendRangeRules(rules, 'start_at', normalizedScope.startRange);
  appendRangeRules(rules, 'updated_at', normalizedScope.updatedRange);

  return {
    scope: { mode: 'all' },
    rules,
    order_by: 'updated_at',
    order_desc: true,
    limit: 1000,
    include_edges: true,
    ...overrides
  };
};

const buildTimeRules = (params: NoteQueryParams): NoteFilterRule[] => {
  const rules: NoteFilterRule[] = [];

  if (params.created_start !== undefined && params.created_end !== undefined) {
    rules.push({
      field: 'start_at',
      op: 'between',
      values: [toApiTimestamp(params.created_start), toApiTimestamp(params.created_end)]
    });
  } else if (params.created_start !== undefined) {
    rules.push({
      field: 'start_at',
      op: 'gte',
      value: toApiTimestamp(params.created_start)
    });
  } else if (params.created_end !== undefined) {
    rules.push({
      field: 'start_at',
      op: 'lte',
      value: toApiTimestamp(params.created_end)
    });
  }

  if (params.updated_start !== undefined && params.updated_end !== undefined) {
    rules.push({
      field: 'updated_at',
      op: 'between',
      values: [toApiTimestamp(params.updated_start), toApiTimestamp(params.updated_end)]
    });
  } else if (params.updated_start !== undefined) {
    rules.push({
      field: 'updated_at',
      op: 'gte',
      value: toApiTimestamp(params.updated_start)
    });
  } else if (params.updated_end !== undefined) {
    rules.push({
      field: 'updated_at',
      op: 'lte',
      value: toApiTimestamp(params.updated_end)
    });
  }

  return rules;
};

export interface NoteRepositoryOptions {
  observe?: <T extends object>(state: T) => T;
  onError?: (message: string) => void;
}

/** Owns the cache and query sessions for one workspace or standalone consumer. */
export function createNoteRepository({ observe = state => state, onError = () => {} }: NoteRepositoryOptions = {}) {
  const lifetime = new AbortController();
  const tabDataListeners = new Set<() => void>();
  let tabDataNotificationPending = false;
  // Coalesce cache and tab data changes into one notification.
  const notifyTabData = () => {
    if (!tabDataListeners.size || tabDataNotificationPending) return;
    tabDataNotificationPending = true;
    queueMicrotask(() => {
      tabDataNotificationPending = false;
      for (const listener of [...tabDataListeners]) listener();
    });
  };
  const readSignal = (signal?: AbortSignal) => signal ? AbortSignal.any([lifetime.signal, signal]) : lifetime.signal;
  const tabReads = new Map<string, AbortController>();
  const beginTabRead = (id: string, caller?: AbortSignal) => {
    tabReads.get(id)?.abort();
    const controller = new AbortController();
    tabReads.set(id, controller);
    return {
      signal: AbortSignal.any([controller.signal, readSignal(caller)]),
      finish() { if (tabReads.get(id) === controller) tabReads.delete(id); },
    };
  };
  let workspace = createNoteWorkspaceState();
  const state = observe({
    noteMap: {} as Record<string, NoteNode>,
    noteDetailMap: {} as Record<string, NoteNode>,
    edgeMap: {} as Record<string, NoteEdge>,
    noteTouchedAt: {} as Record<string, number>,
    noteDetailTouchedAt: {} as Record<string, number>,
    edgeTouchedAt: {} as Record<string, number>,
    pendingRequests: 0,
    noteRevision: 0,
    edgeRevision: 0,
    workspaceSnapshot: workspace.getSnapshot(),
    virtualTabs: {} as Record<string, TabState>,
    tabSessions: {} as Record<string, TabSession>,
  });
  const tabNoteListCache = new Map<string, { version: string; notes: NoteNode[] }>();
  const tabEdgeListCache = new Map<string, { version: string; edges: NoteEdge[] }>();

  const loadPersistedTabViewStates = (): Record<string, Record<string, any>> => {
    if (!canUseLocalStorage()) return {};

    try {
      NOTE_TAB_VIEW_STATE_LEGACY_KEYS.forEach(key => window.localStorage.removeItem(key));

      const raw = window.localStorage.getItem(NOTE_TAB_VIEW_STATE_STORAGE_KEY);
      if (!raw) return {};

      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        window.localStorage.removeItem(NOTE_TAB_VIEW_STATE_STORAGE_KEY);
        return {};
      }

      if (![2, NOTE_TAB_VIEW_STATE_STORAGE_VERSION].includes(parsed.version) || !parsed.tabs || typeof parsed.tabs !== 'object' || Array.isArray(parsed.tabs)) {
        window.localStorage.removeItem(NOTE_TAB_VIEW_STATE_STORAGE_KEY);
        return {};
      }

      if (parsed.version === 2) {
        parsed.tabs = migrateNoteProgressPreferences(parsed.tabs);
        parsed.version = NOTE_TAB_VIEW_STATE_STORAGE_VERSION;
        window.localStorage.setItem(NOTE_TAB_VIEW_STATE_STORAGE_KEY, JSON.stringify(parsed));
      }
      return Object.fromEntries(
        Object.entries(parsed.tabs).filter(([, value]) => value && typeof value === 'object' && !Array.isArray(value))
      ) as Record<string, Record<string, any>>;
    } catch (error) {
      console.warn('Failed to load persisted note tab view state:', error);
      window.localStorage.removeItem(NOTE_TAB_VIEW_STATE_STORAGE_KEY);
      return {};
    }
  };

  const persistedTabViewStates = loadPersistedTabViewStates();

  const persistTabViewStates = () => {
    if (!canUseLocalStorage()) return;

    try {
      window.localStorage.setItem(
        NOTE_TAB_VIEW_STATE_STORAGE_KEY,
        JSON.stringify({
          version: NOTE_TAB_VIEW_STATE_STORAGE_VERSION,
          tabs: persistedTabViewStates
        })
      );
    } catch (error) {
      console.warn('Failed to persist note tab view state:', error);
    }
  };

  const createDefaultViewState = (tab: TabState) => {
    if (tab.type === 'galaxy') {
      return {
        dataProgram: createDefaultRecentMonthProgram('start_at'),
        viewProgram: createIncludeAllProgram()
      };
    }

    if (tab.type === 'calendar') {
      return {
        currentMonth: new Date().toISOString(),
        viewProgram: createIncludeAllProgram()
      };
    }

    if (tab.type === 'list') {
      return {
        dataProgram: createDefaultRecentMonthProgram('start_at'),
        viewProgram: createIncludeAllProgram()
      };
    }

    return {
      targetNoteId: tab.data?.noteId ?? null,
      graphMode: tab.data?.mode ?? 'planetary'
    };
  };

  const getPersistedViewState = (tabId: string) => {
    const value = persistedTabViewStates[tabId];
    return value ? cloneViewState(value) : null;
  };

  const saveTabViewState = (tabId: string, viewState: Record<string, any>) => {
    persistedTabViewStates[tabId] = cloneViewState(viewState);
    persistTabViewStates();
  };

  const removePersistedTabViewState = (tabId: string) => {
    if (!(tabId in persistedTabViewStates)) return;
    delete persistedTabViewStates[tabId];
    persistTabViewStates();
  };

  const createTabSession = (tab: TabState): TabSession => {
    const viewState = {
      ...cloneViewState(createDefaultViewState(tab)),
      ...(getPersistedViewState(tab.id) ?? {})
    };

    saveTabViewState(tab.id, viewState);

    return {
      tabId: tab.id,
      noteIds: [],
      edgeIds: [],
      loading: false,
      requestVersion: 0,
      dataVersion: 0,
      noteDataVersion: 0,
      edgeDataVersion: 0,
      lastQuery: null,
      viewState
    };
  };

  state.tabSessions = Object.fromEntries(state.workspaceSnapshot.tabs.map(tab => [tab.id, createTabSession(tab)]));

  const bumpPending = (delta: number) => {
    state.pendingRequests = Math.max(0, state.pendingRequests + delta);
  };

  const touchNotes = (ids: string[]) => {
    const now = Date.now();
    ids.forEach(id => {
      state.noteTouchedAt[id] = now;
    });
  };

  const touchNoteDetails = (ids: string[]) => {
    const now = Date.now();
    ids.forEach(id => {
      state.noteDetailTouchedAt[id] = now;
    });
  };

  const touchEdges = (ids: string[]) => {
    const now = Date.now();
    ids.forEach(id => {
      state.edgeTouchedAt[id] = now;
    });
  };

  const pruneNoteSummaryCache = () => {
    const noteIds = Object.keys(state.noteMap);
    if (noteIds.length <= NOTE_SUMMARY_CACHE_LIMIT) return;

    const pinnedIds = new Set(
      Object.values(state.tabSessions).flatMap(session => session.noteIds)
    );

    const removableIds = noteIds
      .filter(id => !pinnedIds.has(id))
      .sort((a, b) => (state.noteTouchedAt[a] || 0) - (state.noteTouchedAt[b] || 0));

    const overflow = noteIds.length - NOTE_SUMMARY_CACHE_LIMIT;
    removableIds.slice(0, overflow).forEach(id => {
      delete state.noteMap[id];
      delete state.noteTouchedAt[id];
      delete state.noteDetailMap[id];
      delete state.noteDetailTouchedAt[id];
    });
  };

  const pruneNoteDetailCache = () => {
    const detailIds = Object.keys(state.noteDetailMap);
    if (detailIds.length <= NOTE_DETAIL_CACHE_LIMIT) return;

    const pinnedIds = new Set(
      Object.values(state.tabSessions).flatMap(session => session.noteIds)
    );

    const removableIds = detailIds
      .filter(id => !pinnedIds.has(id))
      .sort((a, b) => (state.noteDetailTouchedAt[a] || 0) - (state.noteDetailTouchedAt[b] || 0));

    const overflow = detailIds.length - NOTE_DETAIL_CACHE_LIMIT;
    removableIds.slice(0, overflow).forEach(id => {
      delete state.noteDetailMap[id];
      delete state.noteDetailTouchedAt[id];
    });
  };

  const pruneEdgeCache = () => {
    const edgeIds = Object.keys(state.edgeMap);
    if (edgeIds.length <= EDGE_CACHE_LIMIT) return;

    const pinnedIds = new Set(
      Object.values(state.tabSessions).flatMap(session => session.edgeIds)
    );

    const removableIds = edgeIds
      .filter(id => !pinnedIds.has(id))
      .sort((a, b) => (state.edgeTouchedAt[a] || 0) - (state.edgeTouchedAt[b] || 0));

    const overflow = edgeIds.length - EDGE_CACHE_LIMIT;
    removableIds.slice(0, overflow).forEach(id => {
      delete state.edgeMap[id];
      delete state.edgeTouchedAt[id];
    });
  };

  const pruneCaches = () => {
    pruneNoteSummaryCache();
    pruneNoteDetailCache();
    pruneEdgeCache();
  };

  const mergeNoteSummaries = (incomingNotes: NoteNode[]) => {
    const ids: string[] = [];
    let changed = false;
    incomingNotes.forEach(note => {
      const key = normalizeNoteKey(note.id);
      const summary = stripNoteDetail(note);
      if (!areNoteSummariesEqual(state.noteMap[key], summary)) {
        state.noteMap[key] = {
          ...state.noteMap[key],
          ...summary
        };
        changed = true;
      }
      ids.push(key);
    });
    if (changed) {
      state.noteRevision += 1;
      notifyTabData();
    }
    touchNotes(ids);
    return ids;
  };

  const mergeNoteDetails = (incomingNotes: NoteNode[]) => {
    const ids: string[] = [];
    incomingNotes.forEach(note => {
      const key = normalizeNoteKey(note.id);
      const existing = state.noteDetailMap[key];
      state.noteDetailMap[key] = {
        ...existing,
        ...note,
        inherited_fields: note.inherited_fields ?? existing?.inherited_fields
      };
      ids.push(key);
    });
    touchNoteDetails(ids);
    if (ids.length) notifyTabData();
    return ids;
  };

  const mergeEdges = (incomingEdges: NoteEdge[]) => {
    const ids: string[] = [];
    let changed = false;
    incomingEdges.forEach(edge => {
      if (!areNoteEdgesEqual(state.edgeMap[edge.id], edge)) {
        state.edgeMap[edge.id] = edge;
        changed = true;
      }
      ids.push(edge.id);
    });
    if (changed) {
      state.edgeRevision += 1;
      notifyTabData();
    }
    touchEdges(ids);
    return ids;
  };

  const mergeNoteDetailAndPrune = (note: NoteNode) => {
    const key = normalizeNoteKey(note.id);
    const summary = stripNoteDetail(note);
    if (areNoteSummariesEqual(state.noteMap[key], summary)) {
      touchNotes([key]);
    } else {
      mergeNoteSummaries([note]);
    }
    mergeNoteDetails([note]);
    pruneCaches();
    return getNoteById(note.id) || note;
  };

  const applyLocalNoteDraft = (note: NoteNode) => {
    mergeNoteSummaries([note]);
    mergeNoteDetails([note]);
    pruneCaches();
    return getNoteById(note.id) || note;
  };

  const applySyncedNoteUpdate = (note: NoteNode) => {
    const existing = getNoteById(note.id);
    if (existing?.updated_at && note.updated_at && note.updated_at < existing.updated_at) {
      return;
    }
    mergeNoteDetailAndPrune(note);
  };

  const handleNoteSyncMessage = (rawMessage: unknown) => {
    const message = rawMessage as Partial<NoteSyncMessage> | null;
    if (!message || message.kind !== 'note-updated' || message.source === NOTE_SYNC_SOURCE_ID || !message.note?.id) {
      return;
    }
    applySyncedNoteUpdate(message.note);
  };

  const setupNoteSyncListener = () => {
    if (typeof window === 'undefined') return;

    let channel: BroadcastChannel | undefined;
    if (typeof BroadcastChannel !== 'undefined') {
      try {
        channel = new BroadcastChannel(NOTE_SYNC_CHANNEL_NAME);
        channel.onmessage = event => handleNoteSyncMessage(event.data);
      } catch (error) {
        console.warn('Failed to listen for note sync messages:', error);
      }
    }

    const receiveStorage = (event: StorageEvent) => {
      if (event.key !== NOTE_SYNC_STORAGE_KEY || !event.newValue) return;
      try {
        handleNoteSyncMessage(JSON.parse(event.newValue));
      } catch {
        // Ignore malformed sync payloads from older tabs.
      }
    };
    window.addEventListener('storage', receiveStorage);
    return () => {
      channel?.close();
      window.removeEventListener('storage', receiveStorage);
    };
  };

  const stopBroadcast = setupNoteSyncListener();
  const stopLocalSync = subscribeLocalNoteSync(applySyncedNoteUpdate);
  const stopRestorations = subscribeToNoteRestorations(note => applySyncedNoteUpdate(normalizeNote(note)));

  const getTabById = (tabId: string) => state.workspaceSnapshot.tabs.find(tab => tab.id === tabId) ?? state.virtualTabs[tabId] ?? null;

  const ensureTabSession = (tabId: string) => {
    const tab = getTabById(tabId);
    if (!tab) return null;

    if (!state.tabSessions[tabId]) {
      state.tabSessions[tabId] = createTabSession(tab);
    }

    if (tab.type === 'planet' && (
      state.tabSessions[tabId].viewState.targetNoteId !== (tab.data?.noteId ?? null)
      || state.tabSessions[tabId].viewState.graphMode !== (tab.data?.mode ?? 'planetary')
    )) {
      state.tabSessions[tabId].viewState = {
        ...state.tabSessions[tabId].viewState,
        targetNoteId: tab.data?.noteId ?? null,
        graphMode: tab.data?.mode ?? 'planetary'
      };
      saveTabViewState(tabId, state.tabSessions[tabId].viewState);
    }

    return state.tabSessions[tabId];
  };

  const getTabSession = (tabId: string) => ensureTabSession(tabId);

  // Keep query sessions aligned with the main workspace. Virtual tabs belong
  // to standalone consumers, so binding or closing the workspace leaves them alone.
  const syncWorkspace = (closedTabId?: string) => {
    const previous = state.workspaceSnapshot;
    const next = workspace.getSnapshot();
    const incoming = new Set(next.tabs.map(tab => tab.id));
    const removed = previous.tabs.filter(tab => !incoming.has(tab.id));
    for (const { id } of removed) {
      if (state.virtualTabs[id]) continue;
      tabReads.get(id)?.abort();
      tabReads.delete(id);
      const session = state.tabSessions[id];
      if (session) session.requestVersion += 1;
      delete state.tabSessions[id];
      tabNoteListCache.delete(id);
      tabEdgeListCache.delete(id);
    }
    if (closedTabId && !getPresetNoteView(closedTabId)) removePersistedTabViewState(closedTabId);
    state.workspaceSnapshot = next;
    if (removed.length) pruneCaches();
  };
  let stopWorkspace = workspace.subscribe(syncWorkspace);

  const bindWorkspace = (next: NoteWorkspaceState) => {
    if (next === workspace) return;
    stopWorkspace();
    workspace = next;
    syncWorkspace();
    stopWorkspace = workspace.subscribe(syncWorkspace);
  };

  const setTabData = (
    tabId: string,
    noteIds: string[],
    edgeIds: string[],
    lastQuery: NoteQueryRequest | NoteProgramRequest | null = null,
    options: {
      loadedAt?: number;
    } = {}
  ) => {
    const session = ensureTabSession(tabId);
    if (!session) return;

    const nextNoteIds = dedupeIds(noteIds);
    const nextEdgeIds = dedupeIds(edgeIds);
    const noteIdsChanged = !areStringArraysEqual(session.noteIds, nextNoteIds);
    const edgeIdsChanged = !areStringArraysEqual(session.edgeIds, nextEdgeIds);

    session.noteIds = nextNoteIds;
    session.edgeIds = nextEdgeIds;
    session.lastQuery = lastQuery;
    session.lastLoadedAt = options.loadedAt ?? Date.now();
    if (noteIdsChanged || edgeIdsChanged) session.dataVersion += 1;
    if (noteIdsChanged) session.noteDataVersion += 1;
    if (edgeIdsChanged) session.edgeDataVersion += 1;
    if (noteIdsChanged) tabNoteListCache.delete(tabId);
    if (edgeIdsChanged) tabEdgeListCache.delete(tabId);
    if (noteIdsChanged || edgeIdsChanged) notifyTabData();

    touchNotes(session.noteIds);
    touchEdges(session.edgeIds);
    pruneCaches();
  };

  const applyQueryResponseToTab = (
    tabId: string,
    request: NoteQueryRequest | NoteProgramRequest,
    data: NoteQueryResponse | NoteProgramResponse,
    options: {
      loadedAt?: number;
    } = {}
  ) => {
    const fetchedNotes = data.nodes.map((note: any) => normalizeNote(note));
    const noteIds = mergeNoteSummaries(fetchedNotes);

    const fetchedEdges = data.edges.map((edge: any) => normalizeEdge(edge));
    const edgeIds = mergeEdges(fetchedEdges);

    setTabData(tabId, noteIds, edgeIds, request, options);
    return {
      noteIds,
      edgeIds
    };
  };

  const clearTabData = (tabId: string) => {
    const session = ensureTabSession(tabId);
    if (!session) return;

    session.noteIds = [];
    session.edgeIds = [];
    session.lastQuery = null;
    session.lastLoadedAt = Date.now();
    session.dataVersion += 1;
    session.noteDataVersion += 1;
    session.edgeDataVersion += 1;
    tabNoteListCache.delete(tabId);
    tabEdgeListCache.delete(tabId);
    notifyTabData();
  };

  const updateTabViewState = (tabId: string, patch: Record<string, any>) => {
    const session = ensureTabSession(tabId);
    if (!session) return;

    session.viewState = {
      ...session.viewState,
      ...patch
    };
    saveTabViewState(tabId, session.viewState);
    notifyTabData();
  };

  const addNoteToTab = (tabId: string, noteId: NoteRef) => {
    const session = ensureTabSession(tabId);
    if (!session) return;
    const key = normalizeNoteKey(noteId);

    if (!session.noteIds.includes(key)) {
      session.noteIds = [key, ...session.noteIds];
      session.lastLoadedAt = Date.now();
      session.dataVersion += 1;
      session.noteDataVersion += 1;
      tabNoteListCache.delete(tabId);
      touchNotes([key]);
      notifyTabData();
    }

    const visibleNoteIds = new Set(session.noteIds);
    const missingEdgeIds = Object.values(state.edgeMap)
      .filter(edge => visibleNoteIds.has(noteKey(edge.source_id)) && visibleNoteIds.has(noteKey(edge.target_id)))
      .map(edge => edge.id)
      .filter(edgeId => !session.edgeIds.includes(edgeId));

    if (missingEdgeIds.length > 0) {
      session.edgeIds = [...missingEdgeIds, ...session.edgeIds];
      session.dataVersion += 1;
      session.edgeDataVersion += 1;
      tabEdgeListCache.delete(tabId);
      notifyTabData();
    }

    pruneCaches();
  };

  const getNoteSummaryById = (id: NoteRef) => {
    return state.noteMap[normalizeNoteKey(id)];
  };

  const getNoteById = (id: NoteRef) => {
    const key = normalizeNoteKey(id);
    const summary = state.noteMap[key];
    const detail = state.noteDetailMap[key];
    if (!summary && !detail) return undefined;

    return detail ? { ...summary, ...detail } : summary;
  };

  // React subscribers need the same snapshot until the underlying cache entries change.
  const noteSnapshots = new WeakMap<NoteNode, { summary?: NoteNode; note: NoteNode }>();
  const getNoteSnapshot = (id: NoteRef): NoteNode | undefined => {
    const key = normalizeNoteKey(id);
    const summary = state.noteMap[key];
    const detail = state.noteDetailMap[key];
    if (!detail) return summary;
    const previous = noteSnapshots.get(detail);
    if (previous && previous.summary === summary) return previous.note;
    const note = { ...summary, ...detail };
    noteSnapshots.set(detail, { summary, note });
    return note;
  };

  const getEdgeById = (id: string) => state.edgeMap[id];

  const getTabNotes = (tabId: string) => {
    const session = ensureTabSession(tabId);
    if (!session) return [] as NoteNode[];

    const version = `${session.noteDataVersion}:${state.noteRevision}`;
    const cached = tabNoteListCache.get(tabId);
    if (cached?.version === version) return cached.notes;

    const notes = session.noteIds
      .map(id => getNoteSummaryById(id))
      .filter((note): note is NoteNode => Boolean(note));
    tabNoteListCache.set(tabId, { version, notes });
    return notes;
  };

  const getTabEdges = (tabId: string) => {
    const session = ensureTabSession(tabId);
    if (!session) return [] as NoteEdge[];

    const version = `${session.edgeDataVersion}:${state.edgeRevision}`;
    const cached = tabEdgeListCache.get(tabId);
    if (cached?.version === version) return cached.edges;

    const edges = session.edgeIds
      .map(id => getEdgeById(id))
      .filter((edge): edge is NoteEdge => Boolean(edge));
    tabEdgeListCache.set(tabId, { version, edges });
    return edges;
  };

  const addTab = (tab: TabState) => {
    // Document pages may open a graph before the center mounts. Restore first,
    // so mounting the host cannot overwrite that explicit open request.
    if (!workspace.isRestored()) {
      let token: string | null = null;
      try { token = canUseLocalStorage() ? window.localStorage.getItem('token') : null; } catch { /* Optional storage. */ }
      workspace.restore(noteWorkspaceStorageKey(noteWorkspaceOwner(undefined, token)));
    }
    workspace.open(tab);
    ensureTabSession(tab.id);
  };

  const ensureVirtualTab = (tab: TabState) => {
    const existingMainTab = state.workspaceSnapshot.tabs.find(item => item.id === tab.id);
    if (existingMainTab) {
      ensureTabSession(existingMainTab.id);
      return;
    }

    state.virtualTabs[tab.id] = tab;
    ensureTabSession(tab.id);
  };

  const queryNotesForTab = async (tabId: string, request: NoteQueryRequest) => {
    const session = ensureTabSession(tabId);
    if (!session) return null;
    const read = beginTabRead(tabId);

    const requestVersion = session.requestVersion + 1;
    session.requestVersion = requestVersion;
    session.loading = true;
    bumpPending(1);
    try {
      const response = await api.post('/notes/query', request, { signal: read.signal });
      const data = response.data as NoteQueryResponse;
      if (read.signal.aborted || session.requestVersion !== requestVersion) return null;
      return applyQueryResponseToTab(tabId, request, data);
    } catch (error) {
      if (read.signal.aborted || session.requestVersion !== requestVersion) return null;
      console.error('Failed to fetch notes or edges:', error);
      onError('获取数据失败');
      return null;
    } finally {
      read.finish();
      if (session.requestVersion === requestVersion) {
        session.loading = false;
      }
      bumpPending(-1);
    }
  };

  const queryNoteProgramForTab = async (
    tabId: string,
    request: NoteProgramRequest,
    options: { suppressErrorToast?: boolean; signal?: AbortSignal } = {}
  ) => {
    const session = ensureTabSession(tabId);
    if (!session) return null;
    const read = beginTabRead(tabId, options.signal);
    const { signal } = read;

    const requestVersion = session.requestVersion + 1;
    const perfEnabled = isBootPerfEnabled();
    const now = () => (typeof performance !== 'undefined' ? performance.now() : Date.now());
    const totalStartedAt = perfEnabled ? now() : 0;
    session.requestVersion = requestVersion;
    session.loading = true;
    bumpPending(1);
    try {
      if (perfEnabled) {
        markBootPerf('notes.query-program.start', {
          tabId,
          limit: request.result?.limit ?? null,
          includeCustomFields: request.result?.include_custom_fields ?? true,
          includeEdges: request.result?.include_edges ?? true,
        });
      }
      const requestStartedAt = perfEnabled ? now() : 0;
      const response = await api.post('/notes/query-program', request, { signal });
      const data = response.data as NoteProgramResponse;
      if (perfEnabled) {
        markBootPerf('notes.query-program.response', {
          tabId,
          duration: Math.round((now() - requestStartedAt) * 10) / 10,
          nodes: data.nodes.length,
          edges: data.edges.length,
        });
      }
      if (signal.aborted || session.requestVersion !== requestVersion) return null;
      const applyStartedAt = perfEnabled ? now() : 0;
      const applied = applyQueryResponseToTab(tabId, request, data);
      if (perfEnabled) {
        markBootPerf('notes.query-program.apply', {
          tabId,
          duration: Math.round((now() - applyStartedAt) * 10) / 10,
          noteIds: applied.noteIds.length,
          edgeIds: applied.edgeIds.length,
        });
        markBootPerf('notes.query-program.end', {
          tabId,
          duration: Math.round((now() - totalStartedAt) * 10) / 10,
        });
      }
      return {
        ...applied,
        data
      };
    } catch (error) {
      if (signal.aborted || session.requestVersion !== requestVersion) return null;
      console.error('Failed to run note program:', error);
      if (!options.suppressErrorToast) {
        onError('执行筛选程序失败');
      }
      return null;
    } finally {
      read.finish();
      if (session.requestVersion === requestVersion) {
        session.loading = false;
      }
      bumpPending(-1);
    }
  };

  const queryNoteCalendarSummaryForTab = async (tabId: string, request: NoteCalendarSummaryRequest) => {
    const session = ensureTabSession(tabId);
    if (!session) return null;
    const read = beginTabRead(tabId);

    const requestVersion = session.requestVersion + 1;
    session.requestVersion = requestVersion;
    session.loading = true;
    bumpPending(1);
    try {
      const response = await api.post('/notes/query-program/calendar-summary', request, { signal: read.signal });
      const data = response.data as NoteCalendarSummaryResponse;
      if (read.signal.aborted || session.requestVersion !== requestVersion) return null;
      const appliedNodes = collectCalendarSummaryNodes(data);
      const applied = applyQueryResponseToTab(tabId, request.query, {
        nodes: appliedNodes,
        edges: [],
        total_nodes: data.total_nodes,
        total_edges: 0,
      });
      return {
        ...applied,
        data,
      };
    } catch (error) {
      if (read.signal.aborted || session.requestVersion !== requestVersion) return null;
      console.error('Failed to run note calendar summary:', error);
      return null;
    } finally {
      read.finish();
      if (session.requestVersion === requestVersion) {
        session.loading = false;
      }
      bumpPending(-1);
    }
  };

  const fetchNotesForTab = async (tabId: string, params: NoteQueryParams = {}) => {
    return queryNotesForTab(tabId, {
      scope: { mode: 'all' },
      rules: buildTimeRules(params),
      order_by: 'updated_at',
      order_desc: true,
      limit: params.limit ?? 1000,
      include_edges: true
    });
  };

  // The workspace starts reads alongside the lazy editor import. Its eventual
  // editor joins the same read instead of issuing a duplicate network request.
  const noteDetailRequests = new Map<NoteKey, Promise<NoteNode | null>>();
  const fetchNoteDetail = async (id: NoteRef, options: { force?: boolean; silent?: boolean } = {}) => {
    if (lifetime.signal.aborted) return null;
    const key = normalizeNoteKey(id);
    const cached = state.noteDetailMap[key];
    if (!options.force && cached?.content !== undefined) {
      touchNoteDetails([key]);
      return getNoteById(id) || cached;
    }

    const pending = noteDetailRequests.get(key);
    if (!options.force && pending) return pending;
    const request = (async () => {
      bumpPending(1);
      try {
        const response = await requestNoteDetail(() => api.get(`/notes/${encodeURIComponent(noteKey(id))}`, { signal: lifetime.signal }));
        if (lifetime.signal.aborted) return null;
        const detailedNote = normalizeNote(response.data);
        return mergeNoteDetailAndPrune(detailedNote);
      } catch (error) {
        if (lifetime.signal.aborted) return null;
        console.error('Failed to fetch note detail:', error);
        if (!options.silent) onError('获取节点内容失败');
        return null;
      } finally {
        bumpPending(-1);
      }
    })();
    noteDetailRequests.set(key, request);
    try { return await request; }
    finally { if (noteDetailRequests.get(key) === request) noteDetailRequests.delete(key); }
  };

  const fetchNoteDocDetail = async (noteRef: string, options: { throwOnError?: boolean; signal?: AbortSignal } = {}) => {
    const signal = readSignal(options.signal);
    bumpPending(1);
    try {
      const detail = await fetchNoteDoc(noteRef, signal);
      if (!detail || signal.aborted) return null;
      return mergeNoteDetailAndPrune(detail);
    } catch (error) {
      if (signal.aborted) return null;
      console.error('Failed to fetch note doc detail:', error);
      if (options.throwOnError) throw error;
      onError('获取文档失败');
      return null;
    } finally {
      bumpPending(-1);
    }
  };

  const fetchConnectedComponentForTab = async (
    tabId: string,
    id: NoteRef,
    mode: 'planetary' | 'satellite' = 'planetary'
  ) => {
    const result = await queryNotesForTab(tabId, {
      scope: {
        mode,
        seed_note_id: id
      },
      rules: [],
      order_by: 'updated_at',
      order_desc: true,
      limit: 5000,
      include_edges: true
    });

    if (result) {
      updateTabViewState(tabId, {
        targetNoteId: noteKey(id),
        graphMode: mode
      });
    }

    return result;
  };

  const createNoteDraft = async (draft: NoteCreateDraft, signal?: AbortSignal) => {
    lifetime.signal.throwIfAborted();
    bumpPending(1);
    try {
      const note = await requestCreateNote(draft, signal);
      signal?.throwIfAborted();
      return lifetime.signal.aborted ? note : mergeNoteDetailAndPrune(note);
    } finally {
      bumpPending(-1);
    }
  };

  const createNote = async (
    title: string,
    content: string,
    weight: number = NOTE_WEIGHT_DEFAULT,
    start_at?: number,
    node_type: string | null = 'note',
    custom_fields: any[] = [],
    private_level: number = 0,
    color: string | null = null,
    weight_mode: string | null = null,
    note_kind: string | null = 'note',
    note_types: NoteTypeAssignment[] = [],
    note_categories: NoteTypeAssignment[] = [],
    primary_category: string | null = null,
    note_form: string | null = NOTE_FORM_DEFAULT,
    note_scene: string | null = NOTE_SCENE_DEFAULT,
    completion_progress_expr: string | null = null,
    format_type: NoteBodyFormat = 'html'
  ) => {
    try {
      return await createNoteDraft({
        title, content, weight, startAt: start_at, nodeType: node_type, customFields: custom_fields,
        privateLevel: private_level, color, weightMode: weight_mode, noteKind: note_kind, noteTypes: note_types,
        noteCategories: note_categories, primaryCategory: primary_category, noteForm: note_form,
        noteScene: note_scene, completionProgressExpr: completion_progress_expr, format: format_type,
      });
    } catch (error) {
      console.error('Failed to create note:', error);
      if (!lifetime.signal.aborted) onError('创建任务失败');
      return null;
    }
  };

  /** New document callers select a body format independently of node taxonomy.
   * Keep the historical positional createNote API for existing integrations. */
  const createDocument = (document: {
    title: string; format: 'html' | 'plate'; content?: string; startAt?: number;
  }) => createNote(document.title, document.content ?? '', undefined, document.startAt,
    'note', [], 0, null, null, 'note', [], [], null,
    undefined, undefined, null, document.format);

  const updateNote = async (
    id: NoteRef,
    data: {
      title?: string;
      content?: string;
      weight?: number;
      start_at?: number;
      node_type?: string | null;
      note_types?: NoteTypeAssignment[];
      note_categories?: NoteTypeAssignment[];
      primary_category?: string | null;
      note_form?: string | null;
      note_kind?: string | null;
      note_scene?: string | null;
      color?: string | null;
      weight_mode?: string | null;
      private_level?: number;
      custom_fields?: any[];
      completion_progress_expr?: string | null;
      base_version?: number;
      expected_fields?: Record<string, unknown>;
      mutation_id?: string;
      client_instance_id?: string;
    },
    options: { silent?: boolean; throwOnError?: boolean; signal?: AbortSignal } = {}
  ) => {
    if (lifetime.signal.aborted) return null;
    bumpPending(1);
    try {
      const updateData: any = { ...data };
      if (data.start_at !== undefined) updateData.start_at = data.start_at / 1000;
      if (typeof data.expected_fields?.start_at === 'number' && data.expected_fields.start_at > 10000000000) {
        updateData.expected_fields = { ...data.expected_fields, start_at: data.expected_fields.start_at / 1000 };
      }
      if (data.private_level !== undefined) updateData.private_level = normalizeInteger(data.private_level, 0);

      const response = await api.put(`/notes/${encodeURIComponent(noteKey(id))}`, updateData, { signal: options.signal });
      if (options.signal?.aborted) return null;
      const updatedNote = normalizeNote(response.data);
      if (lifetime.signal.aborted) return updatedNote;
      const mergedNote = mergeNoteDetailAndPrune(updatedNote);
      postNoteSyncMessage(mergedNote);
      return mergedNote;
    } catch (error) {
      if (lifetime.signal.aborted || options.signal?.aborted) return null;
      console.error('Failed to update note:', error);
      if (options.throwOnError || (axios.isAxiosError(error) && error.response?.status === 409)) {
        throw error;
      }
      if (!options.silent) onError('保存任务失败');
      return null;
    } finally {
      bumpPending(-1);
    }
  };

  const updateNoteDocDetail = async (
    noteRef: string,
    data: NoteDocUpdatePayload
  ) => {
    lifetime.signal.throwIfAborted();
    bumpPending(1);
    try {
      const updatedNote = await updateNoteDoc(noteRef, data);
      if (lifetime.signal.aborted) return updatedNote;
      const mergedNote = mergeNoteDetailAndPrune(updatedNote);
      postNoteSyncMessage(mergedNote);
      return mergedNote;
    } catch (error) {
      console.error('Failed to update note doc:', error);
      throw error;
    } finally {
      bumpPending(-1);
    }
  };

  const batchUpdateNotes = async (request: NoteBatchUpdateRequest) => {
    if (lifetime.signal.aborted) return null;
    bumpPending(1);
    try {
      const response = await api.post('/notes/batch-update', request);
      const data = response.data as NoteBatchUpdateResponse;
      const updatedNotes = (data.notes || []).map((note: any) => normalizeNote(note));
      if (!lifetime.signal.aborted) {
        mergeNoteSummaries(updatedNotes);
        patchNoteDetails(state.noteDetailMap, updatedNotes);
        pruneCaches();
      }
      return {
        ...data,
        notes: updatedNotes
      };
    } catch (error) {
      console.error('Failed to batch update notes:', error);
      if (!lifetime.signal.aborted) onError('批量更新失败');
      return null;
    } finally {
      bumpPending(-1);
    }
  };

  const deleteNote = async (id: NoteRef) => {
    if (lifetime.signal.aborted) return false;
    bumpPending(1);
    try {
      const key = normalizeNoteKey(id);
      await api.delete(`/notes/${encodeURIComponent(key)}`);
      if (lifetime.signal.aborted) return true;

      delete state.noteMap[key];
      delete state.noteTouchedAt[key];
      delete state.noteDetailMap[key];
      delete state.noteDetailTouchedAt[key];

      const removedEdgeIds = Object.values(state.edgeMap)
        .filter(edge => noteKey(edge.source_id) === key || noteKey(edge.target_id) === key)
        .map(edge => edge.id);

      removedEdgeIds.forEach(edgeId => {
        delete state.edgeMap[edgeId];
        delete state.edgeTouchedAt[edgeId];
      });

      state.noteRevision += 1;
      if (removedEdgeIds.length > 0) {
        state.edgeRevision += 1;
      }
      notifyTabData();

      const removedEdgeIdSet = new Set(removedEdgeIds);
      Object.entries(state.tabSessions).forEach(([tabId, session]) => {
        const nextNoteIds = session.noteIds.filter(noteId => noteId !== key);
        const nextEdgeIds = session.edgeIds.filter(edgeId => !removedEdgeIdSet.has(edgeId));
        const noteListChanged = nextNoteIds.length !== session.noteIds.length;
        const edgeListChanged = nextEdgeIds.length !== session.edgeIds.length;

        if (noteListChanged) {
          session.noteIds = nextNoteIds;
          session.noteDataVersion += 1;
          tabNoteListCache.delete(tabId);
        }
        if (edgeListChanged) {
          session.edgeIds = nextEdgeIds;
          session.edgeDataVersion += 1;
          tabEdgeListCache.delete(tabId);
        }
        if (noteListChanged || edgeListChanged) {
          session.dataVersion += 1;
        }
      });

      pruneCaches();
      return true;
    } catch (error) {
      console.error('Failed to delete note:', error);
      if (!lifetime.signal.aborted) onError('删除节点失败');
      return false;
    } finally {
      bumpPending(-1);
    }
  };

  const restoreNote = async (id: NoteRef) => {
    if (lifetime.signal.aborted) return null;
    bumpPending(1);
    try {
      const restoredNote = normalizeNote(await restoreNoteResource(id));
      return lifetime.signal.aborted ? restoredNote : mergeNoteDetailAndPrune(restoredNote);
    } catch (error) {
      console.error('Failed to restore note:', error);
      if (!lifetime.signal.aborted) onError('恢复节点失败');
      return null;
    } finally {
      bumpPending(-1);
    }
  };

  const createEdge = async (
    sourceId: NoteRef,
    targetId: NoteRef,
    sourceHandle?: string,
    targetHandle?: string,
    signal?: AbortSignal,
  ) => {
    if (lifetime.signal.aborted) return null;
    bumpPending(1);
    try {
      const data = await requestCreateNoteEdge(sourceId, targetId, { sourceHandle, targetHandle, signal });
      signal?.throwIfAborted();
      const newEdge = normalizeEdge(data);
      if (lifetime.signal.aborted) return newEdge;
      mergeEdges([newEdge]);

      Object.values(state.tabSessions).forEach(session => {
        const visibleNotes = new Set(session.noteIds);
        if (visibleNotes.has(noteKey(sourceId)) && visibleNotes.has(noteKey(targetId)) && !session.edgeIds.includes(newEdge.id)) {
          session.edgeIds = [...session.edgeIds, newEdge.id];
          session.dataVersion += 1;
          session.edgeDataVersion += 1;
          notifyTabData();
        }
      });

      pruneCaches();
      return newEdge;
    } catch (error) {
      console.error('Failed to create edge:', error);
      return null;
    } finally {
      bumpPending(-1);
    }
  };

  const deleteEdge = async (sourceId: NoteRef, targetId: NoteRef) => {
    if (lifetime.signal.aborted) return false;
    bumpPending(1);
    try {
      const sourceKey = noteKey(sourceId);
      const targetKey = noteKey(targetId);
      await api.delete(`/notes/edges/?source=${encodeURIComponent(sourceKey)}&target=${encodeURIComponent(targetKey)}`);
      if (lifetime.signal.aborted) return true;

      const removedEdgeIds = Object.values(state.edgeMap)
        .filter(edge => noteKey(edge.source_id) === sourceKey && noteKey(edge.target_id) === targetKey)
        .map(edge => edge.id);

      removedEdgeIds.forEach(edgeId => {
        delete state.edgeMap[edgeId];
        delete state.edgeTouchedAt[edgeId];
      });

      Object.values(state.tabSessions).forEach(session => {
        const next = session.edgeIds.filter(edgeId => !removedEdgeIds.includes(edgeId));
        if (next.length === session.edgeIds.length) return;
        session.edgeIds = next;
        session.dataVersion += 1;
        session.edgeDataVersion += 1;
      });
      if (removedEdgeIds.length) {
        state.edgeRevision += 1;
        notifyTabData();
      }

      return true;
    } catch (error) {
      console.error('Failed to delete edge:', error);
      return false;
    } finally {
      bumpPending(-1);
    }
  };

  return {
    get loading() { return state.pendingRequests > 0; },
    get noteRevision() { return state.noteRevision; },
    get edgeRevision() { return state.edgeRevision; },
    get tabs() { return state.workspaceSnapshot.tabs; },
    get activeTabId() { return state.workspaceSnapshot.activeTabId; },
    get tabSessions() { return state.tabSessions; },
    subscribeTabData(listener: () => void) {
      tabDataListeners.add(listener);
      return () => { tabDataListeners.delete(listener); };
    },
    dispose() {
      if (lifetime.signal.aborted) return;
      lifetime.abort();
      tabDataListeners.clear();
      stopWorkspace();
      stopLocalSync();
      stopRestorations();
      stopBroadcast?.();
    },
    addTab,
    ensureVirtualTab,
    bindWorkspace,
    getTabSession,
    updateTabViewState,
    applyLocalNoteDraft,
    getTabNotes,
    getTabEdges,
    getNoteById,
    getNoteSnapshot,
    queryNotesForTab,
    queryNoteProgramForTab,
    queryNoteCalendarSummaryForTab,
    applyQueryResponseToTab,
    fetchNotesForTab,
    fetchNoteDetail,
    fetchNoteDocDetail,
    fetchConnectedComponentForTab,
    createNote,
    createNoteDraft,
    createDocument,
    updateNote,
    updateNoteDocDetail,
    batchUpdateNotes,
    deleteNote,
    restoreNote,
    createEdge,
    deleteEdge,
    addNoteToTab,
    clearTabData
  };
}

export type NoteRepository = ReturnType<typeof createNoteRepository>;
