import type { ChatInfo, ChatItem, Session, SessionsView } from '@lingnet/apiClient'
import { LINGNET_ADMIN, type LingnetHostBinding } from '@lingnet/workspaceApi'
import { http } from '@/api/httpErrors'
import { threadsOf, type QuoteThread } from '@/features/research/paper/paperThreads'

type Selection = { ai: string; id: string | null }
type Group = { key: string; label: string; items: Session[] }
export interface PaperChatSnapshot {
  cwd: string
  backends: ChatInfo[]
  groups: Group[]
  selection: Selection
  revision: number
  threads: QuoteThread[]
  info?: ChatInfo
}

const preferredKey = 'codeyun.paperChat.ai'
const keyOf = (session: Pick<Session, 'ai' | 'id'>) => `${session.ai}/${session.id}`
const newestFirst = (a: Session, b: Session) => b.updated_at - a.updated_at

function readPreference(key: string) {
  try { return localStorage.getItem(key) } catch { return null }
}

function writePreference(key: string, value: string) {
  try { localStorage.setItem(key, value) } catch { /* Storage can be unavailable. */ }
}

/** The workdir request is the paper discussion's permission boundary. */
export async function readPaperChatWorkdir(paper: string, signal: AbortSignal) {
  const { data } = await http.post<{ cwd: string }>(
    `/paper-research/papers/${encodeURIComponent(paper)}/chat/workdir`, {}, { timeout: 30_000, signal },
  )
  return data.cwd
}

/** The paper index only uses text messages. The legacy renderer owns attachments and tool payload hydration. */
export function createPaperChatDirectory({ http }: LingnetHostBinding) {
  const read = <T>(path: string, params?: Record<string, unknown>) =>
    http.get<T>(LINGNET_ADMIN + path, { params, timeout: 30_000 }).then(response => response.data)
  return {
    chatBackends: () => read<ChatInfo[]>('/chat'),
    sessions: () => read<SessionsView>('/sessions', { spans: 'turn' }),
    history: (cwd: string) => read<{ items: Session[] }>('/sessions/history', { offset: 0, limit: 50, q: cwd, ai: '' }),
    chatItems: (ai: string, id: string, before?: number) => read<{ items: ChatItem[]; start: number }>(
      `/chat/${ai}/sessions/${id}/messages`, before === undefined ? {} : { before }),
  }
}

