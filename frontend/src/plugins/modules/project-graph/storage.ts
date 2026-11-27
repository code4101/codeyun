import type { AccountSession } from '@/features/account/accountSession'
import type { NodeDocumentAction } from './documentRefs'
import { createDocumentCache } from './documentCache'
import { transientError } from './transientError'
import { sessionUserId } from './sessionIdentity'
export { sessionUserId } from './sessionIdentity'
export type GraphRole = 'viewer' | 'editor' | 'manager'
export interface GraphNodeDetails { id: string; title: string; value: unknown[]; createdAt?: number | null; updatedAt?: number | null; readOnly?: boolean; lockedBy?: string; writers?: string[]; graphReadOnly?: boolean }
export type GraphAccessRole = 'viewer' | 'editor' | 'deny'
/** `authenticated` = every signed-in user (注册用户); graphs have no guest access. */
export interface GraphAccessGrant { subject: 'user' | 'authenticated'; userId: number | null; username: string; nickname: string | null; role: GraphAccessRole; capabilities?: ('view' | 'download' | 'edit')[] }
export interface GraphAccess { owner: { id: number; username: string; nickname: string | null }; grants: GraphAccessGrant[] }
export type GraphAccessUpdate = ({ subject: 'user'; userId: number } | { subject: 'authenticated' }) & { role: GraphAccessRole | 'none' }
export interface GraphDocument { id: string; title: string; revision: number; bytes: Uint8Array; merged?: boolean; createdAt?: number; updatedAt: number; folderId?: string; role?: GraphRole; ownerId?: number; shared?: boolean; collaborative?: boolean }
export interface GraphFolder { id: string; title: string; parentId: string }
export interface GraphStorage {
  clipboardScope?: string
  /** `content: true` forces the full PRG even when lazy object opening is on. */
  read(id: string, options?: { content?: boolean }): Promise<GraphDocument | undefined>
  write(id: string, title: string, bytes: Uint8Array, expectedRevision: number, baseBytes?: Uint8Array): Promise<GraphDocument>
  collaborationCredentials?(id: string): Promise<{ url: string; token: string }>
  /** Cheap change probe (no content); enables live pull of remote saves. */
  head?(id: string): Promise<GraphHead>
  /** This user's last known server copy of an ordinary graph (may be stale; verify with read). */
  cached?(id: string): Promise<GraphDocument | undefined>
}
export interface GraphHead { revision: number; role: GraphRole; collaborative: boolean; updatedAt: number }
/** On by default; localStorage 'codeyun.project-graph.lazyObjectOpen' = '0' is the escape hatch. */
export const lazyObjectOpen = () => { try { return localStorage.getItem('codeyun.project-graph.lazyObjectOpen') !== '0' } catch { return true } }
const encode = (bytes: Uint8Array) => {
  let binary = ''
  for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192))
  return btoa(binary)
}
const document = (row: any): GraphDocument => ({ id: String(row.id), title: row.title, revision: row.revision,
  role: row.role, ownerId: row.ownerId, shared: row.shared ?? row.role !== 'manager',
  collaborative: row.collaborative === true,
  createdAt: row.createdAt, updatedAt: row.updatedAt, folderId: row.parentId ? String(row.parentId) : '',
  bytes: Uint8Array.from(atob(row.content ?? ''), c => c.charCodeAt(0)) })

/** One adapter belongs to one authenticated user. A late autosave must never
 * follow an account switch into somebody else's space. */
