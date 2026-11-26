import { fetchPdfOutline, savePdfOutline, type PdfOutlineEntry, type PdfResourceRole } from '@/api/pdfDocuments'

type OutlineSnapshot = Readonly<{
  entries: PdfOutlineEntry[]
  revision: string
  canEdit: boolean
  busy: boolean
  error: string
}>

const empty: OutlineSnapshot = { entries: [], revision: '', canEdit: false, busy: false, error: '' }

/** One authorized document and outline revision at a time. Failed writes retain the last accepted directory. */
export function createPdfOutlineSession() {
  const listeners = new Set<() => void>()
  let scope: { id: number; writable: boolean; controller: AbortController } | null = null
  let snapshot = empty

  function update(next: OutlineSnapshot) {
    snapshot = next
    for (const listener of [...listeners]) listener()
  }

  function clear() {
    scope?.controller.abort()
    scope = null
    if (snapshot !== empty) update(empty)
  }

  async function reload() {
    if (!scope || snapshot.busy) return
    const { id, writable, controller: { signal } } = scope
    update({ ...snapshot, busy: true, canEdit: false, error: '' })
    try {
      const { entries, revision } = await fetchPdfOutline(id, signal)
      if (!signal.aborted) update({ entries, revision, canEdit: writable && Boolean(revision), busy: false, error: '' })
    } catch {
      if (!signal.aborted) update({ ...snapshot, busy: false, error: '目录加载失败，请重试' })
    }
  }

  async function save(entries: PdfOutlineEntry[]) {
    if (!scope || !snapshot.canEdit || snapshot.busy) return
    const { id, controller: { signal } } = scope
    const { revision } = snapshot
    update({ ...snapshot, busy: true })
    try {
      const result = await savePdfOutline(id, revision, entries, signal)
      if (!signal.aborted) update({ ...snapshot, entries: result.entries, revision: result.revision,
        canEdit: Boolean(result.revision), busy: false })
    } catch (error) {
      if (signal.aborted) return
      const detail = (error as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail
      update({ ...snapshot, busy: false, canEdit: false,
        error: typeof detail === 'string' && detail ? detail : '目录保存失败，请重新加载后重试' })
    }
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    open(id: number, role: PdfResourceRole) {
      clear()
      scope = { id, writable: role === 'manager' || role === 'editor', controller: new AbortController() }
      return reload()
    },
    reload, save, clear,
    dispose() { listeners.clear(); clear() },
  }
}

export type PdfOutlineSession = ReturnType<typeof createPdfOutlineSession>