export function createPaperChatSession(paper: string, api: ReturnType<typeof createPaperChatDirectory>, signal: AbortSignal) {
  const selectionKey = `codeyun.paperChat.session.${paper}`
  const listeners = new Set<() => void>()
  let snapshot: PaperChatSnapshot = {
    cwd: '', backends: [], groups: [], selection: { ai: 'claude-code', id: null }, revision: 0, threads: [],
  }
  let pending: Session[] = []
  let active: Session[] = []
  let history: Session[] = []
  let sessionRead = 0
  let threadRead = 0

  function publish(changes: Partial<PaperChatSnapshot>) {
    if (signal.aborted) return
    snapshot = { ...snapshot, ...changes }
    listeners.forEach(listener => listener())
  }

  function groupsOf() {
    const local = new Map(pending.map(item => [keyOf(item), item]))
    const merge = (items: Session[]) => {
      const seen = new Set(items.map(keyOf))
      const rows = items.map(item => {
        const remembered = local.get(keyOf(item))
        return remembered && (!item.name || item.name === item.id) ? { ...item, name: remembered.name } : item
      })
      return [...pending.filter(item => !seen.has(keyOf(item))), ...rows].sort(newestFirst)
    }
    const live = merge(active)
    const seen = new Set(live.map(keyOf))
    return [
      { key: 'live', label: '进行中', items: live },
      { key: 'history', label: '历史', items: merge(history).filter(item => !seen.has(keyOf(item))) },
    ].filter(group => group.items.length)
  }

  async function loadThreads(groups: Group[]) {
    const read = ++threadRead
    const threads = await Promise.all(groups.flatMap(group => group.items).map(async item => {
      try {
        let page = await api.chatItems(item.ai, item.id)
        const items = [...page.items]
        for (let index = 0; page.start > 0 && index < 20 && !signal.aborted && read === threadRead; index++) {
          page = await api.chatItems(item.ai, item.id, page.start)
          items.unshift(...page.items)
        }
        return threadsOf(item.ai, item.id, item.name || '', items)
      } catch { return [] }
    }))
    if (read === threadRead) publish({ threads: threads.flat() })
  }

  async function readSessions(cwd: string) {
    const read = ++sessionRead
    const [live, old] = await Promise.all([api.sessions().catch(() => null), api.history(cwd).catch(() => null)])
    if (signal.aborted || read !== sessionRead) return
    const inPaper = (items: Session[] = []) => items.filter(item => item.cwd === cwd).sort(newestFirst)
    active = inPaper([...(live?.web ?? []), ...(live?.terminal ?? [])])
    history = inPaper(old?.items)
    const remote = new Map([...active, ...history].map(item => [keyOf(item), item]))
    pending = pending.filter(item => {
      const saved = remote.get(keyOf(item))
      return !saved || !saved.name || saved.name === saved.id
    })
    return groupsOf()
  }

  function infoFor(backends: ChatInfo[], ai: string) {
    return backends.find(item => item.id === ai) ?? backends.find(item => item.available)
  }

  async function initialize(cwd: string) {
    try {
      const backends = await api.chatBackends()
      if (signal.aborted) return
      const groups = await readSessions(cwd)
      if (!groups) return
      const preferred = readPreference(preferredKey) || 'claude-code'
      const available = backends.filter(item => item.available)
      const ai = available.some(item => item.id === preferred) ? preferred : available[0]?.id || preferred
      const last = groups[0]?.items[0]
      const [priorAi = '', ...priorId] = (readPreference(selectionKey) || '').split('/')
      const id = priorId.join('/')
      const recoverable = backends.some(item => item.id === priorAi)
        && (!id || groups.some(group => group.items.some(item => item.ai === priorAi && item.id === id)))
      const selection = recoverable ? { ai: priorAi, id: id || null } : { ai, id: last?.ai === ai ? last.id : null }
      publish({ cwd, backends, groups, selection, info: infoFor(backends, selection.ai), revision: 1 })
      void loadThreads(groups)
    } catch { /* The discussion is unavailable while its session service is offline. */ }
  }

  async function refresh() {
    if (!snapshot.cwd || signal.aborted) return
    const groups = await readSessions(snapshot.cwd)
    if (!groups) return
    publish({ groups })
    void loadThreads(groups)
  }

  function select(ai: string, id: string | null, revision: number) {
    publish({ selection: { ai, id }, revision, info: infoFor(snapshot.backends, ai) })
    writePreference(selectionKey, `${ai}/${id ?? ''}`)
  }

  return {
    initialize, refresh,
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    pick(ai: string, id: string) {
      if (!signal.aborted) select(ai, id || null, snapshot.revision + 1)
    },
    startNew(ai: string) {
      if (signal.aborted) return
      select(ai, null, snapshot.revision + 1)
      writePreference(preferredKey, ai)
    },
    register(id: string, source: { ai: string }, initialTitle?: string) {
      if (signal.aborted) return
      const ai = snapshot.backends.some(item => item.id === source.ai) ? source.ai : snapshot.selection.ai
      const key = `${ai}/${id}`
      const existing = pending.find(item => keyOf(item) === key)
      const next: Session = {
        ai: ai as Session['ai'], id, group: 'web', cwd: snapshot.cwd, status: 'busy', run_id: null, pid: null, control: false,
        ...existing, name: initialTitle || existing?.name || '未命名会话', updated_at: Date.now(),
      }
      pending = [next, ...pending.filter(item => keyOf(item) !== key)]
      // Assigning the server ID must preserve the running conversation and its draft.
      select(ai, id, snapshot.revision)
      const groups = groupsOf()
      publish({ groups })
      void loadThreads(groups)
      void refresh()
    },
  }
}

export type PaperChatSession = ReturnType<typeof createPaperChatSession>
