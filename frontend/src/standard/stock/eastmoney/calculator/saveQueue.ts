import type { AccountSession } from '@/features/account/accountSession'
import { saveEastmoneyCalculatorWorkspace, type EastmoneyCalculatorItem } from '@/api/eastmoney'

const editors = new WeakMap<AccountSession, { generation: number; queue: ReturnType<typeof createQueue> }>()

export function calculatorSaveQueue(account: AccountSession) {
  const generation = account.getGeneration()
  const existing = editors.get(account)
  if (existing?.generation === generation) return existing.queue
  const isCurrent = () => account.getGeneration() === generation && Boolean(account.getSnapshot().token)
  const queue = createQueue(isCurrent)
  const unsubscribe = account.subscribe(() => {
    if (isCurrent()) return
    queue.cancel()
    unsubscribe()
  })
  editors.set(account, { generation, queue })
  return queue
}

function createQueue(isCurrent: () => boolean) {
  let pending: EastmoneyCalculatorItem[] | null = null
  let controller: AbortController | null = null
  let running: Promise<void> | null = null
  let timer: number | undefined
  let status: 'idle' | 'saving' | 'error' = 'idle'
  const listeners = new Set<() => void>()
  function setStatus(next: typeof status) {
    if (next === status) return
    status = next
    listeners.forEach(listener => listener())
  }

  async function drain() {
    while (pending && isCurrent()) {
      const items = pending
      pending = null
      controller = new AbortController()
      try {
        await saveEastmoneyCalculatorWorkspace(items, controller.signal)
      } catch {
        if (isCurrent()) {
          pending ??= items
          setStatus('error')
        }
        return
      } finally {
        controller = null
      }
    }
    setStatus('idle')
  }

  function flush() {
    window.clearTimeout(timer)
    if (running || !pending || !isCurrent()) return running ?? Promise.resolve()
    setStatus('saving')
    running = drain().finally(() => { running = null })
    return running
  }

  return {
    flush,
    getPending: () => pending,
    getSnapshot: () => status,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    schedule(items: EastmoneyCalculatorItem[]) {
      if (!isCurrent()) return
      pending = items
      setStatus('saving')
      window.clearTimeout(timer)
      timer = window.setTimeout(() => void flush(), 500)
    },
    cancel() {
      window.clearTimeout(timer)
      pending = null
      controller?.abort()
      setStatus('idle')
    },
  }
}
