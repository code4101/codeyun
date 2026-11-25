import api from '@/api';

export interface OrphanImage {
  filename: string;
  device_file_id: number | null;
  size: number;
  mtime: number;
  url: string;
}

export interface StorageStats {
  total_count: number;
  total_size: number;
  orphan_count: number;
  orphan_size: number;
}

export interface OrphanImageResponse {
  stats: StorageStats;
  orphans: OrphanImage[];
}

export const fetchOrphanImages = async (signal?: AbortSignal): Promise<OrphanImageResponse> => {
  const response = await api.get('/admin/images/orphans', { signal });
  return response.data;
};

export const deleteOrphanImages = async (filenames: string[], signal?: AbortSignal): Promise<{ deleted_count: number; errors: string[] }> => {
  const response = await api.post('/admin/images/delete', { filenames }, { signal });
  return response.data;
};

export interface TopFile {
  filename: string;
  device_file_id: number | null;
  size: number;
  mtime: number;
  url: string;
}

export interface TopNode {
  id: number | null;
  title: string;
  size: number;
  updated_at: number;
}

export interface DeadLink {
  note_id: number | null;
  note_title: string;
  link: string;
}

export interface FixableLink {
  note_id: number | null;
  note_title: string;
  original_url: string;
  suggested_url: string;
}

export interface StorageDashboardStats {
  total_size_bytes: number;
  total_file_count: number;
  total_note_count: number;
  orphan_size_bytes: number;
  orphan_count: number;
  dead_link_count: number;
  health_score: number;
  attachments_path: string;
  data_workspace_path: string;
}

export interface WorkspaceUsageEntry {
  name: string;
  path: string;
  is_dir: boolean;
  logical_size_bytes: number;
  allocated_size_bytes: number;
  file_count: number;
  directory_count: number;
  symlink_count: number;
  inaccessible_count: number;
  modified_at: number | null;
}

export interface StorageHealthIssue {
  id: string;
  severity: 'critical' | 'warning' | 'info' | string;
  title: string;
  detail: string;
  path: string;
  size_bytes: number;
  action_label: string;
  action_kind: string;
}

export interface StorageSlimmingCandidate {
  id: string;
  category: string;
  title: string;
  path: string;
  logical_size_bytes: number;
  allocated_size_bytes: number;
  file_count: number;
  directory_count: number;
  risk: 'low' | 'review' | string;
  cleanup_kind: string;
  action_label: string;
  detail: string;
}

export interface WorkspaceUsageResponse {
  scope: string;
  label: string;
  expected_role: string;
  health_score: number;
  health_status: 'healthy' | 'attention' | 'problem' | string;
  health_issues: StorageHealthIssue[];
  slimming_candidates: StorageSlimmingCandidate[];
  root_path: string;
  logical_size_bytes: number;
  allocated_size_bytes: number;
  file_count: number;
  directory_count: number;
  symlink_count: number;
  inaccessible_count: number;
  top_entries: WorkspaceUsageEntry[];
  scan_started_at: number;
  elapsed_ms: number;
  source: string;
}

export type StorageUsageScope = 'data_workspace' | 'data_dir' | 'source_dir';

export interface StorageAnalysisResponse {
  top_files: TopFile[];
  top_nodes: TopNode[];
  file_type_distribution: Record<string, number>;
}

export interface MaintenanceStatusResponse {
  orphan_count: number;
  orphan_size: number;
  dead_links: DeadLink[];
  fixable_links: FixableLink[];
}

export interface ScheduleConfig {
  enabled: boolean;
  cron_expression: string;
  cleanup_enabled: boolean;
  max_storage_bytes: number;
  trash_grace_days: number;
  vacuum_sqlite: boolean;
}

export interface AdminAccountSummary {
  id: number;
  username: string;
  nickname: string;
  admin_note: string;
  email: string | null;
  phone: string | null;
  is_active: boolean;
  is_superuser: boolean;
  created_at: number;
}

type AdminAccountResponse = AdminAccountSummary & { password_plain?: string };

function accountSummary({ password_plain: _password, ...row }: AdminAccountResponse): AdminAccountSummary {
  return row;
}

export const fetchAdminAccounts = async (signal?: AbortSignal): Promise<AdminAccountSummary[]> => {
  const response = await api.get<AdminAccountResponse[]>('/admin/accounts', { params: { include_password: false }, signal });
  return response.data.map(accountSummary);
};

export const revealAdminAccountPassword = async (userId: number, signal?: AbortSignal): Promise<string> => {
  const response = await api.get<{ password_plain: string }>(`/admin/accounts/${userId}/password`, { signal });
  return response.data.password_plain;
};

