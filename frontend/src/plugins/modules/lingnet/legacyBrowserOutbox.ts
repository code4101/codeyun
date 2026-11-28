import { acceptBrowserDraft, drop, readLocalOutbox, type LocalItem } from '@lingnet/chat/localOutbox'
import { clearLocalAttachments, loadLocalAttachments } from '@lingnet/chat/localAttachmentStore'
import { stoppedAtMigrationHold } from '@lingnet/chat/outboxRecovery'

const api = '/api/lingnet2/api'
const harnesses = new Set(['codex', 'claude-code', 'dsh'])
const identifier = /^[\w-]{1,100}$/

export interface BrowserHandoffState {
  waiting: number
  blocked: number
  review: BrowserHandoffReview[]
  unowned: number
  storageUnavailable?: true
}

type ContinuationPermission = 'read-only' | 'runner-default'
type ReviewReason = 'delivery' | 'permission' | 'access' | 'attachment' | 'target' | 'rejected'

export interface BrowserHandoffChoice {
  id: string
  snapshot: string
  permission: ContinuationPermission
}

export interface BrowserHandoffReview {
  id: string
  text: string
  files: string[]
  session?: string
  reason: ReviewReason
  choice?: BrowserHandoffChoice
}

class ReviewRequired extends Error {
  constructor(readonly reason: ReviewReason) { super(reason) }
}

function identity(item: LocalItem) {
  return JSON.stringify([item.owner, item.ai, item.session_id, item.channel, item.text, item.attachments, item.cached_attachments,
    item.steer, item.options, item.request_id, item.run_id, item.thread_id, item.draft_id, item.draft_folder, item.child])
}

const draftAddressKey = (owner: string) => `lingnet:handoff-drafts:${owner}`

export function transferredDraft(owner: string, ai: string, draftId: string): string | undefined {
  try {
    const id: unknown = JSON.parse(localStorage.getItem(draftAddressKey(owner)) || '{}')[`${ai}/${draftId}`]
    if (typeof id === 'string' && identifier.test(id)) return id
  } catch { /* The original draft remains visible if storage is inaccessible. */ }
}

function forgetAccepted(item: LocalItem, signal: AbortSignal, draftSession?: string) {
  signal.throwIfAborted()
  const current = readLocalOutbox().find(row => row.id === item.id)
  if (!current || identity(current) !== identity(item)) return
  if (draftSession) {
    if (item.draft_id && item.owner) {
      const key = draftAddressKey(item.owner)
      const saved = Object.entries(JSON.parse(localStorage.getItem(key) || '{}'))
        .filter(([draft]) => draft !== `${item.ai}/${item.draft_id}`).slice(-255)
      saved.push([`${item.ai}/${item.draft_id}`, draftSession])
      localStorage.setItem(key, JSON.stringify(Object.fromEntries(saved)))
    }
    acceptBrowserDraft(item, draftSession)
  } else drop(item.id)
  if (item.cached_attachments?.length) void clearLocalAttachments(item.id).catch(() => {})
}

