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

export interface BenchAgent {
  id: string
  taskId: string
  name: string
  harness: string
  resource: string
  model: string
  effort: string
  createdAt: string
  updatedAt: string
}

export interface BenchAgentDraft {
  taskId: string
  name: string
  harness: string
  resource: string
  model: string
  effort: string
}

export interface BenchTaskInfo {
  id: string
  instruction: string
  defaultInstruction: string
}

export async function fetchBenchTask(taskId: string, signal?: AbortSignal): Promise<BenchTaskInfo> {
  const response = await api.get('/bench/task', { params: { task: taskId }, signal, timeout: 30_000 })
  return response.data
}

export async function saveBenchTaskInstruction(taskId: string, instruction: string): Promise<{ taskId: string, instruction: string }> {
  const response = await api.put('/bench/task/instruction', { taskId, instruction }, { timeout: 30_000 })
  return response.data
}

export async function fetchBenchCatalog(signal?: AbortSignal): Promise<BenchCatalog> {
  const response = await api.get('/bench/catalog', { signal, timeout: 60_000 })
  return response.data
}

export async function fetchBenchAgents(signal?: AbortSignal): Promise<BenchAgent[]> {
  const response = await api.get('/bench/agents', { signal, timeout: 60_000 })
  return response.data
}

export async function createBenchAgent(draft: BenchAgentDraft): Promise<BenchAgent> {
  const response = await api.post('/bench/agents', draft, { timeout: 60_000 })
  return response.data
}

export async function updateBenchAgent(id: string, draft: BenchAgentDraft): Promise<BenchAgent> {
  const response = await api.put(`/bench/agents/${encodeURIComponent(id)}`, draft, { timeout: 60_000 })
  return response.data
}

export async function deleteBenchAgent(id: string): Promise<void> {
  await api.delete(`/bench/agents/${encodeURIComponent(id)}`)
}

export async function startBenchAgent(id: string): Promise<Record<string, unknown>> {
  const response = await api.post(`/bench/agents/${encodeURIComponent(id)}/run`, undefined, { timeout: 180_000 })
  return response.data
}

export async function fetchBenchRuns(signal?: AbortSignal) {
  const response = await api.get('/bench/runs', { signal, timeout: 60_000 })
  return response.data
}