export const createAdminAccount = async (payload: {
  username: string;
  password: string;
  nickname: string;
  adminNote: string;
  isSuperuser: boolean;
  isActive: boolean;
  email: string;
  phone: string;
}, signal?: AbortSignal): Promise<AdminAccountSummary> => {
  const response = await api.post('/admin/accounts', {
    username: payload.username,
    password: payload.password,
    nickname: payload.nickname,
    admin_note: payload.adminNote,
    is_superuser: payload.isSuperuser,
    is_active: payload.isActive,
    email: payload.email,
    phone: payload.phone,
  }, { signal });
  return accountSummary(response.data);
};

export const resetAdminAccountPassword = async (
  userId: number,
  password: string,
): Promise<AdminAccountSummary> => {
  const response = await api.post(`/admin/accounts/${userId}/password`, { password });
  return accountSummary(response.data);
};

export const updateAdminAccountProfile = async (
  userId: number,
  nickname: string,
  adminNote: string,
  isSuperuser: boolean,
  isActive: boolean,
  password: string,
  email: string,
  phone: string,
  signal?: AbortSignal,
): Promise<AdminAccountSummary> => {
  const response = await api.post(`/admin/accounts/${userId}/profile`, {
    nickname,
    admin_note: adminNote,
    is_superuser: isSuperuser,
    is_active: isActive,
    password,
    email,
    phone,
  }, { signal });
  return accountSummary(response.data);
};

export const deleteAdminAccount = async (userId: number, signal?: AbortSignal): Promise<{ success: boolean }> => {
  const response = await api.delete(`/admin/accounts/${userId}`, { signal });
  return response.data;
};

export const fetchStorageDashboard = async (signal?: AbortSignal): Promise<StorageDashboardStats> => {
  const response = await api.get('/admin/storage/dashboard', { signal });
  return response.data;
};

export const fetchWorkspaceUsage = async (
  scope: StorageUsageScope = 'data_workspace',
  refresh = false,
  topLimit = 20,
  signal?: AbortSignal,
): Promise<WorkspaceUsageResponse> => {
  const response = await api.get('/admin/storage/workspace-usage', {
    signal,
    params: {
      scope,
      refresh,
      top_limit: topLimit,
    },
    timeout: 120000,
  });
  return response.data;
};

export const fetchStorageAnalysis = async (signal?: AbortSignal): Promise<StorageAnalysisResponse> => {
  const response = await api.get('/admin/storage/analysis', { signal });
  return response.data;
};

export const fetchMaintenanceStatus = async (signal?: AbortSignal): Promise<MaintenanceStatusResponse> => {
  const response = await api.get('/admin/storage/maintenance', { signal });
  return response.data;
};

export const fetchScheduleConfig = async (signal?: AbortSignal): Promise<ScheduleConfig> => {
  const response = await api.get('/admin/storage/schedule', { signal });
  return response.data;
};

export const updateScheduleConfig = async (config: ScheduleConfig, signal?: AbortSignal): Promise<ScheduleConfig> => {
  const response = await api.post('/admin/storage/schedule', config, { signal });
  return response.data;
};

export interface StorageCleanupRunResult {
  cleanup_enabled: boolean;
  dry_run: boolean;
  force: boolean;
  max_storage_bytes: number;
  trash_grace_seconds: number;
  usage_before_bytes: number;
  usage_after_bytes: number;
  bytes_over_limit_before: number;
  candidate_count: number;
  estimated_candidate_bytes: number;
  purged_count: number;
  purged_estimated_bytes: number;
  purged_by_kind: Record<string, number>;
  vacuum_ran: boolean;
  skipped_reason: string;
}

export const runStorageCleanup = async (
  payload: { dry_run?: boolean; force?: boolean } = {},
  signal?: AbortSignal,
): Promise<StorageCleanupRunResult> => {
  const response = await api.post('/admin/storage/cleanup/run', payload, { signal });
  return response.data;
};

export const fixBrokenLinks = async (signal?: AbortSignal): Promise<{ fixed_links_count: number; fixed_notes_count: number; message: string }> => {
  const response = await api.post('/admin/storage/fix-links', undefined, { signal });
  return response.data;
};

export interface OptimizeImageRequest {
  filename: string;
  target_format: 'jpeg' | 'webp';
  quality: number;
}

export interface OptimizedPreview {
  original_size: number;
  optimized_size: number;
  saved_bytes: number;
  preview_url: string;
}

export const previewOptimizedImage = async (request: OptimizeImageRequest, signal?: AbortSignal): Promise<OptimizedPreview> => {
  const response = await api.post('/admin/images/optimize-preview', request, { signal });
  return response.data;
};

export const confirmImageOptimization = async (request: OptimizeImageRequest, signal?: AbortSignal): Promise<{ success: boolean; new_filename: string; db_updates?: number }> => {
  const response = await api.post('/admin/images/optimize-confirm-with-db', request, { signal });
  return response.data;
};
