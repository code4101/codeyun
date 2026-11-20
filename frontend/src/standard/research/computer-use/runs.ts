/** Computer Use 题目与测评回放的接口类型（后端 backend/standard/data_platform/computer_use_runs.py）。 */
export const API = '/paper-research/computer-use'
export const BASE_PATH = '/paper-research/computer-use'

export interface TrialSummary {
  trial: string
  reward: number | null
  exception: string
  started_at: string | null
  agent_seconds: number | null
  input_tokens: number | null
  output_tokens: number | null
  valid: boolean
  void_reason: string
  counted: boolean
  cost_usd: number | null
  has_cast: boolean
  finished: boolean
}
export interface Job { job: string; task: string; agent: string; model: string; max_turns?: number | null; started_at: string | null; trials: TrialSummary[] }
export interface TaskRow {
  name: string; kind: string; description: string; has_site: boolean; updated_at: string | null
  family: string; order: number; version: string; current: boolean; retired: string; since: string
  /** 难度初筛结论，规则见 backend computer_use_validity.screen_verdict */
  screen: { verdict: string; reason: string }
}
export interface TaskDetail {
  name: string; kind: string; path: string; description: string; instruction: string
  credentials: string; site_entry: string; has_site: boolean; inputs: string[]; jobs: Job[]
  family: string; version: string; current: boolean; retired: string; since: string
  artifacts: string[]; rubric: string
  limits: { agent_timeout_sec: number | null; network: string; allowed_hosts: string[]; cpus: number | null; memory_mb: number | null }
  versions: { name: string; version: string; current: boolean }[]
  family_jobs: Job[]
}
export interface CheckRun {
  job: string; trial: string; model: string; reward: number | null; started_at: string | null; max_turns?: number | null
  cells: Record<string, number | null>; raw: Record<string, boolean | string | number | null>
}
export interface Checks { checks: string[]; reference: Record<string, boolean | string | number>; runs: CheckRun[]; labels: Record<string, string> }
export interface Step {
  id: number; time: number | null; source: string; message: string; reasoning: string
  commands: { keys: string; tool?: string; duration?: number }[]
  sites: string[]
  observation: string; prompt_tokens: number | null; completion_tokens: number | null
}
export interface Run {
  job: string; task: string; model: string; summary: TrialSummary
  phases: Record<string, { started_at: string | null; finished_at: string | null }>
  exception: { exception_type: string; exception_message: string; exception_traceback: string } | null
  prompt: string; steps: Step[]; cast_start: number | null
  reward_details: unknown; test_stdout: string; trial_log: string
  files: { path: string; size: number; images: boolean; count?: number }[]
}
export interface Sheet { name: string; columns: string[]; rows: Record<string, string>[] }
export type FileView = { kind: 'xlsx'; sheets: Sheet[] } | { kind: 'text'; text: string } | { kind: 'images'; items: string[]; total: number }

export const taskPath = (task: string, sub?: string) => `${BASE_PATH}/tasks/${encodeURIComponent(task)}${sub ? `/${sub}` : ''}`
export const runPath = (task: string, job: string, trial: string) => `${taskPath(task)}/${encodeURIComponent(job)}/${encodeURIComponent(trial)}`

export function fmtTime(iso: string | null | undefined) {
  if (!iso) return ''
  const d = new Date(iso)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}
export function fmtDuration(sec: number | null | undefined) {
  if (sec == null) return ''
  const s = Math.round(sec)
  return s >= 60 ? `${Math.floor(s / 60)}分${String(s % 60).padStart(2, '0')}秒` : `${s}秒`
}
/** 难度验收看的三个模型和参考解，页面上按这个顺序排、配固定颜色。 */
export const MODELS = ['qwen3.8-max', 'claude-opus-5-5', 'gpt-6-astra', '参考解']
export const MODEL_COLORS: Record<string, string> = { 'qwen3.8-max': '#d97706', 'claude-opus-5-5': '#7c3aed', 'gpt-6-astra': '#0891b2', 参考解: '#737373' }
const EXTRA_COLORS = ['#16a34a', '#db2777', '#2563eb', '#ca8a04', '#9333ea']
const extra = new Map<string, string>()
/** 模型配色：验收模型固定色，其余（旧模型等）按出现先后取备用色。 */
export function colorOf(m: string) {
  if (MODEL_COLORS[m]) return MODEL_COLORS[m]
  if (!extra.has(m)) extra.set(m, EXTRA_COLORS[extra.size % EXTRA_COLORS.length] ?? '#525252')
  return extra.get(m) as string
}
export const modelOrder = (m: string) => (MODELS.includes(m) ? MODELS.indexOf(m) : MODELS.length)
/** 甲方难度合格线：qwen 均分不超过它、前沿模型至少一个超过它。 */
export const PASS_LINE = 0.4
/** 计入均分的运行：后端按统一规则标的 counted（有效、起算时间之后、每个模型取最早 5 次，见 computer_use_validity.py）。 */
export const validTrials = (j: Job) => j.trials.filter(t => t.counted)
export const fmtReward = (r: number | null | undefined) => (r == null ? '' : r.toFixed(2))
