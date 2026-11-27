import type { NoteProgramRequest, NoteProgramResponse } from '@/api/noteRepository'

export const freshListQueryCacheAge = 30_000
const cacheTtl = 5 * 60_000

interface CachedListQuery {
  savedAt: number
  request: NoteProgramRequest
  data: NoteProgramResponse
}

export function listNoteQueryCache(tabId: string, owner: string, token: string | null) {
  function read(storage: Storage, key: string, request: NoteProgramRequest) {
    const raw = storage.getItem(key)
    if (!raw) return null
    const value = JSON.parse(raw) as Partial<CachedListQuery>
    if (typeof value.savedAt !== 'number' || Date.now() - value.savedAt > cacheTtl) return null
    if (JSON.stringify(value.request) !== JSON.stringify(request) || !Array.isArray(value.data?.nodes)
      || !Array.isArray(value.data.edges)) return null
    return value as CachedListQuery
  }

  let hash = 2166136261
  for (let index = 0; token && index < token.length; index += 1) {
    hash ^= token.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  const scope = token ? `${owner}:token:${(hash >>> 0).toString(36)}:${token.length}:${tabId}` : null

  return {
    read(request: NoteProgramRequest) {
      try {
        if (!scope) return null
        // Both storage tiers are bound to the current signed-in session.
        return read(sessionStorage, `codeyun:notes:list-query-cache:v1:${scope}`, request)
          ?? read(localStorage, `codeyun:notes:list-query-cache-shared:v1:${scope}`, request)
      } catch { return null }
    },
    write(request: NoteProgramRequest, data: NoteProgramResponse) {
      try {
        if (!scope) return
        const value: CachedListQuery = { savedAt: Date.now(), request, data }
        const serialized = JSON.stringify(value)
        sessionStorage.setItem(`codeyun:notes:list-query-cache:v1:${scope}`, serialized)
        localStorage.setItem(`codeyun:notes:list-query-cache-shared:v1:${scope}`, serialized)
      } catch { /* Optional browser storage must not interrupt the live result. */ }
    },
  }
}
