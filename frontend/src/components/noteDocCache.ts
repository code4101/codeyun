import type { NoteNode } from '@/api/notes'

/** Last loaded copy of independent documents (/api/note-docs/{ref}), per user, so an
 * embedded editor (e.g. pgraph node details) shows a document at once. A cached copy is
 * never trusted alone: the editor treats it like a prefetched detail and reconnects its
 * live session with a reload, which replaces it (or hides it when access was lost).
 * Misses and storage failures are silent; the network read stays authoritative. */
const DATABASE = 'codeyun-note-doc-cache-v1'
const STORE = 'documents'
export const NOTE_DOC_CACHE_LIMIT = 200

type Entry = { key: string; owner: number; at: number; note: NoteNode }
const memory = new Map<string, NoteNode>()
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
/** The signed-in user's numeric ID from the session token (its `sub`). */
function owner(): number | null {
  try {
    const { sub, scope } = JSON.parse(atob((localStorage.getItem('token')?.split('.')[1] ?? '').replace(/-/g, '+').replace(/_/g, '/')))
    const id = Number(sub)
    return scope === 'user-session' && Number.isInteger(id) && id > 0 ? id : null
  } catch { return null }
}

export async function readCachedNoteDoc(ref: string): Promise<NoteNode | undefined> {
  const user = owner()
  if (!user || typeof indexedDB === 'undefined') return undefined
  const key = `${user}:${ref}`
  const hit = memory.get(key)
  if (hit) return hit
  try {
    const db = await database()
    const entry: Entry | undefined = db ? await done(db.transaction(STORE).objectStore(STORE).get(key)) : undefined
    if (entry?.owner !== user) return undefined
    memory.set(key, entry.note)
    return entry.note
  } catch { return undefined }
}

export async function cacheNoteDoc(ref: string, note: NoteNode | null) {
  const user = owner()
  if (!user || typeof indexedDB === 'undefined') return
  const key = `${user}:${ref}`
  if (!note) { memory.delete(key); try { const db = await database(); if (db) await done(db.transaction(STORE, 'readwrite').objectStore(STORE).delete(key)) } catch { /* Best effort. */ } return }
  const copy = JSON.parse(JSON.stringify(note)) as NoteNode
  memory.set(key, copy)
  try {
    const db = await database()
    if (!db) return
    await done(db.transaction(STORE, 'readwrite').objectStore(STORE).put({ key, owner: user, at: Date.now(), note: copy } satisfies Entry))
    const entries: Entry[] = await done(db.transaction(STORE).objectStore(STORE).index('owner').getAll(user))
    if (entries.length <= NOTE_DOC_CACHE_LIMIT) return
    const evict = db.transaction(STORE, 'readwrite').objectStore(STORE)
    for (const entry of entries.sort((a, b) => b.at - a.at).slice(NOTE_DOC_CACHE_LIMIT)) { evict.delete(entry.key); memory.delete(entry.key) }
  } catch { /* The cache is an accelerator only. */ }
}
