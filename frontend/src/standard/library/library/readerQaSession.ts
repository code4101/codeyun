import type { QaAnswer, QaConversation, QaScope, QaTurn, ReadingQuestion } from '@/api/libraryQa'

export interface ReaderQaContext {
  resourceType: QaScope['resource_type']; resourceId: string; chapterId?: string; chapterTitle?: string
  page?: number; bookshelfId?: string; owner?: number
}

interface Services {
  fetch: (scope: QaScope, signal: AbortSignal) => Promise<QaConversation>
  save: (conversation: QaConversation, signal: AbortSignal) => Promise<QaConversation>
  ask: (question: ReadingQuestion, signal: AbortSignal) => Promise<QaAnswer>
  storage: Pick<Storage, 'getItem' | 'setItem'>
}

interface Draft {
  key: string; owner: number; scope: QaScope; revision: number; loaded: boolean; conflict: boolean
  turns: QaTurn[]; question: string
}

function initialState() {
  return { turns: [] as QaTurn[], question: '', loading: false, historyError: '', historyConflict: false, error: '', busy: false, location: '' }
}

function errorDetail(cause: unknown, fallback: string) {
  const detail = (cause as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail
  return typeof detail === 'string' ? detail : fallback
}

const conflictMessage = '其他窗口已更新，本地草稿已恢复。请复制需要的内容后读取最新对话。'

/** The server owns revisions. Local storage retains unsent input and unacknowledged turns per account and book. */
export function createReaderQaSession(services: Services) {
  let state = initialState()
  let context: ReaderQaContext | undefined
  let draft: Draft | undefined
  let read: AbortController | undefined, answer: AbortController | undefined
  let accountWrites = new AbortController()
  let retryQuestion = ''
  const listeners = new Set<() => void>()
  const saves = new Map<string, Promise<void>>()

  function update(change: Partial<typeof state>) {
    state = { ...state, ...change }
    listeners.forEach(listener => listener())
  }

  function remember(value: Draft) {
    const { key, turns, question, revision } = value
    try { services.storage.setItem(key, JSON.stringify({ turns, question, revision })) }
    catch { /* Server saves still work when browser storage is unavailable. */ }
  }

  function readLocal(key: string): Pick<Draft, 'turns' | 'question' | 'revision'> | undefined {
    try {
      const value = JSON.parse(services.storage.getItem(key) ?? 'null')
      if (value && Number.isInteger(value.revision) && Array.isArray(value.turns)
        && value.turns.every((turn: QaTurn | null) => turn && ['user', 'assistant'].includes(turn.role)
          && typeof turn.content === 'string' && typeof turn.location === 'string')) {
        return { turns: value.turns, revision: value.revision, question: typeof value.question === 'string' ? value.question : '' }
      }
    } catch { /* Ignore damaged copies. */ }
  }

  function cancelAnswer() {
    answer?.abort()
    answer = undefined
    retryQuestion = ''
    if (state.busy || state.error) update({ busy: false, error: '' })
  }

  async function save(value = draft) {
    if (!value?.loaded || value.conflict || value.owner !== context?.owner) return
    const signal = accountWrites.signal
    const task = Promise.resolve(saves.get(value.key)).then(async () => {
      if (signal.aborted || value.conflict || value.owner !== context?.owner) return
      try {
        const page = await services.save({ ...value.scope, turns: value.turns, revision: value.revision }, signal)
        if (signal.aborted) return
        value.revision = page.revision
        remember(value)
        if (draft === value) update({ historyError: '' })
      } catch (cause) {
        if (signal.aborted) return
        value.conflict = (cause as { response?: { status?: number } } | null)?.response?.status === 409
        remember(value)
        if (draft === value) update({ historyConflict: value.conflict, historyError: value.conflict ? conflictMessage
          : errorDetail(cause, '对话保存失败，本地草稿已保留，可重试保存。') })
      }
    })
    saves.set(value.key, task)
    try { await task } finally { if (saves.get(value.key) === task) saves.delete(value.key) }
  }

  async function load(discard = false) {
    read?.abort()
    const owner = context?.owner
    if (owner === undefined || !context?.resourceId) {
      draft = undefined
      update({ turns: [], question: '', loading: false, historyError: '', historyConflict: false })
      return
    }
    const scope = { resource_type: context.resourceType, resource_id: context.resourceId }
    const key = `codeyun.reader-qa:${JSON.stringify([owner, scope.resource_type, scope.resource_id])}`
    const request = new AbortController()
    read = request
    const local = readLocal(key)
    const value: Draft = { key, owner, scope, loaded: false, conflict: false, turns: [], question: '', revision: 0, ...local }
    draft = value
    update({ turns: value.turns, question: value.question, loading: true, historyError: '', historyConflict: false })
    try {
      await saves.get(key)
      if (request.signal.aborted) return
      const page = await services.fetch(scope, request.signal)
      if (request.signal.aborted) return
      const restored = !discard && readLocal(key)
      const differs = restored && JSON.stringify(restored.turns) !== JSON.stringify(page.turns)
      value.turns = differs ? restored.turns : page.turns
      value.question = discard ? '' : value.question
      value.revision = differs ? restored.revision : page.revision
      value.conflict = Boolean(differs && restored.revision !== page.revision)
      value.loaded = true
      remember(value)
      update({ turns: value.turns, question: value.question, loading: false, historyConflict: value.conflict,
        historyError: value.conflict ? conflictMessage : '' })
      if (differs && !value.conflict) await save(value)
    } catch {
      if (!request.signal.aborted) update({ loading: false, historyError: '对话读取失败，本地草稿已保留，请重试。' })
    } finally {
      if (read === request) read = undefined
    }
  }

  function setContext(next: ReaderQaContext) {
    const previous = context
    const changedOwner = previous?.owner !== next.owner
    const changedBook = !previous || changedOwner || previous.resourceId !== next.resourceId || previous.resourceType !== next.resourceType
    const changedPosition = previous?.chapterId !== next.chapterId || previous?.page !== next.page || previous?.bookshelfId !== next.bookshelfId
    if (changedBook || changedPosition) cancelAnswer()
    if (changedOwner) {
      accountWrites.abort()
      accountWrites = new AbortController()
    }
    context = next
    const location = next.resourceType === 'pdf' ? `第 ${next.page ?? 1} 页` : next.chapterTitle || '当前章节'
    if (location !== state.location) update({ location })
    if (changedBook) return load()
    return Promise.resolve()
  }

  function setQuestion(question: string) {
    if (!draft || state.busy || state.loading || state.question === question) return
    draft.question = question
    remember(draft)
    update({ question })
  }

  async function send(retry = false) {
    const value = draft, target = context
    const question = (retry ? retryQuestion : state.question).trim()
    if (!value?.loaded || target?.owner === undefined || !question || question.length > 2000 || state.busy || state.historyError) return
    const request = new AbortController(), location = state.location
    answer = request
    retryQuestion = question
    setQuestion(question)
    update({ busy: true, error: '' })
    const history = value.turns.slice(-12).map(({ role, content, location }) => ({ role, content: `[当时阅读位置：${location}]\n${content}`.slice(0, 6000) }))
    try {
      const result = await services.ask({ ...value.scope, chapter_id: target.chapterId ?? '', page: target.page ?? 1,
        bookshelf_id: target.bookshelfId ?? '', history, question }, request.signal)
      if (request.signal.aborted) return
      value.turns = [...value.turns, { role: 'user', content: question, location },
        { role: 'assistant', content: result.answer, result, location: result.context.location }]
      value.question = ''
      retryQuestion = ''
      remember(value)
      update({ turns: value.turns, question: '' })
      void save(value)
    } catch (cause) {
      if (!request.signal.aborted) update({ error: errorDetail(cause, '问答请求失败，请重试') })
    } finally {
      if (answer === request) { answer = undefined; update({ busy: false }) }
    }
  }

  function clear() {
    if (!draft?.loaded || state.historyError) return
    cancelAnswer()
    draft.turns = []
    draft.question = ''
    remember(draft)
    update({ turns: [], question: '' })
    void save()
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    setContext, setQuestion, send, clear,
    reload() { cancelAnswer(); return load(true) },
    retry() { return draft?.loaded ? save() : load() },
    dispose() { cancelAnswer(); read?.abort(); read = undefined; context = undefined; listeners.clear() },
  }
}
