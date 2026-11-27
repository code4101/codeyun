import type { ReactNode } from 'react'
import { createPortal, flushSync } from 'react-dom'
import { createRoot, type Root } from 'react-dom/client'

/** Commit React views before the conversation host's nextTick scroll measurements. */
export function lingnetPortalBatch(signal: AbortSignal) {
  const rows = new Map<HTMLElement, { id: number; content: ReactNode }>()
  let root: Root | undefined
  let nextId = 0
  let scheduled = false
  let committed = Promise.resolve()

  function update() {
    if (scheduled || signal.aborted) return
    scheduled = true
    committed = new Promise<void>(resolve => queueMicrotask(() => {
      scheduled = false
      try {
        if (signal.aborted || (!root && !rows.size)) return
        const view = root ??= createRoot(document.createElement('div'))
        flushSync(() => view.render([...rows].map(([target, { id, content }]) => createPortal(content, target, id))))
      } finally { resolve() }
    }))
  }

  signal.addEventListener('abort', () => {
    rows.clear()
    queueMicrotask(() => root?.unmount())
  }, { once: true })

  return {
    afterCommit: () => committed,
    set(target: HTMLElement, content: ReactNode) {
      if (signal.aborted) return
      rows.set(target, { id: rows.get(target)?.id ?? ++nextId, content })
      update()
    },
    remove(target: HTMLElement) { if (rows.delete(target)) update() },
  }
}
