import api from '@/api'

export interface BenchCatalogResource {
  id: string
  label: string
  provider: string
  providerLabel: string
  models: string[]
}

export interface BenchEffortOption {
  levels: string[]
  default: string
}

export interface BenchCatalogHarness {
  id: string
  label: string
  version: string
  installed: boolean
  protocols: string[]
  defaultModel: string
  resources: BenchCatalogResource[]
  efforts: Record<string, BenchEffortOption>
}

export interface BenchCatalog {
  harnesses: BenchCatalogHarness[]
  defaults: Record<string, string>
  errors: string[]
}

export interface BenchRunDraft {
  taskId: string
  harness: string
  resource: string
  model: string
  effort: string
}

export interface BenchTaskVersion {
  commit: string
  commitShort: string
  tree: string
  treeShort: string
  headCommit: string
  headCommitShort: string
  dirty: boolean
  dirtyFiles: string[]
  versionNumber: number
  versionLabel: string
  nextVersionLabel: string
  error: string
}

export interface BenchTaskInfo {
  id: string
  instruction: string
  defaultInstruction: string
  version: BenchTaskVersion
}

export interface BenchTaskVersionEntry {
  versionNumber: number
  versionLabel: string
  date: string
}

export interface BenchTaskVersionHistory {
  taskId: string
  current: {
    versionNumber: number
    versionLabel: string
    dirty: boolean
    dirtyFiles: string[]
  }
  versions: BenchTaskVersionEntry[]
}

export type BenchTaskDiffStatus = 'added' | 'modified' | 'deleted' | 'renamed'

export interface BenchTaskDiffFile {
  path: string
  oldPath: string
  status: BenchTaskDiffStatus
  additions: number
  deletions: number
  binary: boolean
  patch: string
  truncated: boolean
}

export interface BenchTaskDiff {
  taskId: string
  from: BenchTaskVersionEntry
  to: BenchTaskVersionEntry
  summary: {
    files: number
    additions: number
    deletions: number
    binary: number
  }
  files: BenchTaskDiffFile[]
  truncated: boolean
}

/** 题目清单：每题带自己的顺序版本，标题来自 task.yaml。 */
export interface BenchTaskSummary {
  id: string
  title: string
  version: BenchTaskVersion
}

export type BenchTaskFileKind = 'dir' | 'text' | 'image' | 'pdf' | 'binary'

export interface BenchTaskFile {
  path: string
  name: string
  kind: BenchTaskFileKind
  size: number
}

export interface BenchTaskFileContent {
  path: string
  size: number
  kind: BenchTaskFileKind
  text: string
  truncated: boolean
}

export async function fetchBenchTasks(signal?: AbortSignal): Promise<BenchTaskSummary[]> {
  const response = await api.get('/bench/tasks', { signal, timeout: 30_000 })
  return Array.isArray(response.data) ? response.data : []
}

export async function fetchBenchTask(taskId: string, signal?: AbortSignal): Promise<BenchTaskInfo> {
  const response = await api.get('/bench/task', { params: { task: taskId }, signal, timeout: 30_000 })
  return response.data
}

export async function fetchBenchTaskVersions(taskId: string, signal?: AbortSignal): Promise<BenchTaskVersionHistory> {
  const response = await api.get('/bench/task/versions', { params: { task: taskId }, signal, timeout: 30_000 })
  return response.data
}

export async function fetchBenchTaskDiff(
  taskId: string,
  fromVersion: string,
  toVersion: string,
  signal?: AbortSignal,
): Promise<BenchTaskDiff> {
  const response = await api.get('/bench/task/diff', {
    params: { task: taskId, from: fromVersion, to: toVersion },
    signal,
    timeout: 60_000,
  })
  return response.data
}

export async function fetchBenchTaskFiles(taskId: string, signal?: AbortSignal): Promise<BenchTaskFile[]> {
  const response = await api.get('/bench/task/files', { params: { task: taskId }, signal, timeout: 30_000 })
  return response.data.files
}

export async function fetchBenchTaskFile(taskId: string, path: string): Promise<BenchTaskFileContent> {
  const response = await api.get('/bench/task/file', { params: { task: taskId, path }, timeout: 30_000 })
  return response.data
}

export async function fetchBenchTaskRaw(taskId: string, path: string): Promise<Blob> {
  const response = await api.get('/bench/task/raw', {
    params: { task: taskId, path }, responseType: 'blob', timeout: 60_000,
  })
  return response.data
}

export async function saveBenchTaskInstruction(taskId: string, instruction: string): Promise<BenchTaskInfo> {
  const response = await api.put('/bench/task/instruction', { taskId, instruction }, { timeout: 30_000 })
  return response.data
}

export async function fetchBenchCatalog(signal?: AbortSignal): Promise<BenchCatalog> {
  const response = await api.get('/bench/catalog', { signal, timeout: 60_000 })
  return response.data
}

export async function startBenchRun(draft: BenchRunDraft): Promise<Record<string, unknown>> {
  const response = await api.post('/bench/runs', draft, { timeout: 180_000 })
  return response.data
}

export async function fetchBenchRuns(signal?: AbortSignal) {
  const response = await api.get('/bench/runs', { signal, timeout: 60_000 })
  return response.data
}

/** 删除一条运行记录及其运行时、公开预览、构建索引中的全部打包数据。 */
export async function deleteBenchRun(runId: string, confirmed = false) {
  const response = await api.delete(`/bench/runs/${encodeURIComponent(runId)}`, {
    params: confirmed ? { confirm: true } : undefined,
    timeout: 120_000,
  })
  return response.data
}

/** 持久化单条运行记录的收藏标记，列表与发布归档共用同一份状态。 */
export async function setBenchRunFavorite(runId: string, favorite: boolean) {
  const response = await api.put(`/bench/runs/${encodeURIComponent(runId)}/favorite`, { favorite }, {
    timeout: 30_000,
  })
  return response.data as { id: string; favorite: boolean }
}
