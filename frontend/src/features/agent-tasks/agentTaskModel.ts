/** Presentation model for the owner-global agent task pool (/api/agent-tasks).
 *
 * Pure helpers only: no HTTP, no Vue. The backend owns scheduling, heartbeat,
 * retries and idempotency; the browser displays structured state and sends
 * explicit user actions. */
export type AgentExecutor = 'cc' | 'codex'
export type PlannerBackend = 'cc' | 'codex' | 'ollama'
export type AgentTaskState = 'planning' | 'waiting' | 'ready' | 'running' | 'retry_wait' | 'verifying'
  | 'completed' | 'failed' | 'needs_attention' | 'cancelled'

export interface AgentTaskAttempt {
  n?: number
  mode?: string | null
  provider?: string | null
  startedAt?: number | string | null
  endedAt?: number | string | null
  at?: number | string | null
  sessionId?: string | null
  error?: string | null
  executor?: string | null
  [key: string]: unknown
}
export interface AgentTask {
  id: string
  kind?: string
  rootId?: string | null
  parentId?: string | null
  title?: string
  executor?: string
  state: AgentTaskState | string
  waitReason?: string | null
  documentId?: string | number | null
  conversationId?: string | null
  roundId?: string | null
  recoveryScheduled?: boolean
  dependsOn?: string[]
  resources?: { key: string; mode: string }[]
  plan?: unknown
  summary?: string | null
  answerState?: string | null
  attemptCount?: number
  resumeCount?: number
  handoffCount?: number
  attempts?: AgentTaskAttempt[]
  sessionId?: string | null
  progress?: string | null
  error?: string | null
  attentionReason?: string | null
  retryAt?: number | string | null
  createdAt?: number | string | null
  updatedAt?: number | string | null
  version?: number
  input?: unknown
  details?: unknown
}
export interface PlannerSettings { backend: PlannerBackend; ollamaModel: string; maxParallel: number }
export interface AgentTaskList { tasks: AgentTask[]; settings: PlannerSettings; canExecute: boolean }
export interface PlannerModels { models: string[]; defaultModel: string }
/** What the editor frame submits: the draft's exact blocks, never parsed text. */
/** `sessionMode: 'new'` starts a fresh agent session (old session ID + block history as background); default resumes. */
export type SessionMode = 'resume' | 'new'
export interface PlateDraftSubmission { conversationId: string; draftId: string; executor: AgentExecutor; blocks: unknown[]; sessionMode?: SessionMode }
export interface SubmitDraftBody {
  documentId: string
  conversationId: string
  draftId: string
  submissionKey: string
  executor: AgentExecutor
  blocks: unknown[]
  graphId?: number
  nodeId?: string
  sessionMode?: SessionMode
}

export const DEFAULT_PLANNER_SETTINGS: PlannerSettings = { backend: 'cc', ollamaModel: '', maxParallel: 2 }
export const EXECUTOR_LABELS: Record<AgentExecutor, string> = { cc: 'Claude Code', codex: 'Codex' }
export const PLANNER_LABELS: Record<PlannerBackend, string> = { cc: 'Claude Code（默认）', codex: 'Codex', ollama: 'Ollama 本地模型' }
export const STATE_LABELS: Record<AgentTaskState, string> = {
  planning: '规划中', waiting: '等待中', ready: '待执行', running: '执行中', retry_wait: '等待重试',
  verifying: '核验中', completed: '已完成', failed: '失败', needs_attention: '需要处理', cancelled: '已取消',
}
const WAIT_REASONS: Record<string, string> = {
  dependency: '等待前置任务完成', dependencies: '等待前置任务完成', depends_on: '等待前置任务完成',
  resource: '等待资源空闲', resource_busy: '等待资源空闲', capacity: '等待并行名额', max_parallel: '等待并行名额',
  planner: '等待规划', planning: '等待规划', retry: '等待自动重试', retry_backoff: '等待自动重试',
  rate_limit: '额度或频率受限，稍后重试', quota: '额度受限，稍后重试', offline: '执行端离线',
  user: '等待你的处理', attention: '等待你的处理', document: '等待正文写回',
}
const ERRORS: Record<string, string> = {
  api_error: '应用 API 异常', authentication_error: '应用凭据已过期或认证失败', configuration_error: '应用配置与运行时不兼容',
  permission_denied: '应用拒绝了工具权限', invalid_reply: '应用未返回有效完成报告', missing_cli: '未找到本机应用',
  timeout: '本次执行超时', blocked: 'Agent 报告尚未完成任务', cancelled: '已取消',
}
export const ACTIVE_STATES = new Set<string>(['planning', 'waiting', 'ready', 'running', 'retry_wait', 'verifying'])
export const isActiveTask = (task: Pick<AgentTask, 'state'>) => ACTIVE_STATES.has(task.state)
export const stateLabel = (state: string) => STATE_LABELS[state as AgentTaskState] ?? '未知状态'
export const executorLabel = (executor?: string | null) => EXECUTOR_LABELS[executor as AgentExecutor] ?? (executor || '未指定')
/** Standard codes are translated; free text from the backend is already human-readable. */
export function waitReasonText(reason?: string | null) {
  if (!reason) return ''
  return WAIT_REASONS[reason] ?? (/^[a-z_]+$/.test(reason) ? '等待中' : reason)
}
export const errorText = (error?: string | null) => !error ? '' : ERRORS[error] ?? error