/** The legacy browser remains the durable owner until a receipt is observed. */
export async function handoffLegacyBrowserOutbox(owner: string, token: string, signal: AbortSignal,
  choice?: BrowserHandoffChoice): Promise<BrowserHandoffState> {
  function request(path: string, options: RequestInit = {}) {
    const headers = new Headers(options.headers)
    headers.set('Authorization', `Bearer ${token}`)
    return fetch(path, { ...options, headers, cache: 'no-store', redirect: 'error',
      signal: AbortSignal.any([signal, AbortSignal.timeout(120_000)]) })
  }

  async function filesFor(item: LocalItem) {
    const files: File[] = []
    for (const file of item.attachments) {
      const response = await request('/api/lingnet/admin/chat/uploads/file?path=' + encodeURIComponent(file.path))
      if (!response.ok) {
        if (response.status === 404 || response.status === 410) throw new ReviewRequired('attachment')
        throw response.status
      }
      const bytes = await response.blob()
      if (bytes.size !== file.size) throw new ReviewRequired('attachment')
      files.push(new File([bytes], file.name, { type: file.media_type || bytes.type }))
    }
    const expected = item.cached_attachments ?? []
    if (expected.length) {
      const cached = await loadLocalAttachments(item.id)
      if (cached.length !== expected.length) throw new ReviewRequired('attachment')
      for (const descriptor of expected) {
        const file = cached.find(entry => entry.key === descriptor.key)
        if (!file || file.name !== descriptor.name || file.media_type !== descriptor.media_type || file.kind !== descriptor.kind) {
          throw new ReviewRequired('attachment')
        }
        files.push(new File([file.file], file.name, { type: file.media_type }))
      }
    }
    return files
  }

  async function submit(item: LocalItem, id: string, target: object, expected: string, options: object = {}) {
    const body = new FormData()
    body.set('payload', JSON.stringify({ id, owner, target, text: item.text, ...options }))
    for (const file of await filesFor(item)) body.append('files', file, file.name)
    const current = readLocalOutbox().find(row => row.id === item.id)
    if (!current || identity(current) !== identity(item) || !canReplay(current)) throw 425
    const response = await request(api + '/submissions', { method: 'POST', body })
    if (response.status === 422) {
      const result = await response.json().catch(() => null)
      if (result?.detail === '旧版会话权限未开放，请选择本条运行权限') throw new ReviewRequired('permission')
    }
    if (!response.ok) throw response.status
    const result = await response.json()
    if (result?.queued !== true || result?.session?.id !== expected || result?.session?.ai !== item.ai) throw 422
  }

  function canReplay(item: LocalItem) {
    return !item.run_id && !item.uncertain && (!item.error || item.retryable === true || stoppedAtMigrationHold(item))
  }

  async function permissionFor(session: string) {
    const response = await request(`${api}/sessions/${session}`)
    if (!response.ok) throw response.status
    const { continuationPermission }: { continuationPermission?: unknown } = await response.json()
    return continuationPermission === 'read-only' || continuationPermission === 'runner-default'
      ? continuationPermission : undefined
  }

  async function transferTerminal(item: LocalItem) {
    if (item.ai !== 'claude-code' || !item.session_id || !/^[\w-]{8,64}$/.test(item.id)) throw 409
    const response = await request(`${api}/legacy-browser-terminals/${item.session_id}/${item.id}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ owner, text: item.text, steer: item.steer, attachments: item.attachments,
        replay: canReplay(item) && !item.cached_attachments?.length }),
    })
    if (!response.ok) throw response.status
    const receipt = await response.json()
    if (receipt?.state !== 'retired' && receipt?.state !== 'queued') throw 422
  }

  async function transferDraft(item: LocalItem) {
    const thread = item.thread_id ?? item.id
    const requestId = item.request_id || item.id
    if (thread !== item.id || !identifier.test(requestId)) throw 409
    const targetId = 'legacy-draft-' + thread
    if (!identifier.test(targetId)) throw 422
    const receipt = await request(`${api}/legacy-browser-drafts/${item.ai}/${targetId}/${requestId}`)
    if (!receipt.ok) throw receipt.status
    const { session } = await receipt.json()
    if (session !== null) {
      if (session?.ai !== item.ai || typeof session.id !== 'string' || !identifier.test(session.id) ||
          (item.session_id && session.id !== item.session_id)) throw 422
      return session.id as string
    }
    const folder = item.draft_folder ?? item.child?.folder
    if (!folder || item.session_id || item.steer || !canReplay(item) || item.options.embedded === '1') throw 409
    const { model, effort, cwd, resource, permission_mode: permission } = item.options
    const draft = { ai: item.ai, id: targetId, folder, parent: item.child?.parent ?? null }
    await submit(item, requestId, { draft }, targetId, {
      ...(model ? { model } : {}), ...(effort ? { effort, draftEffort: effort } : {}), ...(cwd ? { cwd } : {}),
      legacyDraft: { resource, ...(permission ? { permission } : {}) },
    })
    return targetId
  }

  async function transfer() {
    const state: BrowserHandoffState = { waiting: 0, blocked: 0, review: [], unowned: 0 }
    const blocked = new Map<string, 'waiting' | 'blocked'>()
    for (const original of readLocalOutbox()) {
      signal.throwIfAborted()
      const item = readLocalOutbox().find(row => row.id === original.id)
      if (!item) continue
      if (!item.owner) { state.unowned++; continue }
      if (item.owner !== owner) continue
      const key = `${item.channel ?? 'chat'}/${item.ai}/${item.session_id ?? item.thread_id ?? item.id}`
      const prior = blocked.get(key)
      if (prior) { state[prior]++; continue }
      const session = harnesses.has(item.ai) && item.session_id && identifier.test(item.session_id)
        ? `${item.ai}/${item.session_id}` : undefined
      const selected = choice?.id === item.id && choice.snapshot === identity(item) ? choice.permission : undefined
      try {
        if (!harnesses.has(item.ai) || (item.session_id && !session) || !identifier.test(item.id)) throw new ReviewRequired('target')
        if (item.channel === 'terminal') {
          await transferTerminal(item)
          forgetAccepted(item, signal)
          continue
        }
        if (!item.session_id || (item.run_id && item.thread_id === item.id)) {
          forgetAccepted(item, signal, await transferDraft(item))
          continue
        }
        const receipt = await request(`${api}/sessions/${item.ai}/${item.session_id}/legacy-browser-submission/${item.id}`)
        if (!receipt.ok) throw receipt.status
        const status = await receipt.json()
        if (typeof status?.accepted !== 'boolean' || typeof status?.archived !== 'boolean') throw 422
        if (!status.accepted) {
          if (!canReplay(item)) throw new ReviewRequired('delivery')
          if (selected && (item.steer || !session || await permissionFor(session) !== selected)) throw new ReviewRequired('permission')
          await submit(item, item.id, { session: { ai: item.ai, id: item.session_id } }, item.session_id,
            { ...(status.archived ? { reopenArchived: true } : {}), ...(item.steer ? { legacyBrowserGuide: true } : {}),
              ...(selected ? { continuationPermission: selected } : {}) })
        }
        forgetAccepted(item, signal)
      } catch (error) {
        signal.throwIfAborted()
        const retryable = error === 401 || error === 408 || error === 425 || error === 429
        const reason = error instanceof ReviewRequired ? error.reason : error === 403 ? 'access' :
          error === 404 ? 'target' : error === 409 ? 'delivery' :
            typeof error === 'number' && error >= 400 && error < 500 && !retryable ? 'rejected' : undefined
        blocked.set(key, reason ? 'blocked' : 'waiting')
        if (!reason) { state.waiting++; continue }
        const row: BrowserHandoffReview = { id: item.id, text: item.text, reason, session,
          files: [...(item.attachments ?? []), ...(item.cached_attachments ?? [])].map(file => file.name) }
        if (reason === 'permission' && session && item.channel !== 'terminal' && !item.steer && canReplay(item)) {
          const permission = await permissionFor(session).catch(() => undefined)
          if (permission) row.choice = { id: item.id, snapshot: identity(item), permission }
        }
        state.review.push(row)
      }
    }
    return state
  }

  // Multiple open tabs can see the same queue. The receipt also protects
  // retries made after a disconnect between server acceptance and local cleanup.
  return navigator.locks ? navigator.locks.request('lingnet-browser-outbox-handoff', { signal }, transfer) : transfer()
}
