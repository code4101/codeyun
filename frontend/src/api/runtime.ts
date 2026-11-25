import api, { getDeviceEntryPath } from '@/api';

export type RuntimeKind = 'service' | 'job';
export type RuntimeSource = 'command' | 'builtin';

export interface SchedulePolicy {
  enabled?: boolean;
  trigger?: Record<string, any>;
  action?: Record<string, any>;
  concurrency?: Record<string, any>;
  outcome?: Record<string, any>;
}

export interface ScheduleStatus {
  next_run_at?: string | null;
  configured?: boolean;
}

export interface RuntimeGroup {
  id: string;
  kind: RuntimeKind;
  title: string;
  queue_key?: string | null;
  is_default?: boolean;
}

export interface RuntimeItem {
  id: string;
  key: string;
  kind: RuntimeKind;
  source: RuntimeSource;
  group_id: string;
  group_title: string;
  title: string;
  description?: string | null;
  command?: string;
  cwd?: string | null;
  runtime_kind?: RuntimeKind | null;
  schedule?: string | null;
  schedule_policy?: SchedulePolicy | null;
  schedule_state?: Record<string, any> | null;
  schedule_status?: ScheduleStatus | null;
  schedule_label?: string;
  next_run_at?: string | null;
  timeout?: number | null;
  timeout_policy?: 'none' | 'terminate' | string;
  timeout_seconds?: number | null;
  schedule_kind?: 'manual' | 'cron' | 'dynamic' | string;
  concurrency_scope?: 'unit' | 'group' | string;
  concurrency_key?: string | null;
  overlap_policy?: 'replace' | 'queue' | 'skip' | string;
  queue_key?: string | null;
  policy?: Record<string, any>;
  order?: number;
  enabled?: boolean;
  active: boolean;
  status: Record<string, any>;
  actions: string[];
  action_labels?: Record<string, string>;
  action_descriptions?: Record<string, string>;
  action_success_messages?: Record<string, string>;
  action_error_messages?: Record<string, string>;
  raw: Record<string, any>;
  actionLoading?: boolean;
  toggleLoading?: boolean;
}

export interface RuntimeQueueSnapshot {
  is_idle: boolean;
  running: Record<string, any> | null;
  pending: Record<string, any>[];
  recent: Record<string, any>[];
}

export interface RuntimeStatusResponse {
  device_id: string;
  device: Record<string, any>;
  groups: RuntimeGroup[];
  items: RuntimeItem[];
  queue: RuntimeQueueSnapshot | null;
  runner_running: boolean;
  next_wake_at: string | null;
  runner_error?: string | null;
}

export interface RuntimeJobCatalogItem {
  key: string;
  title: string;
  category: string;
  description?: string;
  schedule_label?: string;
  retry_policy?: string;
  added: boolean;
}

export interface RuntimeJobCatalogResponse {
  items: RuntimeJobCatalogItem[];
}

export interface RuntimeItemLogsResponse {
  source: RuntimeSource;
  key: string;
  active?: boolean;
  kind?: RuntimeKind | string;
  title: string;
  description?: string | null;
  command?: string;
  cwd?: string | null;
  schedule?: string | null;
  schedule_label?: string;
  next_run_at?: string | null;
  timeout?: number | null;
  status: Record<string, any>;
  action_labels?: Record<string, string>;
  action_descriptions?: Record<string, string>;
  action_success_messages?: Record<string, string>;
  action_error_messages?: Record<string, string>;
  records: Record<string, any>[];
  logs: string[];
}

export interface RuntimeSystemMetricSample {
  sampled_at: number;
  cpu_percent: number;
  memory_percent: number;
  memory_used: number;
  memory_available: number;
  memory_total: number;
}

export interface RuntimeSystemMetricsResponse {
  device_id: string;
  interval_seconds: number;
  retention_seconds: number;
  history_hours: number;
  latest: RuntimeSystemMetricSample | null;
  samples: RuntimeSystemMetricSample[];
}

export const fetchRuntimeStatus = async (entryId: string, signal?: AbortSignal): Promise<RuntimeStatusResponse> => {
  const response = await api.get(getDeviceEntryPath(entryId, '/runtime/status'), { signal });
  return response.data;
};

export const fetchRuntimeJobCatalog = async (entryId: string, signal?: AbortSignal): Promise<RuntimeJobCatalogResponse> => {
  const response = await api.get(getDeviceEntryPath(entryId, '/runtime/jobs/catalog'), { signal });
  return response.data;
};

