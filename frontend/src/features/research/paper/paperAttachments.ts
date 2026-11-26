import { errorMessage, http } from '@/api/httpErrors'
import { knowledgeChanged, type FaqDraft, type FaqEntry } from './paperFaq'

export function emptyPaperAttachments() {
  return { byBlock: new Map<string, FaqEntry[]>(), editable: false, busy: false, error: '' }
}

/** A paper-scoped controller for the shared FAQ entries and their paragraph anchors. */
export function createPaperAttachments(paper: string) {
  const endpoint = `/paper-research/papers/${encodeURIComponent(paper)}`
  const life = new AbortController()
  const listeners = new Set<() => void>()
  let snapshot = emptyPaperAttachments()
  let items: FaqEntry[] = []
  let reading: AbortController | undefined

  function publish(change: Partial<typeof snapshot>) {
    snapshot = { ...snapshot, ...change }
    for (const listener of listeners) listener()
  }

  function index(entries: FaqEntry[]) {
    items = entries
    const byBlock = new Map<string, FaqEntry[]>()
    for (const entry of items) for (const { block } of entry.anchors ?? []) {
      const rows = byBlock.get(block)
      if (rows) rows.push(entry)
      else byBlock.set(block, [entry])
    }
    return byBlock
  }

  async function load() {
    if (snapshot.busy || life.signal.aborted) return
    reading?.abort()
    const request = new AbortController()
    reading = request
    try {
      const { data } = await http.get<{ items: FaqEntry[]; editable: boolean }>(`${endpoint}/faq`, { signal: request.signal })
      if (!request.signal.aborted) publish({ byBlock: index(data.items), editable: data.editable, error: '' })
    } catch (cause) {
      if (!request.signal.aborted) publish({ error: errorMessage(cause) })
    }
  }

  async function write(operation: (signal: AbortSignal) => Promise<FaqEntry | undefined>, removedId?: string) {
    if (snapshot.busy || life.signal.aborted) return false
    reading?.abort()
    publish({ busy: true, error: '' })
    try {
      const entry = await operation(life.signal)
      if (life.signal.aborted) return false
      const remaining = items.filter(item => item.id !== (entry?.id ?? removedId))
      publish({ byBlock: index(entry ? [entry, ...remaining] : remaining) })
      knowledgeChanged(paper)
      return true
    } catch (cause) {
      if (!life.signal.aborted) publish({ error: errorMessage(cause) })
      return false
    } finally {
      if (!life.signal.aborted) publish({ busy: false })
    }
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    load,
    attach: (draft: FaqDraft, block: string) => write(async signal => (await http.post<FaqEntry>(`${endpoint}/attachments`, {
      entry: { ...draft, in_faq: false, anchors: [] }, block,
    }, { signal })).data),
    detach: (item: FaqEntry, block: string) => write(async signal => {
      const { data } = await http.delete<FaqEntry | Record<string, never>>(
        `${endpoint}/attachments/${encodeURIComponent(item.id)}/${encodeURIComponent(block)}`,
        { params: { base_version: item.version }, signal },
      )
      return data.id ? data as FaqEntry : undefined
    }, item.id),
    save: (item: FaqEntry, change: Partial<FaqDraft>) => write(async signal => (await http.put<FaqEntry>(
      `${endpoint}/faq/${encodeURIComponent(item.id)}`, { ...item, ...change, base_version: item.version }, { signal },
    )).data),
    dispose() { life.abort(); reading?.abort(); listeners.clear() },
  }
}
