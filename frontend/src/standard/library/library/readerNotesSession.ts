export interface ReadingNoteScope { resource_type: string; resource_id: string; chapter_id: string }
export interface ReadingNotePage extends ReadingNoteScope { content: string; revision: number }

interface Services {
  read: (scope: ReadingNoteScope, signal: AbortSignal) => Promise<ReadingNotePage>
  write: (page: ReadingNotePage, signal: AbortSignal) => Promise<ReadingNotePage>
  storage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
  debounceMs?: number
}

interface Draft {
  key: string; page: ReadingNotePage; saved: string; error: string; conflict: boolean; signal: AbortSignal
}

const conflictMessage = '其他窗口已更新，草稿已恢复。请复制草稿后重新读取最新版本。'
const detail = (error: unknown, fallback: string) => {
  const value = (error as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail
  return typeof value === 'string' ? value : fallback
}

/** Browser draft keys remain compatible with saved Vue drafts. The service controls revision and authorization. */
export function createReaderNotesSession(services: Services) {
  const listeners = new Set<() => void>()
  const pending = new Map<string, Promise<void>>()
  let state = { key: '', content: '', loading: false, saving: false, dirty: false, error: '', conflict: false }
  let draft: Draft | undefined
  let owner: number | undefined, scope: ReadingNoteScope | undefined, key = ''
  let reader: AbortController | undefined
  let account = new AbortController()
  let timer: ReturnType<typeof setTimeout> | undefined

  function publish(loading = false, error = draft?.error ?? '') {
    state = { key: draft?.key ?? '', content: draft?.page.content ?? '', loading,
      saving: draft ? pending.has(draft.key) : false, dirty: !!draft && draft.page.content !== draft.saved,
      error, conflict: draft?.conflict ?? false }
    listeners.forEach(listener => listener())
  }

  function writeLocal(value: Draft) {
    try {
      if (value.page.content === value.saved) services.storage.removeItem(value.key)
      else services.storage.setItem(value.key, JSON.stringify({ content: value.page.content, revision: value.page.revision }))
    } catch { /* Saving to the service does not require local storage. */ }
  }

  function restoreLocal() {
    try {
      const value = JSON.parse(services.storage.getItem(key) ?? 'null')
      if (typeof value?.content === 'string' && Number.isInteger(value.revision)) return value as Pick<ReadingNotePage, 'content' | 'revision'>
    } catch { /* Ignore malformed local data. */ }
  }

  function save(value = draft): Promise<void> | undefined {
    if (!value || value.signal.aborted || value.error || value.page.content === value.saved) return
    const existing = pending.get(value.key)
    if (existing) return existing
    const request = (async () => {
      while (!value.signal.aborted && !value.error && value.page.content !== value.saved) {
        const page = { ...value.page }
        try {
          const saved = await services.write(page, value.signal)
          if (value.signal.aborted) return
          value.page.revision = saved.revision
          value.saved = page.content
          writeLocal(value)
        } catch (cause) {
          if (value.signal.aborted) return
          value.conflict = (cause as { response?: { status?: number } } | null)?.response?.status === 409
          value.error = value.conflict ? conflictMessage : detail(cause, '保存失败，草稿已保留，可重试')
          writeLocal(value)
        }
      }
    })().finally(() => {
      pending.delete(value.key)
      if (draft === value) publish()
    })
    pending.set(value.key, request)
    if (draft === value) publish()
    return request
  }

  async function load(discard = false) {
    reader?.abort()
    if (!scope || !key) { draft = undefined; publish(); return }
    const request = new AbortController(), target = scope, targetKey = key
    reader = request
    publish(true)
    try {
      await pending.get(targetKey)
      if (request.signal.aborted) return
      const page = await services.read(target, request.signal)
      if (request.signal.aborted) return
      const local = discard ? undefined : restoreLocal()
      const conflict = !!local && local.revision !== page.revision && local.content !== page.content
      draft = { key: targetKey, page: { ...page, content: local?.content ?? page.content,
        revision: conflict ? local.revision : page.revision }, saved: page.content, error: conflict ? conflictMessage : '',
        conflict, signal: account.signal }
      if (discard || draft.page.content === draft.saved) writeLocal(draft)
      publish()
    } catch (cause) {
      if (!request.signal.aborted) publish(false, detail(cause, '笔记读取失败，请重试'))
    } finally {
      if (reader === request) reader = undefined
    }
  }

  function select(nextOwner: number | undefined, nextScope: ReadingNoteScope | undefined) {
    const nextKey = nextOwner === undefined || !nextScope?.resource_id ? ''
      : `codeyun.reading-note:${nextOwner}:${JSON.stringify([nextScope.resource_type, nextScope.resource_id, nextScope.chapter_id])}`
    if (owner === nextOwner && key === nextKey) return Promise.resolve()
    clearTimeout(timer)
    if (owner !== nextOwner) { account.abort(); account = new AbortController() }
    else void save()
    owner = nextOwner
    scope = nextScope
    key = nextKey
    draft = undefined
    return load()
  }

  function edit(content: string) {
    if (!draft || state.loading || draft.page.content === content) return
    draft.page.content = content
    writeLocal(draft)
    publish()
    if (draft.error) return
    clearTimeout(timer)
    const value = draft
    timer = setTimeout(() => { void save(value) }, services.debounceMs ?? 700)
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    select, edit,
    retry() {
      if (!draft || !draft.error) return load()
      if (draft.conflict) return
      draft.error = ''
      return save()
    },
    reload() { return load(true) },
    dispose() { clearTimeout(timer); reader?.abort(); void save(); listeners.clear() },
  }
}
