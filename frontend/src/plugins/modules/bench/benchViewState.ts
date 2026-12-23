/**
 * CodeYun Bench 的视图停留状态：按题目记住右侧视图、目录展开/选中文件、
 * 运行清单筛选和分页，刷新或切回题目时恢复上次查看位置。
 */
import type { BrowserQuery } from '@/router/resolveCompatibility'

export type BenchRunSource = 'matrix' | 'list'

export interface BenchRunLink {
  taskId: string
  runId: string
  from: BenchRunSource
}

/** 运行结果深链：新标签页据此直接恢复题目与结果预览。 */
export function benchRunHref(path: string, taskId: string, runId: string, from: BenchRunSource): string {
  const query = new URLSearchParams({ task: taskId, run: runId })
  if (from === 'matrix') query.set('from', 'matrix')
  return `${path}?${query.toString()}`
}

export function readBenchRunLink(query: BrowserQuery): BenchRunLink | undefined {
  const read = (value: BrowserQuery[string]) => (Array.isArray(value) ? value[0] : value)?.trim() ?? ''
  const runId = read(query.run)
  if (!runId) return undefined
  return {
    taskId: read(query.task),
    runId,
    from: read(query.from) === 'matrix' ? 'matrix' : 'list',
  }
}

export type BenchPaneState =
  | { kind: 'run'; runId: string; from: BenchRunSource }
  | { kind: 'runs' }
  | { kind: 'versions' }
  | { kind: 'review' }
  | { kind: 'matrix' }
  | null

export const RUN_FILTER_KEYS = ['favorite', 'version', 'harness', 'provider', 'model', 'effort', 'status'] as const
export type RunFilterKey = typeof RUN_FILTER_KEYS[number]
export type RunFilters = Record<RunFilterKey, string>

export const EMPTY_RUN_FILTERS: RunFilters = {
  favorite: '', version: '', harness: '', provider: '', model: '', effort: '', status: '',
}

/** 运行清单默认只看成功记录；用户仍可在列头切回全部。 */
export const DEFAULT_RUN_FILTERS: RunFilters = { ...EMPTY_RUN_FILTERS, status: 'success' }

export type BenchRunsViewMode = 'matrix' | 'records'

export interface BenchRunsViewState {
  filters?: RunFilters
  page?: number
  view?: BenchRunsViewMode
}

export interface BenchVersionsViewState {
  from?: number
  to?: number
}

export interface BenchTaskViewState {
  pane?: BenchPaneState
  selectedRunId?: string
  filePath?: string
  expanded?: string[]
  runs?: BenchRunsViewState
  versions?: BenchVersionsViewState
}

const STORAGE_KEY = 'codeyun.bench.view.v2'
const LEGACY_STORAGE_KEY = 'codeyun.bench.view.v1'

function parseRecord(raw: string): Record<string, unknown> {
  const parsed = JSON.parse(raw || '{}')
  return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
    ? parsed as Record<string, unknown>
    : {}
}

function readRecord(): Record<string, unknown> {
  try {
    const current = localStorage.getItem(STORAGE_KEY)
    if (current) return parseRecord(current)
    const legacy = localStorage.getItem(LEGACY_STORAGE_KEY)
    if (!legacy) return {}
    // v1 会自动把“状态=全部”当成默认筛选保存；升级时只保留视图与目录状态，运行筛选回到新默认。
    const migrated = parseRecord(legacy)
    for (const [taskId, value] of Object.entries(migrated)) {
      if (!value || typeof value !== 'object' || Array.isArray(value)) continue
      const { runs: _runs, ...rest } = value as Record<string, unknown>
      migrated[taskId] = rest
    }
    localStorage.setItem(STORAGE_KEY, JSON.stringify(migrated))
    return migrated
  } catch {
    return {}
  }
}

function normalizePane(value: unknown): BenchPaneState | undefined {
  if (value === null) return null
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const pane = value as Record<string, unknown>
  if (pane.kind === 'runs' || pane.kind === 'versions' || pane.kind === 'review' || pane.kind === 'matrix') {
    return { kind: pane.kind }
  }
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
    const mode = runs.view === 'matrix' || runs.view === 'records' ? runs.view : undefined
    if (filters || page || mode) {
      view.runs = { ...(filters ? { filters } : {}), ...(page ? { page } : {}), ...(mode ? { view: mode } : {}) }
    }
  }
  if (saved.versions && typeof saved.versions === 'object' && !Array.isArray(saved.versions)) {
    const versions = saved.versions as Record<string, unknown>
    const from = typeof versions.from === 'number' && Number.isInteger(versions.from) && versions.from > 0
      ? versions.from
      : undefined
    const to = typeof versions.to === 'number' && Number.isInteger(versions.to) && versions.to > 0
      ? versions.to
      : undefined
    if (from || to) view.versions = { ...(from ? { from } : {}), ...(to ? { to } : {}) }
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
