import type { GraphDocument } from './storage'

/** Last known server copy of ordinary graphs, per user, keyed by document id and
 * carrying its revision. The editor paints from it at once and the host
 * verifies it against the server in the same open (never trusted alone):
 * a newer revision is pulled into the canvas, a mode/role change reopens, a
 * lost access hides the canvas. Object-stored (collaborative) graphs are not
 * cached: their editor starts from the collaboration snapshot. */
const DATABASE = 'codeyun-project-graph-cache-v1'
const STORE = 'documents'
export const CACHE_LIMIT = 24

type Entry = { key: string; owner: number; at: number; document: GraphDocument }
let opening: Promise<IDBDatabase | null> | undefined
function database() {
  opening ??= new Promise<IDBDatabase | null>(resolve => {
    try {
      const request = indexedDB.open(DATABASE, 1)
      request.onupgradeneeded = () => request.result.createObjectStore(STORE, { keyPath: 'key' }).createIndex('owner', 'owner')
      request.onsuccess = () => { request.result.onversionchange = () => { request.result.close(); opening = undefined }; resolve(request.result) }
      request.onerror = () => resolve(null)
      request.onblocked = () => resolve(null)
    } catch { resolve(null) }
  })
  return opening
}
function done<T>(request: IDBRequest<T>) {
  return new Promise<T>((resolve, reject) => { request.onsuccess = () => resolve(request.result); request.onerror = () => reject(request.error) })
}

/** Cache misses and storage failures are silent: the network read stays authoritative. */
export function createDocumentCache(owner: number | undefined) {
  const key = (id: string) => `${owner}:${id}`
  return {
    async get(id: string): Promise<GraphDocument | undefined> {
      if (!owner) return undefined
      try {
        const db = await database()
        const entry: Entry | undefined = db ? await done(db.transaction(STORE).objectStore(STORE).get(key(id))) : undefined
        return entry?.owner === owner && entry.document.id === id ? entry.document : undefined
      } catch { return undefined }
    },
    async put(document: GraphDocument) {
      if (!owner || document.collaborative || !document.bytes.length) return
      try {
        const db = await database()
        if (!db) return
        const store = db.transaction(STORE, 'readwrite').objectStore(STORE)
        const previous: Entry | undefined = await done(store.get(key(document.id)))
        // Never replace a newer revision with an older read that finished late.
        if (previous && previous.document.revision > document.revision) return
        const { merged: _merged, ...stored } = document
        await done(store.put({ key: key(document.id), owner, at: Date.now(), document: { ...stored, bytes: new Uint8Array(document.bytes) } } satisfies Entry))
        const entries: Entry[] = await done(db.transaction(STORE).objectStore(STORE).index('owner').getAll(owner))
        if (entries.length <= CACHE_LIMIT) return
        const evict = db.transaction(STORE, 'readwrite').objectStore(STORE)
        for (const entry of entries.sort((a, b) => b.at - a.at).slice(CACHE_LIMIT)) evict.delete(entry.key)
      } catch { /* The cache is an accelerator only. */ }
    },
    async remove(id: string) {
      if (!owner) return
      try { const db = await database(); if (db) await done(db.transaction(STORE, 'readwrite').objectStore(STORE).delete(key(id))) } catch { /* Best effort. */ }
    },
  }
}
