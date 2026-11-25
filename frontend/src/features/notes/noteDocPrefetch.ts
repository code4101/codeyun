import type { NoteNode } from '@/api/noteModel'

/** Share an in-flight hover request. Settled bodies do not authorize new opens. */
export const PREFETCH_TTL_MS = 30_000
const PREFETCH_LIMIT = 32

export function createDocumentPrefetch<T>(fetcher: (ref: string) => Promise<T | null>, now = () => Date.now()) {
  const cache = new Map<string, { at: number; promise: Promise<T | null> }>()
  const fresh = (ref: string) => { const entry = cache.get(ref); return entry && now() - entry.at < PREFETCH_TTL_MS ? entry : undefined }
  return {
    prefetch(ref: string | null | undefined) {
      if (!ref || fresh(ref)) return
      for (const key of cache.keys()) if (!fresh(key)) cache.delete(key)
      if (cache.size >= PREFETCH_LIMIT) cache.delete(cache.keys().next().value!)
      const promise = fetcher(ref).catch(() => null)
      cache.set(ref, { at: now(), promise })
      void promise.then(() => { if (cache.get(ref)?.promise === promise) cache.delete(ref) })
    },
    /** The prefetched detail for `ref` (consumed), or undefined to fetch normally. */
    take(ref: string) { const entry = fresh(ref); cache.delete(ref); return entry?.promise },
    invalidate(ref: string) { cache.delete(ref) },
  }
}

let shared: { token: string | null; cache: ReturnType<typeof createDocumentPrefetch<NoteNode>> } | undefined
export function getNoteDocRequestToken() {
  try { return localStorage.getItem('token') } catch { return null }
}
async function readPrefetch(ref: string) {
  const { fetchNoteDoc } = await import('@/api/noteDocuments')
  return fetchNoteDoc(ref)
}
export function prefetchNoteDoc(ref: string | null | undefined) {
  if (!ref) return
  const token = getNoteDocRequestToken()
  if (!shared || shared.token !== token) shared = { token, cache: createDocumentPrefetch(readPrefetch) }
  shared.cache.prefetch(ref)
}
export function takePrefetchedNoteDoc(ref: string) {
  return shared?.token === getNoteDocRequestToken() ? shared?.cache.take(ref) : undefined
}
