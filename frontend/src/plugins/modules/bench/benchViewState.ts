/**
 * CodeYun Bench 的视图停留状态：按题目记住右侧视图、目录展开/选中文件、
 * 运行清单筛选和分页，刷新或切回题目时恢复上次查看位置。
 */
export type BenchPaneState =
  | { kind: 'run'; runId: string; from: 'matrix' | 'list' }
  | { kind: 'runs' }
  | { kind: 'review' }
  | { kind: 'matrix' }
  | null

export const RUN_FILTER_KEYS = ['version', 'harness', 'provider', 'model', 'effort', 'status'] as const
export type RunFilterKey = typeof RUN_FILTER_KEYS[number]
export type RunFilters = Record<RunFilterKey, string>

export const EMPTY_RUN_FILTERS: RunFilters = {
  version: '', harness: '', provider: '', model: '', effort: '', status: '',
}

export interface BenchRunsViewState {
  filters?: RunFilters
  page?: number
}

export interface BenchTaskViewState {
  pane?: BenchPaneState
  selectedRunId?: string
  filePath?: string
  expanded?: string[]
  runs?: BenchRunsViewState
}

const STORAGE_KEY = 'codeyun.bench.view.v1'

function readRecord(): Record<string, unknown> {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}')
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? parsed as Record<string, unknown>
      : {}
  } catch {
    return {}
  }
}

function normalizePane(value: unknown): BenchPaneState | undefined {
  if (value === null) return null
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const pane = value as Record<string, unknown>
  if (pane.kind === 'runs' || pane.kind === 'review' || pane.kind === 'matrix') return { kind: pane.kind }
  if (pane.kind === 'run' && typeof pane.runId === 'string' && pane.runId) {
    return { kind: 'run', runId: pane.runId, from: pane.from === 'matrix' ? 'matrix' : 'list' }
  }
  return undefined
}

function normalizeFilters(value: unknown): RunFilters | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const saved = value as Record<string, unknown>
  const filters: RunFilters = { ...EMPTY_RUN_FILTERS }
  for (const key of RUN_FILTER_KEYS) {
    if (typeof saved[key] === 'string') filters[key] = saved[key] as string
  }
  return filters
}

export function readBenchTaskView(taskId: string): BenchTaskViewState {
  const task = readRecord()[taskId]
  if (!task || typeof task !== 'object' || Array.isArray(task)) return {}
  const saved = task as Record<string, unknown>
  const view: BenchTaskViewState = {}
  const pane = normalizePane(saved.pane)
  if (pane !== undefined) view.pane = pane
  if (typeof saved.selectedRunId === 'string' && saved.selectedRunId) view.selectedRunId = saved.selectedRunId
  if (typeof saved.filePath === 'string' && saved.filePath) view.filePath = saved.filePath
  if (Array.isArray(saved.expanded)) {
    view.expanded = saved.expanded.filter((item): item is string => typeof item === 'string')
  }
  if (saved.runs && typeof saved.runs === 'object' && !Array.isArray(saved.runs)) {
    const runs = saved.runs as Record<string, unknown>
    const filters = normalizeFilters(runs.filters)
    const page = typeof runs.page === 'number' && Number.isFinite(runs.page) && runs.page >= 1
      ? Math.floor(runs.page)
      : undefined
    if (filters || page) view.runs = { ...(filters ? { filters } : {}), ...(page ? { page } : {}) }
  }
  return view
}

/** 合并写入单个题目的视图状态，避免不同区域各自保存时互相覆盖。 */
export function writeBenchTaskView(taskId: string, patch: Partial<BenchTaskViewState>): void {
  try {
    const records = readRecord()
    records[taskId] = { ...readBenchTaskView(taskId), ...patch }
    localStorage.setItem(STORAGE_KEY, JSON.stringify(records))
  } catch {
    /* 偏好保存是可选的，失败时当前页面仍可正常使用。 */
  }
}
