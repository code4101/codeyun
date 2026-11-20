/** Short-lived prefetch of independent documents (e.g. hovering a graph node).
 * A prefetched detail is used once, then the editor reconnects its live session
 * with a reload, so a version that changed meanwhile replaces it (resource-updated
 * only reaches connected documents). Entries expire; failures are not cached. */
export const PREFETCH_TTL_MS = 30_000

export function createDocumentPrefetch<T>(fetcher: (ref: string) => Promise<T | null>, now = () => Date.now()) {
  const cache = new Map<string, { at: number; promise: Promise<T | null> }>()
  const fresh = (ref: string) => { const entry = cache.get(ref); return entry && now() - entry.at < PREFETCH_TTL_MS ? entry : undefined }
  return {
    prefetch(ref: string | null | undefined) {
      if (!ref || fresh(ref)) return
      const promise = fetcher(ref).catch(() => null)
      cache.set(ref, { at: now(), promise })
      void promise.then(value => { if (value === null && cache.get(ref)?.promise === promise) cache.delete(ref) })
    },
    /** The prefetched detail for `ref` (consumed), or undefined to fetch normally. */
    take(ref: string) { const entry = fresh(ref); cache.delete(ref); return entry?.promise },
    invalidate(ref: string) { cache.delete(ref) },
  }
}

let shared: ReturnType<typeof createDocumentPrefetch<any>> | undefined
export async function prefetchNoteDoc(ref: string | null | undefined) {
  if (!ref) return
  if (!shared) {
    const { fetchNoteDocDetail } = await import('@/api/notes').then(module => ({ fetchNoteDocDetail: module.useNoteStore().fetchNoteDocDetail }))
    shared ??= createDocumentPrefetch(ref => fetchNoteDocDetail(ref))
  }
  shared.prefetch(ref)
}
export function takePrefetchedNoteDoc(ref: string) { return shared?.take(ref) }
