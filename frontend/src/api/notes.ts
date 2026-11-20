import { emptyPlateContent, type NoteBodyFormat } from '@/components/rich-text/plateDocument';
import api from '@/api';
import { requestNoteDetail } from '@/features/notes/noteDetailRequest';
import axios from 'axios';
import { computed, ref, watch } from 'vue';
import { getPresetNoteView, noteWorkspaceOwner, noteWorkspaceStorageKey, restoreNoteWorkspaceTabs } from '@/features/notes/noteWorkspaceTabs';
import { defineStore } from 'pinia';
import { ElMessage } from 'element-plus';
import { NOTE_WEIGHT_DEFAULT } from '@/features/notes/noteWeight';
import { isBootPerfEnabled, markBootPerf } from '@/utils/bootPerf';
import { createEffectiveNoteTypes, type NoteTypeAssignment } from '@/features/notes/nodeConfig';
import {
  deriveLegacySemanticsFromTaxonomy,
  deriveNoteTaxonomyFromLegacy,
  NOTE_CATEGORY_DEFAULT,
  NOTE_FORM_DEFAULT,
  NOTE_LIFECYCLE_STAGE_DEFAULT,
  NOTE_SCENE_DEFAULT
} from '@/features/notes/noteSemantics';
import {
  evaluateCompletionProgressExpr,
  getCompletionProgressExprFromCustomFields,
} from '@/features/notes/noteProgress';

export type NoteDocResourceRole = 'none' | 'deny' | 'viewer' | 'editor' | 'manager';
export type NoteDocAccessSubjectType = 'anonymous' | 'authenticated' | 'user';
export type NoteId = number;
export type NoteRef = NoteId | string;
export type NoteKey = string;

export const noteKey = (id: NoteRef | null | undefined): NoteKey => String(id ?? '').trim();

export interface NoteDocAccessCapabilities {
  can_read: boolean;
  can_edit_content: boolean;
  can_manage_access: boolean;
}

export interface NoteDocResourceAccess {
  role: NoteDocResourceRole;
  capabilities: NoteDocAccessCapabilities;
}

export interface NoteDocResourceAccessGrantItem {
  subject_type: NoteDocAccessSubjectType;
  subject_key: string;
  subject_user_id?: number | null;
  username: string;
  nickname: string;
  role: Exclude<NoteDocResourceRole, 'none'>;
  /** Explicit functions; the server derives them from `role` for legacy rows. */
  capabilities?: AccessCapability[];
}

export type AccessCapability = 'view' | 'download' | 'edit' | 'manage';

/** Send `role` (legacy) or `capabilities`; the server stores both. */
export interface NoteDocResourceAccessGrantUpdate {
  subject_type: NoteDocAccessSubjectType;
  username?: string;
  subject_user_id?: number | null;
  role?: NoteDocResourceRole;
  capabilities?: AccessCapability[];
}

export interface NoteDocResourceAccessResponse {
  resource_type: 'note';
  resource_id: number;
  public_id: number;
  access: NoteDocResourceAccess;
  grants: NoteDocResourceAccessGrantItem[];
  /** Lent by graphs referencing the document; an own grant overrides it per subject. */
  inherited_grants?: NoteDocInheritedGrantItem[];
}

export interface NoteDocInheritedGrantItem extends Omit<NoteDocResourceAccessGrantItem, 'role'> {
  role: 'viewer' | 'editor';
  graphs: { id: string; title: string }[];
}

export interface NoteNode {
  id: NoteId;
  numeric_id?: number | null;
  user_id?: number;
  title: string;
  content?: string;
  format_type?: NoteBodyFormat;
  version: number;
  weight: number;
  node_type?: string | null;
  note_types?: NoteTypeAssignment[];
  note_categories?: NoteTypeAssignment[];
  primary_category?: string | null;
  note_form?: string | null;
  note_kind?: string | null;
  note_scene?: string | null;
  node_status?: string | null;
  lifecycle_stage?: string | null;
  color?: string | null;
  weight_mode?: string | null;
  private_level: number;
  custom_fields?: any[];
  completion_progress_expr?: string | null;
  completion_progress?: number | null;
  inherited_fields?: {
    direct?: any[];
    ancestors?: any[];
  };
  created_at: number;
  updated_at: number;
  start_at: number;
  deleted_at?: number | null;
  deleted_by_user_id?: number | null;
  history?: { ts: number; f: string; v: any }[];
  edge_count?: number;
  out_degree?: number;
  can_edit?: boolean;
  access?: NoteDocResourceAccess | null;
}

export interface NoteEdge {
  id: string;
  source_id: NoteId;
  target_id: NoteId;
  source_handle?: string;
  target_handle?: string;
  label?: string;
  created_at: number;
}

export interface TabState {
  id: string;
  label: string;
  type: 'galaxy' | 'calendar' | 'list' | 'planet' | 'timeline';
  data?: { noteId: NoteKey; mode?: 'planetary' | 'satellite' };
  closable: boolean;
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
export async function fetchNoteCalendarSummary(request: NoteCalendarSummaryRequest): Promise<NoteCalendarSummaryResponse> {
  const data = (await api.post('/notes/query-program/calendar-summary', request)).data as NoteCalendarSummaryResponse;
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
    lifecycle_stage?: string;
  };
}

export interface NoteBatchUpdateResponse {
  updated_count: number;
  notes: NoteNode[];
}

export interface AiNoteCategorizeRequest {
  provider?: string | null;
  base_url?: string | null;
  api_key?: string | null;
  model?: string | null;
}

export interface AiNoteCategorizeResponse {
  app: string;
  provider: string;
  model: string;
  summary: string;
  note: NoteNode;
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
  lifecycleStage: string;
  startRange: number[];
  updatedRange: number[];
}

