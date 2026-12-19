/** Optimistic first body of a blank node: typing starts at once in memory (plus a
 * localStorage draft) while the independent document is allocated in the
 * background; the draft is then written into that document. Allocation is the
 * idempotent per-node `create` (a node already linked returns its document), so a
 * retry after a lost response never creates a second document. Nothing is created
 * before the first input (`idle`), so merely entering edit mode writes nothing.
 * Transient failures (gateway 502/503/504, dropped connection) retry by themselves
 * with backoff (`retrying`); only a final or persistent failure surfaces `failed`
 * for a visible retry. The draft is kept throughout. */
import { isTransientError } from './transientError'
import { createUuid } from '@/utils/randomId'
export type PendingStatus = 'idle' | 'creating' | 'saving' | 'retrying' | 'saved' | 'failed'
export interface PendingDocumentDeps {
  graphId: string
  nodeId: string
  /** Idempotent per node: resolves the node's document ID (new or existing). */
  create(): Promise<string>
  save(documentId: string, value: unknown[]): Promise<void>
  storage?: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
  clientKey?: string
  /** Backoff before automatic retry n (0-based); undefined ends retrying. */
  retryDelay?(attempt: number): number | undefined
  onChange?(state: { status: PendingStatus; documentId: string | null; error: string }): void
}

export const pendingDraftPrefix = (graphId: string) => `codeyun.project-graph.pending-document:${graphId}:`
export const pendingDraftKey = (graphId: string, nodeId: string, clientKey: string) =>
  `${pendingDraftPrefix(graphId)}${nodeId}:${clientKey}`

export function createPendingDocument(deps: PendingDocumentDeps) {
  const clientKey = deps.clientKey ?? createUuid()
  const key = pendingDraftKey(deps.graphId, deps.nodeId, clientKey)
  let value: unknown[] = [], version = 0, savedVersion = 0
  let status: PendingStatus = 'idle', documentId: string | null = null, error = ''
  let running: Promise<void> | null = null, retryTimer: ReturnType<typeof setTimeout> | undefined, attempts = 0, stopped = false
  // About two minutes in total: covers a backend restart, not a real outage.
  const retryDelay = deps.retryDelay ?? ((attempt: number) => attempt < 8 ? Math.min(1000 * 2 ** attempt, 30000) : undefined)
  const notify = () => deps.onChange?.({ status, documentId, error })
  const persist = () => { try { deps.storage?.setItem(key, JSON.stringify({ value, documentId })) } catch { /* memory copy remains */ } }

  async function run() {
    try {
      status = documentId ? 'saving' : 'creating'; error = ''; notify()
      documentId ??= await deps.create()
      persist()
      // Typing during a save is saved by the next pass; nothing is dropped.
      while (savedVersion < version) {
        status = 'saving'; notify()
        const target = version, snapshot = value
        await deps.save(documentId, snapshot)
        savedVersion = target
      }
      attempts = 0
      status = 'saved'; notify()
      if (savedVersion === version) deps.storage?.removeItem(key)
    } catch (reason) {
      error = reason instanceof Error ? reason.message : String(reason); persist()
      const delay = !stopped && isTransientError(reason) ? retryDelay(attempts) : undefined
      if (delay === undefined) { status = 'failed'; notify(); return }
      attempts++; status = 'retrying'; notify()
      retryTimer = setTimeout(() => { retryTimer = undefined; void start() }, delay)
    }
  }
  const start = () => {
    if (stopped) return Promise.resolve()
    clearTimeout(retryTimer); retryTimer = undefined
    return running ??= run().finally(() => { running = null })
  }

  return {
    key, clientKey,
    get value() { return value },
    get status() { return status },
    get documentId() { return documentId },
    get error() { return error },
    /** Record input; the first one allocates the document, later ones save (unless failed or waiting to retry). */
    input(next: unknown[]) {
      value = next; version++; persist()
      // A running pass picks the new version up in its save loop.
      if (!['failed', 'retrying'].includes(status) && !running) void start()
    },
    start,
    retry: () => { attempts = 0; return start() },
    /** Resolves when the current pass ends; a pass started by later input is awaited too. */
    async settled() {
      if (retryTimer) await start()
      while (running) await running
      if (documentId && savedVersion < version && status !== 'failed') await start()
    },
    /** Stops automatic retries (the owner unmounted); the localStorage draft resumes later. */
    stop() { stopped = true; clearTimeout(retryTimer); retryTimer = undefined },
  }
}