export function createGraphLibrary(account: Pick<AccountSession, 'getSnapshot' | 'getGeneration' | 'refreshAccessToken'>,
  options: { readTimeoutMs?: number; signal?: AbortSignal } = {},
) {
  const readTimeoutMs = options.readTimeoutMs ?? 30000
  const initial = account.getSnapshot()
  const generation = account.getGeneration()
  const ownerId = initial.user?.id ?? sessionUserId(initial.token) ?? undefined
  const cache = createDocumentCache(ownerId)
  // One early read per document (started before the file list), consumed by the editor's first read.
  const prefetched = new Map<string, { at: number; result: Promise<GraphDocument | undefined> }>()
  const check = () => {
    options.signal?.throwIfAborted()
    const user = account.getSnapshot()
    let subject: unknown, scope: unknown
    try { ({ sub: subject, scope } = JSON.parse(atob((user.token?.split('.')[1] ?? '').replace(/-/g, '+').replace(/_/g, '/')))) } catch { /* Invalid/absent session. */ }
    // Login updates the token before fetching the new profile. Guard both so
    // that brief intermediate state cannot write an old file into a new account.
    // Match create_user_access_token: identity is the immutable numeric ID;
    // usernames can change without changing ownership of this library.
    // Until /auth/me answers, the session token alone identifies the user.
    if (!user.token || generation !== account.getGeneration() || !ownerId || (user.user && ownerId !== user.user.id) || scope !== 'user-session' || subject !== String(ownerId)) throw new Error('用户已切换，请重新打开文件')
    return user.token
  }
  async function request(path = '', method = 'GET', body?: unknown, retry = true, transientAttempt = 0): Promise<any> {
    const token = check()
    // Reads get a bounded attempt; a write has no safe timeout because aborting
    // after the server received it would hide an applied (or lost) save.
    const read = method === 'GET', controller = read ? new AbortController() : undefined
    const deadline = controller && setTimeout(() => controller.abort(), readTimeoutMs)
    let response: Response, result: any
    try {
      const signal = controller && options.signal ? AbortSignal.any([controller.signal, options.signal]) : controller?.signal
      response = await fetch(`/api/project-graph/files${path}`, { method, signal,
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body) })
      check()
      if (response.status === 401 && retry && await account.refreshAccessToken()) { clearTimeout(deadline); return request(path, method, body, false, transientAttempt) }
      if (read && [502, 503, 504].includes(response.status)) result = undefined
      else result = await response.json().catch(() => {
        if (controller?.signal.aborted) throw new DOMException('timeout', 'AbortError')
        if (response.ok) throw new Error('图文件服务返回了无效数据')
        const message = `图文件服务暂时不可用（${response.status}），请稍后重试`
        throw [502, 503, 504].includes(response.status) ? transientError(message) : new Error(message)
      })
      check() // A slow body must not return the old account's content after a switch.
    } catch (error) {
      clearTimeout(deadline)
      check() // An account switch outranks any network failure.
      const network = error instanceof TypeError || (error as Error)?.name === 'AbortError'
      if (!network) throw error
      if (!read) throw transientError('网络连接中断，本次操作结果未知，请刷新确认后再重试')
      if (transientAttempt >= 3) throw transientError(controller!.signal.aborted ? '读取超时，请检查网络后重新打开' : '网络连接失败，请检查网络后重新打开')
      await new Promise(resolve => setTimeout(resolve, 500 * 2 ** transientAttempt))
      return request(path, method, body, retry, transientAttempt + 1)
    }
    clearTimeout(deadline)
    // A rolling backend restart can close an in-flight read at the gateway.
    // Retry only reads: replaying a create/save could duplicate submitted work.
    if (read && [502, 503, 504].includes(response.status) && transientAttempt < 3) {
      await new Promise(resolve => setTimeout(resolve, 500 * 2 ** transientAttempt))
      check()
      return request(path, method, body, retry, transientAttempt + 1)
    }
    result ??= await response.json().catch(() => {
      const message = `图文件服务暂时不可用（${response.status}），请稍后重试`
      throw [502, 503, 504].includes(response.status) ? transientError(message) : new Error(message)
    })
    check()
    if (!response.ok) throw new Error(result.detail ?? '文件操作失败')
    return result
  }
  const storage: GraphStorage = {
    clipboardScope: `codeyun.pg:user:${ownerId}`,
    async collaborationCredentials(id) {
      const claims = JSON.parse(atob(check().split('.')[1]!.replace(/-/g, '+').replace(/_/g, '/')))
      if (claims.exp * 1000 < Date.now() + 15000 && !await account.refreshAccessToken()) throw new Error('登录已过期，请重新登录')
      const token = check()
      const url = new URL(`/api/project-graph/files/${id}/collaboration/socket`, location.href)
      url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
      return { url: url.href, token }
    },
    // Lazy by default: an object-stored graph opens without downloading its PRG; the canvas
    // starts from the collaboration snapshot and falls back to read(id, { content: true }).
    async read(id, options) {
      const early = prefetched.get(id)
      prefetched.delete(id)
      if (early && !options?.content && Date.now() - early.at < 10000) return early.result
      const result = document(await request(`/${id}${lazyObjectOpen() && !options?.content ? '?content=false' : ''}`))
      if (result.collaborative) void cache.remove(id); else void cache.put(result)
      return result
    },
    cached: id => cache.get(id),
    async head(id) {
      const row = await request(`/${id}/head`)
      return { revision: row.revision, role: row.role, collaborative: row.collaborative === true, updatedAt: row.updatedAt }
    },
    async write(id, _title, bytes, expectedRevision, baseBytes) {
      const row = await request(`/${id}/content`, 'PUT', { content: encode(bytes), expectedRevision,
        baseContent: baseBytes ? encode(baseBytes) : undefined })
      const saved = { ...document(row), bytes: row.merged ? document(row).bytes : bytes, merged: row.merged === true }
      void cache.put(saved)
      return saved
    },
  }
  async function create(title: string, bytes: Uint8Array = new Uint8Array(), parentId = '', skipExisting = false) {
    return document(await request('', 'POST', { title, content: encode(bytes), parentId: Number(parentId), skipExisting }))
  }
  /** Server-side "save as": copies the graph's current state and keeps its document references. */
  async function copy(sourceId: string, title: string, parentId = '') {
    return document(await request('', 'POST', { title, sourceId: Number(sourceId), parentId: Number(parentId) }))
  }
  async function list() {
    const result = await request()
    return { documents: result.entries.filter((r: any) => r.kind === 'document').map(document) as GraphDocument[],
      folders: result.entries.filter((r: any) => r.kind === 'folder').map((r: any) => ({ id: String(r.id), title: r.title, parentId: r.parentId ? String(r.parentId) : '' })) as GraphFolder[],
      legacyBrowserImport: result.legacyBrowserImport as boolean }
  }
  async function change(action:
    | { type: 'folder'; folder: GraphFolder }
    | { type: 'remove-folder'; id: string }
    | { type: 'document'; id: string; title?: string; folderId?: string; remove?: boolean }) {
    if (action.type === 'folder') {
      const { folder } = action
      await request(folder.id ? `/${folder.id}` : '', folder.id ? 'PATCH' : 'POST', {
        kind: 'folder', title: folder.title, parentId: Number(folder.parentId),
      })
    } else if (action.type === 'remove-folder' || action.remove) { await request(`/${action.id}`, 'DELETE'); if (action.type === 'document') void cache.remove(action.id) }
    else await request(`/${action.id}`, 'PATCH', { title: action.title,
      parentId: action.folderId === undefined ? undefined : Number(action.folderId) })
  }
  /** The old DB has no owner. Only the explicitly designated migration owner
   * may claim it; never assign it to whoever happens to log in first. */
  async function migrateBrowser(listing?: { legacyBrowserImport: boolean }) {
    if (!(listing ?? await list()).legacyBrowserImport) return {}
    const doneKey = `codeyun.project-graph.browser-import:${ownerId}`
    try {
      const saved = JSON.parse(localStorage.getItem(doneKey) || 'null')
      if (saved?.ids) return saved.ids as Record<string, string>
    } catch { /* Resume the earlier import marker and recover tab mappings. */ }
    const legacy = await import('./legacyBrowserStorage')
    const oldFolders = await legacy.listGraphFolders(), oldDocs = await legacy.listBrowserGraphDocuments()
    const mapping = new Map<string, string>([['', '']])
    const pending = [...oldFolders]
    while (pending.length) {
      const index = pending.findIndex(f => mapping.has(f.parentId))
      if (index < 0) throw new Error('旧文件夹结构异常，原数据已保留')
      const folder = pending.splice(index, 1)[0]!
      const row = await request('', 'POST', { kind: 'folder', title: folder.title,
        parentId: Number(mapping.get(folder.parentId)), skipExisting: true })
      mapping.set(folder.id, String(row.id))
    }
    const ids: Record<string, string> = {}
    for (const doc of oldDocs) {
      const parent = mapping.get(doc.folderId ?? '')
      if (parent === undefined) throw new Error('旧文件目录缺失，原数据已保留')
      ids[doc.id] = (await create(doc.title, doc.bytes, parent, true)).id
    }
    const tabsKey = `codeyun.project-graph.tabs:${ownerId}`
    if (!localStorage.getItem(tabsKey)) {
      try {
        const oldTabs = JSON.parse(localStorage.getItem('codeyun.project-graph.tabs') || '[]')
        if (Array.isArray(oldTabs)) localStorage.setItem(tabsKey, JSON.stringify([...new Set(oldTabs.map(id => ids[id]).filter(Boolean))]))
      } catch { /* File migration does not depend on UI state. */ }
    }
    localStorage.setItem(doneKey, JSON.stringify({ ids }))
    return ids
  }
  const getAccess = (id: string): Promise<GraphAccess> => request(`/${id}/access`)
  const setAccess = (id: string, update: GraphAccessUpdate): Promise<GraphAccess> => request(`/${id}/access`, 'PUT', update)
  async function setCollaborative(id: string, enabled: boolean) {
    const latest = await storage.read(id)
    return request(`/${id}/collaboration`, enabled ? 'POST' : 'DELETE', enabled ? { expectedRevision: latest!.revision } : undefined)
  }
  /** Batch explorer commands are one server transaction, including folder subtrees. */
  async function operate(action: 'move' | 'copy' | 'delete', ids: string[], parentId = ''): Promise<{ entries: GraphDocument[]; ids: string[] }> {
    const result = await request('/operations', 'POST', { action, ids: ids.map(Number), parentId: Number(parentId) })
    if (action === 'delete') for (const id of result.ids) void cache.remove(String(id))
    return { entries: result.entries.map((row: any) => document({ ...row, content: '' })), ids: result.ids.map(String) }
  }
  const agentRequest = (id: string, path = '', method = 'GET', body?: unknown) => request(`/${id}/ai-agent${path}`, method, body)
  /** Reference changes are durable graph edits on the server (lease or revision
   * CAS); a created/promoted document commits atomically with its reference. */
  function nodeDocument(id: string, nodeId: string, action: NodeDocumentAction, documentId?: string): Promise<{ documentId: string | null; created?: boolean }> {
    const path = `/${id}/nodes/${encodeURIComponent(nodeId)}/document`
    return action === 'detach' ? request(path, 'DELETE') : request(path, 'POST', { action, documentId })
  }
  /** Explicit portable download: the saved PRG plus readable document snapshots. */
  async function portable(id: string): Promise<{ bytes: Uint8Array; unavailable: number }> {
    const read = () => fetch(`/api/project-graph/files/${id}/portable`, { signal: options.signal, headers: { Authorization: `Bearer ${check()}` } })
    let response = await read()
    if (response.status === 401 && await account.refreshAccessToken()) response = await read()
    check()
    if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail ?? `下载失败（${response.status}）`)
    const bytes = new Uint8Array(await response.arrayBuffer())
    check()
    return { bytes, unavailable: Number(response.headers.get('X-CodeYun-Unavailable-Documents') || 0) }
  }
  /** Readable graphs whose nodes reference a document (reverse of a node reference). */
  const documentGraphs = (documentId: string): Promise<{ graphs: { id: string; title: string; nodes: number }[] }> => request(`/documents/${encodeURIComponent(documentId)}/graphs`)
  /** The graph's agent view (nodes, graph, todos), same API the device agents use. */
  const agentView = (id: string, path: string, method = 'GET', body?: unknown) => request(`/${id}/agent${path}`, method, body)
  /** Start reading a document before the editor mounts (e.g. while the file list loads). */
  function prefetch(id: string) {
    if (!id || prefetched.has(id)) return
    const result = storage.read(id); result.catch(() => {})
    prefetched.set(id, { at: Date.now(), result })
  }
  return { ownerId, storage, prefetch, list, create, copy, change, operate, migrateBrowser, getAccess, setAccess, setCollaborative, agentRequest, nodeDocument, portable, documentGraphs, agentView }
}