type NoteScopeStateInput = Partial<NoteScopeState> & {
  nodeType?: string;
  nodeStatus?: string;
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
const NOTE_TAB_VIEW_STATE_STORAGE_VERSION = 2;
const NOTE_TAB_VIEW_STATE_LEGACY_KEYS = [
  'codeyun.notes.tab-view-state.v1',
  'codeyun.notes.tab-view-state.v2'
];
const NOTE_SYNC_CHANNEL_NAME = 'codeyun.notes.sync.v1';
const NOTE_SYNC_STORAGE_KEY = 'codeyun.notes.sync-message.v1';
const NOTE_SYNC_SOURCE_ID = `${Date.now()}:${Math.random().toString(36).slice(2)}`;

interface NoteSyncMessage {
  kind: 'note-updated';
  source: string;
  note: NoteNode;
  timestamp: number;
}

const dedupeIds = (ids: string[]) => Array.from(new Set(ids));
const areStringArraysEqual = (left: string[], right: string[]) => (
  left.length === right.length && left.every((item, index) => item === right[index])
);

const isFiniteNumber = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const API_TIMESTAMP_MS_THRESHOLD = 1_000_000_000_000;

const normalizeApiTimestamp = (value: unknown): number => {
  const numeric = typeof value === 'string' && value.trim() ? Number(value) : value;
  if (!isFiniteNumber(numeric)) return 0;
  return Math.abs(numeric) < API_TIMESTAMP_MS_THRESHOLD ? numeric * 1000 : numeric;
};

const normalizeNullableApiTimestamp = (value: unknown): number | null => {
  if (value === null || value === undefined || value === '') return null;
  const normalized = normalizeApiTimestamp(value);
  return normalized || null;
};

const normalizeInteger = (value: unknown, fallback: number = 0) => {
  if (typeof value === 'number' && Number.isFinite(value)) return Math.trunc(value);
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return Math.trunc(parsed);
  }
  return fallback;
};

const normalizeNoteId = (value: unknown): NoteId => normalizeInteger(value, 0);
const normalizeNoteKey = (value: NoteRef | null | undefined): NoteKey => noteKey(value);

const normalizeNoteDocAccessResponse = (raw: NoteDocResourceAccessResponse): NoteDocResourceAccessResponse => ({
  ...raw,
  resource_id: normalizeNoteId(raw.resource_id),
  public_id: normalizeNoteId(raw.public_id),
});

export const normalizeNote = (raw: any): NoteNode => ({
  ...raw,
  ...(() => {
    const hasExplicitCategories = Array.isArray(raw.note_categories);
    const hasLegacyCategoryInput = (Array.isArray(raw.note_types) && raw.note_types.length > 0)
      || (typeof raw.node_type === 'string' && raw.node_type.trim() && !['note', 'doc', 'memo'].includes(raw.node_type.trim()));
    const hasNormalizedTaxonomyPayload = hasExplicitCategories
      && ('primary_category' in raw)
      && ('note_form' in raw)
      && ('note_scene' in raw || 'note_kind' in raw)
      && ('lifecycle_stage' in raw || 'node_status' in raw);
    const taxonomy = hasNormalizedTaxonomyPayload
      ? {
        note_types: createEffectiveNoteTypes(raw.note_types, raw.node_type ?? 'note', raw.color ?? null),
        note_categories: raw.note_categories,
        primary_category: raw.primary_category ?? null,
        note_form: raw.note_form ?? NOTE_FORM_DEFAULT,
        note_kind: raw.note_kind ?? null,
        note_scene: raw.note_scene ?? raw.note_kind ?? NOTE_SCENE_DEFAULT,
        node_type: raw.node_type ?? 'note',
        node_status: raw.node_status ?? null,
        lifecycle_stage: raw.lifecycle_stage ?? raw.node_status ?? NOTE_LIFECYCLE_STAGE_DEFAULT,
      }
      : Array.isArray(raw.note_categories) || raw.primary_category
        ? deriveLegacySemanticsFromTaxonomy(
          raw.note_categories,
          raw.primary_category ?? (hasExplicitCategories ? null : NOTE_CATEGORY_DEFAULT),
          raw.note_form ?? NOTE_FORM_DEFAULT,
          raw.note_scene ?? raw.note_kind ?? NOTE_SCENE_DEFAULT,
          raw.lifecycle_stage ?? raw.node_status ?? NOTE_LIFECYCLE_STAGE_DEFAULT
        )
        : (raw.note_form || raw.note_scene || raw.lifecycle_stage) && !hasLegacyCategoryInput
          ? deriveLegacySemanticsFromTaxonomy(
            [],
            null,
            raw.note_form ?? NOTE_FORM_DEFAULT,
            raw.note_scene ?? raw.note_kind ?? NOTE_SCENE_DEFAULT,
            raw.lifecycle_stage ?? raw.node_status ?? NOTE_LIFECYCLE_STAGE_DEFAULT
          )
        : {
          ...deriveNoteTaxonomyFromLegacy(
            raw.note_types,
            raw.node_type ?? 'note',
            raw.note_kind ?? NOTE_SCENE_DEFAULT,
            raw.node_status ?? NOTE_LIFECYCLE_STAGE_DEFAULT
          ),
          note_types: createEffectiveNoteTypes(raw.note_types, raw.node_type ?? 'note', raw.color ?? null),
          node_type: raw.node_type ?? 'note',
          note_kind: raw.note_kind ?? null,
          node_status: raw.node_status ?? null
        };
    const rawCompletionProgressExpr = typeof raw.completion_progress_expr === 'string'
      ? raw.completion_progress_expr
      : null;
    const completionProgressExpr = rawCompletionProgressExpr ?? getCompletionProgressExprFromCustomFields(raw.custom_fields);

    return {
      id: normalizeNoteId(raw.id),
      numeric_id: raw.numeric_id == null ? null : normalizeInteger(raw.numeric_id, 0) || null,
      version: normalizeInteger(raw.version, 1) || 1,
      created_at: normalizeApiTimestamp(raw.created_at),
      updated_at: normalizeApiTimestamp(raw.updated_at),
      start_at: normalizeApiTimestamp(raw.start_at),
      deleted_at: normalizeNullableApiTimestamp(raw.deleted_at),
      deleted_by_user_id: raw.deleted_by_user_id ?? null,
      note_types: createEffectiveNoteTypes(taxonomy.note_types ?? raw.note_types, taxonomy.node_type ?? raw.node_type ?? 'note', raw.color ?? null),
      note_categories: taxonomy.note_categories,
      primary_category: taxonomy.primary_category,
      note_form: taxonomy.note_form,
      note_kind: taxonomy.note_kind ?? raw.note_kind ?? null,
      note_scene: taxonomy.note_scene,
      node_status: taxonomy.node_status ?? raw.node_status ?? null,
      lifecycle_stage: taxonomy.lifecycle_stage,
      weight_mode: raw.weight_mode ?? null,
      private_level: normalizeInteger(raw.private_level, 0),
      completion_progress_expr: completionProgressExpr || null,
      completion_progress: isFiniteNumber(raw.completion_progress)
        ? Math.min(1, Math.max(0, Number(raw.completion_progress)))
        : evaluateCompletionProgressExpr(completionProgressExpr),
      can_edit: Boolean(raw.can_edit),
      access: raw.access ?? null
    };
  })()
});

