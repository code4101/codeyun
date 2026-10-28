/** Optimistic first body of a blank node: typing starts at once in memory (plus a
 * localStorage draft) while the independent document is allocated in the
 * background; the draft is then written into that document. Allocation is the
 * idempotent per-node `create` (a node already linked returns its document), so a
 * retry after a lost response never creates a second document. Failures keep the
 * draft and surface `failed` for a visible retry. */
export type PendingStatus = 'creating' | 'saving' | 'saved' | 'failed'
export interface PendingDocumentDeps {
  graphId: string
  nodeId: string
  /** Idempotent per node: resolves the node's document ID (new or existing). */
  create(): Promise<string>
  save(documentId: string, value: unknown[]): Promise<void>
  storage?: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>
  clientKey?: string
  onChange?(state: { status: PendingStatus; documentId: string | null; error: string }): void
}

export const pendingDraftPrefix = (graphId: string) => `codeyun.project-graph.pending-document:${graphId}:`
export const pendingDraftKey = (graphId: string, nodeId: string, clientKey: string) =>
  `${pendingDraftPrefix(graphId)}${nodeId}:${clientKey}`

export function createPendingDocument(deps: PendingDocumentDeps) {
  const clientKey = deps.clientKey ?? crypto.randomUUID()
  const key = pendingDraftKey(deps.graphId, deps.nodeId, clientKey)
  let value: unknown[] = [], version = 0, savedVersion = 0
  let status: PendingStatus = 'creating', documentId: string | null = null, error = ''
  let running: Promise<void> | null = null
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
      status = 'saved'; notify()
      if (savedVersion === version) deps.storage?.removeItem(key)
    } catch (reason) {
      status = 'failed'; error = reason instanceof Error ? reason.message : String(reason); persist(); notify()
    }
  }
  const start = () => running ??= run().finally(() => { running = null })

  return {
    key, clientKey,
    get value() { return value },
    get status() { return status },
    get documentId() { return documentId },
    get error() { return error },
    /** Record input; once the document exists a save pass follows (unless failed). */
    input(next: unknown[]) {
      value = next; version++; persist()
      // A running pass picks the new version up in its save loop.
      if (documentId && status !== 'failed' && !running) void start()
    },
    start,
    retry: () => start(),
    /** Resolves when the current pass ends; a pass started by later input is awaited too. */
    async settled() { while (running) await running; if (documentId && savedVersion < version && status !== 'failed') { await start(); } },
  }
}
