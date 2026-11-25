import { useCallback, useState } from 'react'
import axios from 'axios'
import { getFanxiuKernelSchedulerLogs, type FanxiuKernelSchedulerLogEntry } from '@/api/fanxiu/scheduler'
import { errorMessage } from '@/api/httpErrors'
import { useCatalogPolling } from '@/components/catalog/useCatalogPolling'

type State = { rows: FanxiuKernelSchedulerLogEntry[]; loaded: boolean; error: string }

export function useSchedulerLogs(scope: string, itemId: string, subtaskId: string) {
  const [state, setState] = useState<State>({ rows: [], loaded: false, error: '' })
  const read = useCallback(async (signal: AbortSignal) => {
    try {
      const { entries } = await getFanxiuKernelSchedulerLogs(1000, scope, itemId, signal)
      if (signal.aborted) return
      const rows = (entries ?? []).filter(entry => !subtaskId || entry.subtask_id === subtaskId
        || entry.message.includes(`[subtask:${subtaskId}]`)).reverse()
      setState(previous => ({
        rows: previous.rows.length === rows.length && rows.every((entry, index) => entry.id === previous.rows[index].id)
          ? previous.rows : rows,
        loaded: true,
        error: '',
      }))
    } catch (failure) {
      if (signal.aborted) return
      const status = axios.isAxiosError(failure) ? failure.response?.status : null
      setState(previous => ({ rows: status === 401 || status === 403 ? [] : previous.rows, loaded: true, error: errorMessage(failure) }))
    }
  }, [scope, itemId, subtaskId])

  return { ...state, ...useCatalogPolling(read, 30_000) }
}