// Document bodies include pasted images and can approach the site's 50 MiB
// limit. The ordinary API's 10 s budget is too short over the public tunnel.
const NOTE_DOC_REQUEST_TIMEOUT_MS = 120_000;

export async function fetchNoteDoc(noteRef: string): Promise<NoteNode | null> {
  try {
    const response = await api.get(`/note-docs/${encodeURIComponent(noteRef)}`, {
      timeout: NOTE_DOC_REQUEST_TIMEOUT_MS,
    });
    return normalizeNote(response.data);
  } catch (error: any) {
    const status = error?.response?.status;
    if (status === 403 || status === 404) {
      return null;
    }
    throw error;
  }
}

export async function fetchDeletedNotes(): Promise<NoteNode[]> {
  const response = await api.get('/notes/trash');
  return (Array.isArray(response.data) ? response.data : []).map((note: any) => normalizeNote(note));
}

export type NoteDocUpdatePayload = Partial<Pick<
  NoteNode,
  | 'title'
  | 'content'
  | 'weight'
  | 'start_at'
  | 'note_categories'
  | 'primary_category'
  | 'note_form'
  | 'note_scene'
  | 'lifecycle_stage'
  | 'color'
  | 'private_level'
  | 'custom_fields'
>> & {
  base_version?: number;
  expected_fields?: Record<string, unknown>;
  mutation_id?: string;
  client_instance_id?: string;
  completion_progress_expr?: string | null;
}

export async function updateNoteDoc(
  noteRef: string,
  data: NoteDocUpdatePayload
): Promise<NoteNode> {
  const updateData: any = { ...data };
  if (typeof updateData.start_at === 'number' && updateData.start_at > 10000000000) {
    updateData.start_at /= 1000;
  }
  if (typeof updateData.expected_fields?.start_at === 'number' && updateData.expected_fields.start_at > 10000000000) {
    updateData.expected_fields = { ...updateData.expected_fields, start_at: updateData.expected_fields.start_at / 1000 };
  }
  const response = await api.put(`/note-docs/${encodeURIComponent(noteRef)}`, updateData, {
    timeout: NOTE_DOC_REQUEST_TIMEOUT_MS,
  });
  return normalizeNote(response.data);
}

export async function fetchNoteDocAccess(noteRef: string): Promise<NoteDocResourceAccessResponse> {
  const response = await api.get<NoteDocResourceAccessResponse>(`/note-docs/${encodeURIComponent(noteRef)}/access`);
  return normalizeNoteDocAccessResponse(response.data);
}

export async function updateNoteDocAccess(
  noteRef: string,
  grants: NoteDocResourceAccessGrantUpdate[]
): Promise<NoteDocResourceAccessResponse> {
  const response = await api.put<NoteDocResourceAccessResponse>(`/note-docs/${encodeURIComponent(noteRef)}/access`, {
    grants
  });
  return normalizeNoteDocAccessResponse(response.data);
}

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
      .filter(([key, text]) => /^\d{4}-\d{2}$/.test(key) && typeof text === 'string')
      .map(([key, text]) => [key, text.trim()])
      .filter(([, text]) => text)
  );
};

const normalizeCalendarYearTitles = (value: unknown): Record<string, string> => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>)
      .filter(([key, text]) => /^\d{4}$/.test(key) && typeof text === 'string')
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
    areNoteSummaryValuesEqual((left as Record<string, unknown>)[key], value)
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
const cloneNoteForSync = (note: NoteNode): NoteNode => JSON.parse(JSON.stringify(note));
const canUseLocalStorage = () => typeof window !== 'undefined' && typeof window.localStorage !== 'undefined';

const postNoteSyncMessage = (note: NoteNode) => {
  if (typeof window === 'undefined') return;
  const message: NoteSyncMessage = {
    kind: 'note-updated',
    source: NOTE_SYNC_SOURCE_ID,
    note: cloneNoteForSync(note),
    timestamp: Date.now()
  };

  if (typeof BroadcastChannel !== 'undefined') {
    try {
      const channel = new BroadcastChannel(NOTE_SYNC_CHANNEL_NAME);
      channel.postMessage(message);
      channel.close();
    } catch (error) {
      console.warn('Failed to broadcast note sync message:', error);
    }
  }

  if (canUseLocalStorage()) {
    try {
      window.localStorage.setItem(NOTE_SYNC_STORAGE_KEY, JSON.stringify(message));
      window.localStorage.removeItem(NOTE_SYNC_STORAGE_KEY);
    } catch {
      // Ignore storage sync failures; BroadcastChannel or manual refresh can still work.
    }
  }
};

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
  field: kind === 'field' ? 'node_status' : kind === 'relative_month_window' ? 'start_at' : null,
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