export const fetchRuntimeSystemMetrics = async (
  entryId: string,
  params: { hours?: number; limit?: number } = {},
  signal?: AbortSignal,
): Promise<RuntimeSystemMetricsResponse> => {
  const response = await api.get(getDeviceEntryPath(entryId, '/runtime/system-metrics'), { params, signal });
  return response.data;
};

export const triggerRuntimeJob = async (entryId: string, jobKey: string, signal?: AbortSignal) => {
  const response = await api.post(getDeviceEntryPath(entryId, `/runtime/jobs/${encodeURIComponent(jobKey)}/trigger`), undefined, { signal });
  return response.data;
};

export const addRuntimeJob = async (entryId: string, jobKey: string, signal?: AbortSignal) => {
  const response = await api.post(getDeviceEntryPath(entryId, `/runtime/jobs/${encodeURIComponent(jobKey)}/add`), undefined, { signal });
  return response.data;
};

export const triggerRuntimeItem = async (entryId: string, source: RuntimeSource, itemKey: string, signal?: AbortSignal) => {
  const response = await api.post(
    getDeviceEntryPath(entryId, `/runtime/items/${encodeURIComponent(source)}/${encodeURIComponent(itemKey)}/trigger`), undefined, { signal },
  );
  return response.data;
};

export const stopRuntimeItem = async (entryId: string, source: RuntimeSource, itemKey: string, signal?: AbortSignal) => {
  const response = await api.post(
    getDeviceEntryPath(entryId, `/runtime/items/${encodeURIComponent(source)}/${encodeURIComponent(itemKey)}/stop`), undefined, { signal },
  );
  return response.data;
};

export const runRuntimeItemAction = async (
  entryId: string,
  source: RuntimeSource,
  itemKey: string,
  actionKey: string,
  signal?: AbortSignal,
) => {
  const response = await api.post(
    getDeviceEntryPath(
      entryId,
      `/runtime/items/${encodeURIComponent(source)}/${encodeURIComponent(itemKey)}/actions/${encodeURIComponent(actionKey)}`
    ), undefined, { signal },
  );
  return response.data;
};

export const configureRuntimeItemAutostart = async (
  entryId: string,
  source: RuntimeSource,
  itemKey: string,
  enabled: boolean,
  signal?: AbortSignal,
) => {
  const response = await api.post(
    getDeviceEntryPath(entryId, `/runtime/items/${encodeURIComponent(source)}/${encodeURIComponent(itemKey)}/autostart`),
    { enabled }, { signal },
  );
  return response.data;
};

export const fetchRuntimeItemLogs = async (
  entryId: string,
  source: RuntimeSource,
  itemKey: string,
  lines = 500,
  signal?: AbortSignal,
): Promise<RuntimeItemLogsResponse> => {
  const response = await api.get(
    getDeviceEntryPath(entryId, `/runtime/items/${encodeURIComponent(source)}/${encodeURIComponent(itemKey)}/logs`),
    { params: { n: lines }, signal }
  );
  return response.data;
};

export const toggleRuntimeJob = async (entryId: string, jobKey: string, enabled: boolean) => {
  const response = await api.post(getDeviceEntryPath(entryId, `/runtime/jobs/${encodeURIComponent(jobKey)}/toggle`), { enabled });
  return response.data;
};

export const configureRuntimeJobSchedule = async (
  entryId: string,
  jobKey: string,
  schedulePolicy: SchedulePolicy | null,
  nextRunAt?: string | null,
  signal?: AbortSignal,
) => {
  const payload: Record<string, any> = { schedule_policy: schedulePolicy };
  if (nextRunAt !== undefined) payload.next_run_at = nextRunAt;
  const response = await api.post(
    getDeviceEntryPath(entryId, `/runtime/jobs/${encodeURIComponent(jobKey)}/schedule`),
    payload, { signal },
  );
  return response.data;
};

export const deleteRuntimeJob = async (entryId: string, jobKey: string, signal?: AbortSignal) => {
  const response = await api.delete(getDeviceEntryPath(entryId, `/runtime/jobs/${encodeURIComponent(jobKey)}`), { signal });
  return response.data;
};

export const resetRuntimeJobSchedule = async (entryId: string, jobKey: string) => {
  const response = await api.post(getDeviceEntryPath(entryId, `/runtime/jobs/${encodeURIComponent(jobKey)}/reset-schedule`));
  return response.data;
};