/** Which explicit actions a task offers; the server still decides (409 when stale).
 * Completed work offers none, so existing answers are never discarded from here. */
export function taskActions(task: Pick<AgentTask, 'state'>) {
  const state = task.state
  return {
    cancel: ACTIVE_STATES.has(state) || state === 'needs_attention',
    retry: ['failed', 'needs_attention', 'cancelled', 'retry_wait'].includes(state),
    replan: ['failed', 'needs_attention', 'waiting'].includes(state),
  }
}

export function toTime(value?: number | string | null) {
  if (value == null || value === '') return null
  const numeric = typeof value === 'number' ? value : Number(value)
  const ms = Number.isFinite(numeric) ? (numeric < 1e11 ? numeric * 1000 : numeric) : Date.parse(String(value))
  return Number.isFinite(ms) ? ms : null
}
export function timeText(value?: number | string | null) {
  const ms = toTime(value)
  return ms == null ? '—' : new Date(ms).toLocaleString('zh-CN', { hour12: false })
}

/** Order: active work first (running before waiting), then newest. */
export function sortTasks(tasks: AgentTask[]) {
  const rank = ['running', 'verifying', 'needs_attention', 'retry_wait', 'ready', 'planning', 'waiting', 'failed', 'completed', 'cancelled']
  return [...tasks].sort((a, b) => {
    const diff = (rank.indexOf(a.state) + 1 || 99) - (rank.indexOf(b.state) + 1 || 99)
    return diff || (toTime(b.updatedAt) ?? 0) - (toTime(a.updatedAt) ?? 0)
  })
}

/** Structured dependency view; titles are resolved from the same queue snapshot. */
export function dependencyText(task: AgentTask, all: readonly AgentTask[]) {
  if (!task.dependsOn?.length) return ''
  const byId = new Map(all.map(item => [item.id, item]))
  return task.dependsOn.map(id => {
    const dep = byId.get(id)
    return dep ? `${dep.title || id}（${stateLabel(dep.state)}）` : id
  }).join('、')
}

export function attemptsText(task: AgentTask) {
  const parts = [`尝试 ${task.attemptCount ?? task.attempts?.length ?? 0} 次`]
  if (task.resumeCount) parts.push(`续接 ${task.resumeCount} 次`)
  if (task.handoffCount) parts.push(`接力 ${task.handoffCount} 次`)
  return parts.join(' · ')
}

/** Error shape of the API: 403/409 are explicit outcomes, no status means the
 * outcome is unknown and the same idempotent request may be retried. */
export function requestErrorText(error: unknown, fallback = '请求失败', options: { submit?: boolean } = {}) {
  const response = (error as { response?: { status?: number; data?: { detail?: unknown } } })?.response
  const detail = response?.data?.detail
  const message = typeof detail === 'string' ? detail : (detail as { message?: string } | undefined)?.message
  if (response?.status === 403) return message || '没有执行权限：仅本机管理员可提交或操作本机 Agent 任务'
  if (response?.status === 409) return message || '状态已变化，请刷新后重试'
  // Only a submit has an unknown outcome worth retrying with the same key.
  if (!response) return options.submit ? '网络中断，提交结果未知；草稿已保留，可再次提交（不会重复创建）' : '无法连接服务器，请稍后重试'
  return message || (error instanceof Error ? error.message : fallback)
}
function deepFreeze<T>(value: T): T {
  if (value && typeof value === 'object') { for (const item of Object.values(value)) deepFreeze(item); Object.freeze(value) }
  return value
}

/** After a submit whose response arrives while other parts of the body have
 * unsaved edits: take the server's version of the submitted conversation
 * (new round + fresh draft) and keep every other local block. The draft was
 * frozen while pending, so the local conversation holds no user edits. */
export function adoptSubmittedConversation(local: unknown[], server: unknown[], conversationId: string): unknown[] | null {
  const match = (block: unknown) => (block as { type?: string; conversationId?: string })?.type === 'codeyun-conversation'
    && (block as { conversationId?: string }).conversationId === conversationId
  const replacement = server.find(match)
  if (!replacement || local.filter(match).length !== 1) return null
  return local.map(block => match(block) ? JSON.parse(JSON.stringify(replacement)) : block)
}
export const isUnknownOutcome = (error: unknown) => !(error as { response?: unknown })?.response

/** Submit with the draft's own id as the idempotency key. A request whose
 * outcome is unknown (no HTTP response) is replayed once with the identical
 * body; the server returns the original result on replay. Never generate a
 * fresh key here: a new key could create a second round. */
export async function submitWithStableKey<T>(body: SubmitDraftBody, post: (body: SubmitDraftBody) => Promise<T>, replays = 1): Promise<T> {
  // Deep, immutable snapshot taken before the first request: later edits to
  // the caller's blocks can never change what a replay sends.
  const frozen = deepFreeze(JSON.parse(JSON.stringify({ ...body, submissionKey: body.draftId })) as SubmitDraftBody)
  for (let attempt = 0; ; attempt++) {
    try { return await post(frozen) } catch (error) {
      if (attempt >= replays || !isUnknownOutcome(error)) throw error
    }
  }
}
