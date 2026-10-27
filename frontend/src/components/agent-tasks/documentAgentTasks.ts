import { listAgentTasks } from '@/api/agentTasks'
import { publishDocumentAgentStatus } from '@/components/rich-text/documentAgentStatus'
import { isActiveTask, type AgentTask } from './agentTaskModel'

/** Per-document execution capability and round status for the shared editor.
 *
 * Loaded lazily: only when a Plate body actually renders a conversation does
 * the editor frame ask for it, so ordinary documents and PRG opens make no
 * task-pool request. Status polling is presentation only (the backend
 * supervises work independently) and runs only while the page is visible and
 * the document still has active rounds.
 *
 * Capability is tri-state: true/false come from the server; null means the
 * request failed (unknown), which is never cached as a denial and is retried
 * with backoff while subscribed. Cached results belong to one login. */
export type AgentCapability = boolean | null
interface Entry {
  refs: number
  identity: string
  canExecute: AgentCapability
  tasks: AgentTask[]
  loading: Promise<AgentCapability> | null
  timer: ReturnType<typeof setTimeout> | undefined
  failures: number
}
const POLL_MS = 5000
const MAX_BACKOFF_MS = 60000
const entries = new Map<string, Entry>()
const source = (documentId: string) => `document:${documentId}`
const visible = () => typeof document === 'undefined' || document.visibilityState === 'visible'
/** The API authenticates with this token; a different value is a different login. */
const identity = () => { try { return localStorage.getItem('token') ?? '' } catch { return '' } }

function entry(documentId: string) {
  let value = entries.get(documentId)
  if (!value) entries.set(documentId, value = { refs: 0, identity: identity(), canExecute: null, tasks: [], loading: null, timer: undefined, failures: 0 })
  return value
}
const live = (documentId: string, value: Entry) => entries.get(documentId) === value && value.refs > 0
function fence(documentId: string, value: Entry) {
  const current = identity()
  if (value.identity === current) return
  // Another login: nothing cached for the previous one may be shown or reused.
  value.identity = current
  value.canExecute = null
  value.tasks = []
  value.failures = 0
  publishDocumentAgentStatus(source(documentId), [])
}
function publish(documentId: string, value: Entry) {
  if (!live(documentId, value)) return // Released while a request was in flight.
  publishDocumentAgentStatus(source(documentId), value.tasks.filter(task => task.conversationId && task.roundId) as never)
}
function schedule(documentId: string, value: Entry) {
  clearTimeout(value.timer)
  value.timer = undefined
  if (!live(documentId, value) || !visible()) return
  const delay = value.failures ? Math.min(MAX_BACKOFF_MS, POLL_MS * 2 ** (value.failures - 1)) : POLL_MS
  if (value.failures || value.tasks.some(isActiveTask)) value.timer = setTimeout(() => { void refresh(documentId, value) }, delay)
}
async function refresh(documentId: string, value: Entry): Promise<AgentCapability> {
  fence(documentId, value)
  if (value.loading) return value.loading
  const requestIdentity = value.identity
  value.loading = (async () => {
    try {
      const result = await listAgentTasks(documentId)
      if (value.identity !== requestIdentity || identity() !== requestIdentity) return null
      value.canExecute = result.canExecute
      value.tasks = result.tasks.filter(task => String(task.documentId ?? '') === documentId)
      value.failures = 0
      publish(documentId, value)
    } catch {
      // Unknown, not denied: keep any earlier server answer, retry with backoff.
      value.failures += 1
    } finally { value.loading = null; schedule(documentId, value) }
    return value.failures ? null : value.canExecute
  })()
  return value.loading
}
if (typeof document !== 'undefined') document.addEventListener('visibilitychange', () => {
  for (const [documentId, value] of entries) if (visible() && value.refs) void refresh(documentId, value); else schedule(documentId, value)
})

/** Subscribe one editor to a document; resolves its execution capability. */
export function useDocumentAgentTasks(documentId: string) {
  const value = entry(documentId)
  value.refs += 1
  let released = false
  return {
    capability(): Promise<AgentCapability> {
      if (released) return Promise.resolve(false)
      fence(documentId, value)
      return value.canExecute !== null && !value.loading && !value.failures ? Promise.resolve(value.canExecute) : refresh(documentId, value)
    },
    /** Show a just-submitted round immediately, then follow it while visible. */
    submitted(task: AgentTask) {
      if (released) return
      value.tasks = [...value.tasks.filter(item => item.id !== task.id), task]
      publish(documentId, value)
      schedule(documentId, value)
    },
    release() {
      if (released) return
      released = true
      value.refs -= 1
      if (value.refs > 0) return
      clearTimeout(value.timer)
      entries.delete(documentId)
      publishDocumentAgentStatus(source(documentId), [])
    },
  }
}
