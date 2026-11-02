import type { GraphDocument, GraphStorage } from './storage'
import { createWriteQueue } from './writeQueue.ts'

/** Host revision/base for one open ordinary graph. Writes, remote probes and
 * accepts share one queue, so every write uses the revision/base committed
 * before it and a remote revision is adopted only after the frame accepted it.
 * Queued tasks never wait for the frame (no host<->frame deadlock). */
export function createDocumentSync(storage: GraphStorage, id: string, title: () => string) {
  const enqueue = createWriteQueue()
  let revision = 0, baseBytes: Uint8Array | undefined, readOnly = false, collaborative = false, closed = false
  let offered: { revision: number; bytes: Uint8Array } | undefined
  // A full read already in hand (the verification of a cached open): the next pull uses it.
  let fresh: GraphDocument | undefined
  return {
    get revision() { return revision },
    get readOnly() { return readOnly },
    open(document: GraphDocument | undefined) {
      revision = document?.revision ?? 0
      baseBytes = document?.bytes
      readOnly = document?.role === 'viewer'
      collaborative = !!document?.collaborative
    },
    close() { closed = true },
    /** Hand over a server read made outside the queue; true when it is newer than the host's copy. */
    offer(document: GraphDocument) {
      if (document.revision <= revision && !!document.collaborative === collaborative && (document.role === 'viewer') === readOnly) return false
      if (!fresh || document.revision >= fresh.revision) fresh = document
      return true
    },
    write(bytes: Uint8Array) {
      return enqueue(async () => {
        if (closed) throw new Error('编辑器已关闭')
        const saved = await storage.write(id, title(), bytes, revision, baseBytes)
        revision = saved.revision
        baseBytes = saved.bytes
        return saved
      })
    },
    /** Offer the latest content only when the server revision advanced past both
     * the host and the frame's last seen (`known`, e.g. a kept conflict). */
    pull(known: number) {
      return enqueue(async () => {
        if (closed || !storage.head) return null
        let latest = fresh
        fresh = undefined
        if (!latest) {
          const head = await storage.head(id)
          if (head.collaborative !== collaborative || (head.role === 'viewer') !== readOnly)
            return { reopen: '文档协作模式或权限已变更，请重新打开以继续编辑' }
          if (head.revision <= Math.max(revision, known)) return { revision: head.revision }
          latest = await storage.read(id)
        } else if (!!latest.collaborative !== collaborative || (latest.role === 'viewer') !== readOnly)
          return { reopen: '文档协作模式或权限已变更，请重新打开以继续编辑' }
        if (closed || !latest) return null
        // Never offer an archive older than what the host or frame already has.
        if (latest.revision <= Math.max(revision, known)) return { revision: latest.revision }
        if (!!latest.collaborative !== collaborative) return { reopen: '文档协作模式已变更，请重新打开以继续编辑' }
        offered = { revision: latest.revision, bytes: latest.bytes }
        return { revision: latest.revision, bytes: latest.bytes, baseBytes: baseBytes ?? null }
      })
    },
    accept(accepted: number) {
      return enqueue(async () => {
        const value = offered
        offered = undefined
        if (closed) return revision
        if (value && value.revision === accepted && value.revision > revision) { revision = value.revision; baseBytes = value.bytes }
        return revision
      })
    },
  }
}