export const normalizeNoteProgramMatcher = (value?: Partial<NoteProgramMatcher> | null): NoteProgramMatcher => {
  const kind = value?.kind ?? 'all';
  const base = createNoteProgramMatcher(kind);
  const normalized: NoteProgramMatcher = {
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
  };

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
  lifecycleStage: '',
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
  lifecycleStage: typeof value?.lifecycleStage === 'string'
    ? value.lifecycleStage
    : typeof value?.nodeStatus === 'string'
      ? value.nodeStatus
      : '',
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

  if (normalizedScope.lifecycleStage) {
    rules.push({
      field: 'lifecycle_stage',
      op: 'eq',
      value: normalizedScope.lifecycleStage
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

export const useNoteStore = defineStore('notes', () => {
  const noteMap = ref<Record<string, NoteNode>>({});
  const noteDetailMap = ref<Record<string, NoteNode>>({});
  const edgeMap = ref<Record<string, NoteEdge>>({});

  const noteTouchedAt = ref<Record<string, number>>({});
  const noteDetailTouchedAt = ref<Record<string, number>>({});
  const edgeTouchedAt = ref<Record<string, number>>({});
  const tabNoteListCache = new Map<string, { version: string; notes: NoteNode[] }>();
  const tabEdgeListCache = new Map<string, { version: string; edges: NoteEdge[] }>();

  const pendingRequests = ref(0);
  const loading = computed(() => pendingRequests.value > 0);
  const noteRevision = ref(0);
  const edgeRevision = ref(0);
  let noteSyncChannel: BroadcastChannel | null = null;

  const tabs = ref<TabState[]>([getPresetNoteView('calendar')!]);
  const virtualTabs = ref<Record<string, TabState>>({});
  const activeTabId = ref('calendar');
  let workspaceStorageKey: string | null = null;
  watch([tabs, activeTabId], () => {
    if (!workspaceStorageKey || !canUseLocalStorage()) return;
    try {
      window.localStorage.setItem(workspaceStorageKey, JSON.stringify({ version: 1, tabs: tabs.value, activeTabId: activeTabId.value }));
    } catch { /* A storage failure must not prevent opening or closing a view. */ }
  }, { deep: true, flush: 'sync' });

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

      if (parsed.version !== NOTE_TAB_VIEW_STATE_STORAGE_VERSION || !parsed.tabs || typeof parsed.tabs !== 'object' || Array.isArray(parsed.tabs)) {
        window.localStorage.removeItem(NOTE_TAB_VIEW_STATE_STORAGE_KEY);
        return {};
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

  const persistedTabViewStates = ref<Record<string, Record<string, any>>>(loadPersistedTabViewStates());

  const persistTabViewStates = () => {
    if (!canUseLocalStorage()) return;

    try {
      window.localStorage.setItem(
        NOTE_TAB_VIEW_STATE_STORAGE_KEY,
        JSON.stringify({
          version: NOTE_TAB_VIEW_STATE_STORAGE_VERSION,
          tabs: persistedTabViewStates.value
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
    const value = persistedTabViewStates.value[tabId];
    return value ? cloneViewState(value) : null;
  };

  const saveTabViewState = (tabId: string, viewState: Record<string, any>) => {
    persistedTabViewStates.value[tabId] = cloneViewState(viewState);
    persistTabViewStates();
  };

  const removePersistedTabViewState = (tabId: string) => {
    if (!(tabId in persistedTabViewStates.value)) return;
    delete persistedTabViewStates.value[tabId];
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

  const tabSessions = ref<Record<string, TabSession>>(
    Object.fromEntries(tabs.value.map(tab => [tab.id, createTabSession(tab)]))
  );

  /** The host supplies the account-scoped key; virtual consumers keep their own sessions. */
  const restoreWorkspace = (storageKey: string, initialViewId = 'calendar') => {
    if (workspaceStorageKey === storageKey) return;
    let saved: unknown;
    try { saved = canUseLocalStorage() ? JSON.parse(window.localStorage.getItem(storageKey) || 'null') : null; } catch { saved = null; }
    const restored = restoreNoteWorkspaceTabs(saved, initialViewId);
    workspaceStorageKey = storageKey;
    const incoming = new Set(restored.tabs.map(tab => tab.id));
    for (const tab of tabs.value) if (!incoming.has(tab.id)) {
      delete tabSessions.value[tab.id]; tabNoteListCache.delete(tab.id); tabEdgeListCache.delete(tab.id);
    }
    tabs.value = restored.tabs;
    activeTabId.value = restored.activeTabId;
    tabs.value.forEach(tab => ensureTabSession(tab.id));
    pruneCaches();
  };

  const bumpPending = (delta: number) => {
    pendingRequests.value = Math.max(0, pendingRequests.value + delta);
  };

  const touchNotes = (ids: string[]) => {
    const now = Date.now();
    ids.forEach(id => {
      noteTouchedAt.value[id] = now;
    });
  };

  const touchNoteDetails = (ids: string[]) => {
    const now = Date.now();
    ids.forEach(id => {
      noteDetailTouchedAt.value[id] = now;
    });
  };

  const touchEdges = (ids: string[]) => {
    const now = Date.now();
    ids.forEach(id => {
      edgeTouchedAt.value[id] = now;
    });
  };

  const pruneNoteSummaryCache = () => {
    const noteIds = Object.keys(noteMap.value);
    if (noteIds.length <= NOTE_SUMMARY_CACHE_LIMIT) return;

    const pinnedIds = new Set(
      Object.values(tabSessions.value).flatMap(session => session.noteIds)
    );

    const removableIds = noteIds
      .filter(id => !pinnedIds.has(id))
      .sort((a, b) => (noteTouchedAt.value[a] || 0) - (noteTouchedAt.value[b] || 0));

    const overflow = noteIds.length - NOTE_SUMMARY_CACHE_LIMIT;
    removableIds.slice(0, overflow).forEach(id => {
      delete noteMap.value[id];
      delete noteTouchedAt.value[id];
      delete noteDetailMap.value[id];
      delete noteDetailTouchedAt.value[id];
    });
  };

  const pruneNoteDetailCache = () => {
    const detailIds = Object.keys(noteDetailMap.value);
    if (detailIds.length <= NOTE_DETAIL_CACHE_LIMIT) return;

    const pinnedIds = new Set(
      Object.values(tabSessions.value).flatMap(session => session.noteIds)
    );

    const removableIds = detailIds
      .filter(id => !pinnedIds.has(id))
      .sort((a, b) => (noteDetailTouchedAt.value[a] || 0) - (noteDetailTouchedAt.value[b] || 0));

    const overflow = detailIds.length - NOTE_DETAIL_CACHE_LIMIT;
    removableIds.slice(0, overflow).forEach(id => {
      delete noteDetailMap.value[id];
      delete noteDetailTouchedAt.value[id];
    });
  };

  const pruneEdgeCache = () => {
    const edgeIds = Object.keys(edgeMap.value);
    if (edgeIds.length <= EDGE_CACHE_LIMIT) return;

    const pinnedIds = new Set(
      Object.values(tabSessions.value).flatMap(session => session.edgeIds)
    );

    const removableIds = edgeIds
      .filter(id => !pinnedIds.has(id))
      .sort((a, b) => (edgeTouchedAt.value[a] || 0) - (edgeTouchedAt.value[b] || 0));

    const overflow = edgeIds.length - EDGE_CACHE_LIMIT;
    removableIds.slice(0, overflow).forEach(id => {
      delete edgeMap.value[id];
      delete edgeTouchedAt.value[id];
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
      if (!areNoteSummariesEqual(noteMap.value[key], summary)) {
        noteMap.value[key] = {
          ...noteMap.value[key],
          ...summary
        };
        changed = true;
      }
      ids.push(key);
    });
    if (changed) noteRevision.value += 1;
    touchNotes(ids);
    return ids;
  };

  const mergeNoteDetails = (incomingNotes: NoteNode[]) => {
    const ids: string[] = [];
    incomingNotes.forEach(note => {
      const key = normalizeNoteKey(note.id);
      const existing = noteDetailMap.value[key];
      noteDetailMap.value[key] = {
        ...existing,
        ...note,
        inherited_fields: note.inherited_fields ?? existing?.inherited_fields
      };
      ids.push(key);
    });
    touchNoteDetails(ids);
    return ids;
  };

  const mergeEdges = (incomingEdges: NoteEdge[]) => {
    const ids: string[] = [];
    let changed = false;
    incomingEdges.forEach(edge => {
      if (!areNoteEdgesEqual(edgeMap.value[edge.id], edge)) {
        edgeMap.value[edge.id] = edge;
        changed = true;
      }
      ids.push(edge.id);
    });
    if (changed) edgeRevision.value += 1;
    touchEdges(ids);
    return ids;
  };

  const mergeNoteDetailAndPrune = (note: NoteNode) => {
    const key = normalizeNoteKey(note.id);
    const summary = stripNoteDetail(note);
    if (areNoteSummariesEqual(noteMap.value[key], summary)) {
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

    if (typeof BroadcastChannel !== 'undefined' && !noteSyncChannel) {
      try {
        noteSyncChannel = new BroadcastChannel(NOTE_SYNC_CHANNEL_NAME);
        noteSyncChannel.onmessage = event => handleNoteSyncMessage(event.data);
      } catch (error) {
        console.warn('Failed to listen for note sync messages:', error);
      }
    }

    window.addEventListener('storage', event => {
      if (event.key !== NOTE_SYNC_STORAGE_KEY || !event.newValue) return;
      try {
        handleNoteSyncMessage(JSON.parse(event.newValue));
      } catch {
        // Ignore malformed sync payloads from older tabs.
      }
    });
  };

  setupNoteSyncListener();

  const getTabById = (tabId: string) => tabs.value.find(tab => tab.id === tabId) ?? virtualTabs.value[tabId] ?? null;

  const ensureTabSession = (tabId: string) => {
    const tab = getTabById(tabId);
    if (!tab) return null;

    if (!tabSessions.value[tabId]) {
      tabSessions.value[tabId] = createTabSession(tab);
    }

    if (tab.type === 'planet') {
      tabSessions.value[tabId].viewState = {
        ...tabSessions.value[tabId].viewState,
        targetNoteId: tab.data?.noteId ?? null,
        graphMode: tab.data?.mode ?? 'planetary'
      };
      saveTabViewState(tabId, tabSessions.value[tabId].viewState);
    }

    return tabSessions.value[tabId];
  };

  const getTabSession = (tabId: string) => ensureTabSession(tabId);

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
  };

  const updateTabViewState = (tabId: string, patch: Record<string, any>) => {
    const session = ensureTabSession(tabId);
    if (!session) return;

    session.viewState = {
      ...session.viewState,
      ...patch
    };
    saveTabViewState(tabId, session.viewState);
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
    }

    const visibleNoteIds = new Set(session.noteIds);
    const missingEdgeIds = Object.values(edgeMap.value)
      .filter(edge => visibleNoteIds.has(noteKey(edge.source_id)) && visibleNoteIds.has(noteKey(edge.target_id)))
      .map(edge => edge.id)
      .filter(edgeId => !session.edgeIds.includes(edgeId));

    if (missingEdgeIds.length > 0) {
      session.edgeIds = [...missingEdgeIds, ...session.edgeIds];
      session.dataVersion += 1;
      session.edgeDataVersion += 1;
      tabEdgeListCache.delete(tabId);
    }

    pruneCaches();
  };

  const getNoteSummaryById = (id: NoteRef) => {
    return noteMap.value[normalizeNoteKey(id)];
  };

  const getNoteById = (id: NoteRef) => {
    const key = normalizeNoteKey(id);
    const summary = noteMap.value[key];
    const detail = noteDetailMap.value[key];
    if (!summary && !detail) return undefined;

    return detail ? { ...summary, ...detail } : summary;
  };

  const getEdgeById = (id: string) => edgeMap.value[id];

  const getTabNotes = (tabId: string) => {
    const session = ensureTabSession(tabId);
    if (!session) return [] as NoteNode[];

    const version = `${session.noteDataVersion}:${noteRevision.value}`;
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

    const version = `${session.edgeDataVersion}:${edgeRevision.value}`;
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
    if (!workspaceStorageKey) {
      let token: string | null = null;
      try { token = canUseLocalStorage() ? window.localStorage.getItem('token') : null; } catch { /* Optional storage. */ }
      restoreWorkspace(noteWorkspaceStorageKey(noteWorkspaceOwner(undefined, token)));
    }
    const existing = tabs.value.find(t => t.id === tab.id);
    if (existing) {
      activeTabId.value = existing.id;
      if (tab.data) {
        existing.data = tab.data;
      }
      ensureTabSession(existing.id);
      return;
    }

    tabs.value.push(tab);
    ensureTabSession(tab.id);
    activeTabId.value = tab.id;
  };

  const ensureVirtualTab = (tab: TabState) => {
    const existingMainTab = tabs.value.find(item => item.id === tab.id);
    if (existingMainTab) {
      ensureTabSession(existingMainTab.id);
      return;
    }

    virtualTabs.value[tab.id] = tab;
    ensureTabSession(tab.id);
  };

  const removeTab = (tabId: string) => {
    const index = tabs.value.findIndex(t => t.id === tabId);
    if (index === -1) return;

    const tabToRemove = tabs.value[index];
    if (!tabToRemove.closable) return;

    tabs.value.splice(index, 1);
    delete tabSessions.value[tabId];
    tabNoteListCache.delete(tabId);
    tabEdgeListCache.delete(tabId);
    // Closing a preset view preserves its filters/date range for reopening.
    if (!getPresetNoteView(tabId)) removePersistedTabViewState(tabId);

    if (activeTabId.value === tabId) {
      activeTabId.value = (tabs.value[index] ?? tabs.value[index - 1])?.id ?? '';
    }

    pruneCaches();
  };

  const setActiveTab = (tabId: string) => {
    if (tabs.value.find(t => t.id === tabId)) {
      activeTabId.value = tabId;
      ensureTabSession(tabId);
    } else {
      const preset = getPresetNoteView(tabId);
      if (preset) addTab(preset);
    }
  };

  const queryNotesForTab = async (tabId: string, request: NoteQueryRequest) => {
    const session = ensureTabSession(tabId);
    if (!session) return null;

    const requestVersion = session.requestVersion + 1;
    session.requestVersion = requestVersion;
    session.loading = true;
    bumpPending(1);
    try {
      const response = await api.post('/notes/query', request);
      const data = response.data as NoteQueryResponse;
      if (session.requestVersion !== requestVersion) return null;
      return applyQueryResponseToTab(tabId, request, data);
    } catch (error) {
      if (session.requestVersion !== requestVersion) return null;
      console.error('Failed to fetch notes or edges:', error);
      ElMessage.error('获取数据失败');
      return null;
    } finally {
      if (session.requestVersion === requestVersion) {
        session.loading = false;
      }
      bumpPending(-1);
    }
  };

  const queryNoteProgramForTab = async (
    tabId: string,
    request: NoteProgramRequest,
    options: { suppressErrorToast?: boolean } = {}
  ) => {
    const session = ensureTabSession(tabId);
    if (!session) return null;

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
          limit: request.limit ?? null,
          includeCustomFields: request.include_custom_fields ?? false,
          includeEdges: request.include_edges ?? true,
        });
      }
      const requestStartedAt = perfEnabled ? now() : 0;
      const response = await api.post('/notes/query-program', request);
      const data = response.data as NoteProgramResponse;
      if (perfEnabled) {
        markBootPerf('notes.query-program.response', {
          tabId,
          duration: Math.round((now() - requestStartedAt) * 10) / 10,
          nodes: data.nodes.length,
          edges: data.edges.length,
        });
      }
      if (session.requestVersion !== requestVersion) return null;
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
      if (session.requestVersion !== requestVersion) return null;
      console.error('Failed to run note program:', error);
      if (!options.suppressErrorToast) {
        ElMessage.error('执行筛选程序失败');
      }
      return null;
    } finally {
      if (session.requestVersion === requestVersion) {
        session.loading = false;
      }
      bumpPending(-1);
    }
  };

  const queryNoteCalendarSummaryForTab = async (tabId: string, request: NoteCalendarSummaryRequest) => {
    const session = ensureTabSession(tabId);
    if (!session) return null;

    const requestVersion = session.requestVersion + 1;
    session.requestVersion = requestVersion;
    session.loading = true;
    bumpPending(1);
    try {
      const response = await api.post('/notes/query-program/calendar-summary', request);
      const data = response.data as NoteCalendarSummaryResponse;
      if (session.requestVersion !== requestVersion) return null;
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
      if (session.requestVersion !== requestVersion) return null;
      console.error('Failed to run note calendar summary:', error);
      return null;
    } finally {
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
    const key = normalizeNoteKey(id);
    const cached = noteDetailMap.value[key];
    if (!options.force && cached?.content !== undefined) {
      touchNoteDetails([key]);
      return getNoteById(id) || cached;
    }

    const pending = noteDetailRequests.get(key);
    if (!options.force && pending) return pending;
    const request = (async () => {
      bumpPending(1);
      try {
        const response = await requestNoteDetail(() => api.get(`/notes/${encodeURIComponent(noteKey(id))}`));
        const detailedNote = normalizeNote(response.data);
        return mergeNoteDetailAndPrune(detailedNote);
      } catch (error) {
        console.error('Failed to fetch note detail:', error);
        if (!options.silent) ElMessage.error('获取节点内容失败');
        return null;
      } finally {
        bumpPending(-1);
      }
    })();
    noteDetailRequests.set(key, request);
    try { return await request; }
    finally { if (noteDetailRequests.get(key) === request) noteDetailRequests.delete(key); }
  };

  const fetchNoteDocDetail = async (noteRef: string, options: { throwOnError?: boolean } = {}) => {
    bumpPending(1);
    try {
      const detail = await fetchNoteDoc(noteRef);
      if (!detail) return null;
      return mergeNoteDetailAndPrune(detail);
    } catch (error) {
      console.error('Failed to fetch note doc detail:', error);
      if (options.throwOnError) throw error;
      ElMessage.error('获取文档失败');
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

  const createNote = async (
    title: string,
    content: string,
    weight: number = NOTE_WEIGHT_DEFAULT,
    start_at?: number,
    node_type: string | null = 'note',
    node_status: string | null = 'idea',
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
    lifecycle_stage: string | null = NOTE_LIFECYCLE_STAGE_DEFAULT,
    completion_progress_expr: string | null = null,
    format_type: NoteBodyFormat = 'html'
  ) => {
    bumpPending(1);
    try {
      const taxonomy = note_categories.length > 0 || primary_category === null || primary_category !== NOTE_CATEGORY_DEFAULT || note_form !== NOTE_FORM_DEFAULT || note_scene !== (note_kind ?? NOTE_SCENE_DEFAULT) || lifecycle_stage !== (node_status ?? NOTE_LIFECYCLE_STAGE_DEFAULT)
        ? deriveLegacySemanticsFromTaxonomy(
          note_categories,
          primary_category ?? (note_categories.length ? NOTE_CATEGORY_DEFAULT : null),
          note_form ?? NOTE_FORM_DEFAULT,
          note_scene ?? note_kind ?? NOTE_SCENE_DEFAULT,
          lifecycle_stage ?? node_status ?? NOTE_LIFECYCLE_STAGE_DEFAULT
        )
        : {
          ...deriveNoteTaxonomyFromLegacy(
            note_types,
            node_type ?? 'note',
            note_kind ?? NOTE_SCENE_DEFAULT,
            node_status ?? NOTE_LIFECYCLE_STAGE_DEFAULT
          ),
          note_types,
          node_type,
          note_kind,
          node_status
        };
      const data: any = {
        title,
        content: format_type === 'plate' && !content ? emptyPlateContent() : content,
        format_type,
        weight,
        node_type: taxonomy.node_type ?? node_type,
        note_types: taxonomy.note_types ?? note_types,
        note_categories: taxonomy.note_categories,
        primary_category: taxonomy.primary_category,
        note_form: taxonomy.note_form,
        note_kind: taxonomy.note_kind ?? note_kind,
        note_scene: taxonomy.note_scene,
        node_status: taxonomy.node_status ?? node_status,
        lifecycle_stage: taxonomy.lifecycle_stage,
        color,
        weight_mode,
        custom_fields,
        completion_progress_expr,
        private_level: normalizeInteger(private_level, 0)
      };
      if (start_at !== undefined) data.start_at = start_at / 1000;

      const response = await api.post('/notes/', data);
      const newNote = normalizeNote(response.data);
      return mergeNoteDetailAndPrune(newNote);
    } catch (error) {
      console.error('Failed to create note:', error);
      ElMessage.error('创建任务失败');
      return null;
    } finally {
      bumpPending(-1);
    }
  };

  /** New document callers select a body format independently of node taxonomy.
   * Keep the historical positional createNote API for existing integrations. */
  const createDocument = (document: {
    title: string; format: 'html' | 'plate'; content?: string; startAt?: number;
  }) => createNote(document.title, document.content ?? '', undefined, document.startAt,
    'note', 'idea', [], 0, null, null, 'note', [], [], null,
    undefined, undefined, undefined, null, document.format);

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
      node_status?: string | null;
      lifecycle_stage?: string | null;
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
    options: { silent?: boolean; throwOnError?: boolean } = {}
  ) => {
    bumpPending(1);
    try {
      const updateData: any = { ...data };
      if (data.start_at !== undefined) updateData.start_at = data.start_at / 1000;
      if (typeof data.expected_fields?.start_at === 'number' && data.expected_fields.start_at > 10000000000) {
        updateData.expected_fields = { ...data.expected_fields, start_at: data.expected_fields.start_at / 1000 };
      }
      if (data.private_level !== undefined) updateData.private_level = normalizeInteger(data.private_level, 0);

      const response = await api.put(`/notes/${encodeURIComponent(noteKey(id))}`, updateData);
      const updatedNote = normalizeNote(response.data);
      const mergedNote = mergeNoteDetailAndPrune(updatedNote);
      postNoteSyncMessage(mergedNote);
      return mergedNote;
    } catch (error) {
      console.error('Failed to update note:', error);
      if (options.throwOnError || (axios.isAxiosError(error) && error.response?.status === 409)) {
        throw error;
      }
      if (!options.silent) ElMessage.error('保存任务失败');
      return null;
    } finally {
      bumpPending(-1);
    }
  };

  const updateNoteDocDetail = async (
    noteRef: string,
    data: NoteDocUpdatePayload
  ) => {
    bumpPending(1);
    try {
      const updatedNote = await updateNoteDoc(noteRef, data);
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
    bumpPending(1);
    try {
      const response = await api.post('/notes/batch-update', request);
      const data = response.data as NoteBatchUpdateResponse;
      const updatedNotes = (data.notes || []).map((note: any) => normalizeNote(note));
      mergeNoteSummaries(updatedNotes);
      patchNoteDetails(noteDetailMap.value, updatedNotes);
      pruneCaches();
      return {
        ...data,
        notes: updatedNotes
      };
    } catch (error) {
      console.error('Failed to batch update notes:', error);
      ElMessage.error('批量更新失败');
      return null;
    } finally {
      bumpPending(-1);
    }
  };

  const deleteNote = async (id: NoteRef) => {
    bumpPending(1);
    try {
      const key = normalizeNoteKey(id);
      await api.delete(`/notes/${encodeURIComponent(key)}`);

      delete noteMap.value[key];
      delete noteTouchedAt.value[key];
      delete noteDetailMap.value[key];
      delete noteDetailTouchedAt.value[key];

      const removedEdgeIds = Object.values(edgeMap.value)
        .filter(edge => noteKey(edge.source_id) === key || noteKey(edge.target_id) === key)
        .map(edge => edge.id);

      removedEdgeIds.forEach(edgeId => {
        delete edgeMap.value[edgeId];
        delete edgeTouchedAt.value[edgeId];
      });

      noteRevision.value += 1;
      if (removedEdgeIds.length > 0) {
        edgeRevision.value += 1;
      }

      const removedEdgeIdSet = new Set(removedEdgeIds);
      Object.entries(tabSessions.value).forEach(([tabId, session]) => {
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
      ElMessage.error('删除节点失败');
      return false;
    } finally {
      bumpPending(-1);
    }
  };

  const restoreNote = async (id: NoteRef) => {
    bumpPending(1);
    try {
      const response = await api.post(`/notes/${encodeURIComponent(noteKey(id))}/restore`);
      const restoredNote = normalizeNote(response.data);
      return mergeNoteDetailAndPrune(restoredNote);
    } catch (error) {
      console.error('Failed to restore note:', error);
      ElMessage.error('恢复节点失败');
      return null;
    } finally {
      bumpPending(-1);
    }
  };

  const createEdge = async (
    sourceId: NoteRef,
    targetId: NoteRef,
    sourceHandle?: string,
    targetHandle?: string
  ) => {
    bumpPending(1);
    try {
      const response = await api.post('/notes/edges/', {
        source_id: sourceId,
        target_id: targetId,
        source_handle: sourceHandle,
        target_handle: targetHandle
      });
      const newEdge = normalizeEdge(response.data);
      mergeEdges([newEdge]);

      Object.values(tabSessions.value).forEach(session => {
        const visibleNotes = new Set(session.noteIds);
        if (visibleNotes.has(noteKey(sourceId)) && visibleNotes.has(noteKey(targetId)) && !session.edgeIds.includes(newEdge.id)) {
          session.edgeIds = [...session.edgeIds, newEdge.id];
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
    bumpPending(1);
    try {
      const sourceKey = noteKey(sourceId);
      const targetKey = noteKey(targetId);
      await api.delete(`/notes/edges/?source=${encodeURIComponent(sourceKey)}&target=${encodeURIComponent(targetKey)}`);

      const removedEdgeIds = Object.values(edgeMap.value)
        .filter(edge => noteKey(edge.source_id) === sourceKey && noteKey(edge.target_id) === targetKey)
        .map(edge => edge.id);

      removedEdgeIds.forEach(edgeId => {
        delete edgeMap.value[edgeId];
        delete edgeTouchedAt.value[edgeId];
      });

      Object.values(tabSessions.value).forEach(session => {
        session.edgeIds = session.edgeIds.filter(edgeId => !removedEdgeIds.includes(edgeId));
      });

      return true;
    } catch (error) {
      console.error('Failed to delete edge:', error);
      return false;
    } finally {
      bumpPending(-1);
    }
  };

  const aiCategorizeNote = async (id: NoteRef) => {
    const [
      { useUserStore },
      { useAiProviderStore },
      { useAiAppStore },
    ] = await Promise.all([
      import('@/store/userStore'),
      import('@/store/aiProviderStore'),
      import('@/store/aiAppStore'),
    ]);
    const userStore = useUserStore();
    const aiProviderStore = useAiProviderStore();
    const aiAppStore = useAiAppStore();

    if (
      aiProviderStore.providers.length === 0
      || aiProviderStore.loadedForAuthState !== userStore.isAuthenticated
    ) {
      await aiProviderStore.loadProviders(userStore.isAuthenticated);
    }
    if (aiAppStore.loadedForAuthState !== userStore.isAuthenticated) {
      await aiAppStore.loadAppConfigs(userStore.isAuthenticated);
    }

    const appConfig = aiAppStore.getAppConfig('note-taxonomy');
    if (!appConfig.enabled) {
      ElMessage.warning('“笔记分类”应用当前已停用');
      return null;
    }

    const providerId = appConfig.provider || aiProviderStore.defaultProviderId || 'ollama';
    const providerMeta = aiProviderStore.getProviderById(providerId);
    if (!providerMeta) {
      ElMessage.error('当前 AI 应用绑定的来源不存在');
      return null;
    }

    const providerConfig = aiProviderStore.getProviderConfig(providerId);
    const effectiveBaseUrl = providerConfig.baseUrl.trim() || providerMeta.base_url.trim();
    if (!effectiveBaseUrl) {
      ElMessage.error(`请先在 AI 配置里为“${providerMeta.label}”填写地址`);
      return null;
    }

    if (providerMeta.requires_api_key && !aiProviderStore.hasEffectiveApiKey(providerId)) {
      const keyLabel = providerId.trim().toLowerCase() === 'ollama' ? '访问 Key' : 'API Key';
      ElMessage.error(`请先在 AI 配置里为“${providerMeta.label}”保存${keyLabel}，再使用“笔记分类”`);
      return null;
    }

    if (!aiProviderStore.hasEffectiveConnection(providerId)) {
      ElMessage.error(`AI 来源“${providerMeta.label}”尚未配置完成`);
      return null;
    }

    const modelName = appConfig.model.trim() || aiProviderStore.getEffectiveModel(providerId).trim();
    if (!modelName) {
      ElMessage.error('请先为“笔记分类”选择模型');
      return null;
    }

    const connectionPayload = aiProviderStore.buildConnectionPayload(providerId);

    bumpPending(1);
    try {
      const response = await api.post(`/notes/${encodeURIComponent(id)}/ai-categorize`, {
        ...connectionPayload,
        model: modelName,
      } satisfies AiNoteCategorizeRequest);

      const payload = response.data as {
        app: string;
        provider: string;
        model: string;
        summary: string;
        note: unknown;
      };
      const updatedNote = normalizeNote(payload.note);
      const mergedNote = mergeNoteDetailAndPrune(updatedNote);
      postNoteSyncMessage(mergedNote);
      return {
        app: String(payload.app || 'note-taxonomy'),
        provider: String(payload.provider || providerId),
        model: String(payload.model || modelName),
        summary: typeof payload.summary === 'string' ? payload.summary : '',
        note: mergedNote,
      } satisfies AiNoteCategorizeResponse;
    } catch (error) {
      console.error('Failed to categorize note with AI:', error);
      const maybeError = error as {
        response?: {
          data?: {
            detail?: string;
            message?: string;
          };
        };
        message?: string;
      };
      ElMessage.error(
        maybeError.response?.data?.detail
        || maybeError.response?.data?.message
        || maybeError.message
        || 'AI 分类失败'
      );
      return null;
    } finally {
      bumpPending(-1);
    }
  };

  return {
    loading,
    noteRevision,
    edgeRevision,
    tabs,
    activeTabId,
    tabSessions,
    addTab,
    ensureVirtualTab,
    removeTab,
    setActiveTab,
    restoreWorkspace,
    getTabSession,
    updateTabViewState,
    applyLocalNoteDraft,
    getTabNotes,
    getTabEdges,
    getNoteById,
    queryNotesForTab,
    queryNoteProgramForTab,
    queryNoteCalendarSummaryForTab,
    applyQueryResponseToTab,
    fetchNotesForTab,
    fetchNoteDetail,
    fetchNoteDocDetail,
    fetchConnectedComponentForTab,
    createNote,
    createDocument,
    updateNote,
    updateNoteDocDetail,
    aiCategorizeNote,
    batchUpdateNotes,
    deleteNote,
    restoreNote,
    createEdge,
    deleteEdge,
    addNoteToTab,
    clearTabData
  };
});
