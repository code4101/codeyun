import axios from 'axios'
import { errorMessage } from '@/api/httpErrors'
import { getFanxiuKernelSchedulerCellLogs, type FanxiuKernelSchedulerCellLog } from '@/api/fanxiu/scheduler'

const historyLimit = 24
const entryLimit = 200
const latestEntryLimit = 80

interface Snapshot {
  cells: FanxiuKernelSchedulerCellLog[]
  index: number
  loading: boolean
  loaded: boolean
  error: string
}

/** The scheduler owns refresh timing. This store owns the Cell window and selected Cell. */
export function createSchedulerCellHistory() {
  let snapshot: Snapshot = { cells: [], index: 0, loading: false, loaded: false, error: '' }
  let active: { controller: AbortController; latestOnly: boolean; promise: Promise<void> } | undefined
  let disposed = false
  const listeners = new Set<() => void>()

  function update(fields: Partial<Snapshot>) {
    snapshot = { ...snapshot, ...fields }
    listeners.forEach(listener => listener())
  }

  function useCells(incoming: FanxiuKernelSchedulerCellLog[], latestOnly: boolean) {
    const selectedId = snapshot.cells[snapshot.index]?.id
    const head = incoming[0]
    const cells = !latestOnly ? incoming : head
      ? [head, ...snapshot.cells.filter(cell => cell.id !== head.id)].slice(0, historyLimit)
      : snapshot.cells
    update({ cells, index: Math.max(0, cells.findIndex(cell => cell.id === selectedId)), error: '', loaded: true })
  }

  function refresh({ latestOnly = false }: { latestOnly?: boolean } = {}) {
    if (disposed) return Promise.resolve()
    if (active && (latestOnly || !active.latestOnly)) return active.promise
    active?.controller.abort()
    const controller = new AbortController()
    const { signal } = controller
    const promise = getFanxiuKernelSchedulerCellLogs(latestOnly ? 1 : historyLimit,
      latestOnly ? latestEntryLimit : entryLimit, signal)
      .then(response => { if (!signal.aborted) useCells(response.cells || [], latestOnly) })
      .catch(error => {
        if (signal.aborted) return
        const status = axios.isAxiosError(error) ? error.response?.status : null
        const restricted = status === 401 || status === 403
        update({ ...(restricted ? { cells: [], index: 0 } : {}), error: errorMessage(error), loaded: true })
      })
      .finally(() => {
        if (active?.controller === controller) {
          active = undefined
          update({ loading: false })
        }
      })
    active = { controller, latestOnly, promise }
    update({ loading: true, error: '' })
    return promise
  }

  return {
    refresh,
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    step(offset: number) {
      const index = snapshot.index + offset
      if (index >= 0 && index < snapshot.cells.length) update({ index })
    },
    dispose() {
      disposed = true
      active?.controller.abort()
      active = undefined
      listeners.clear()
    },
  }
}

export type SchedulerCellHistoryStore = ReturnType<typeof createSchedulerCellHistory>
