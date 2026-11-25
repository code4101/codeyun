import { useCallback, useState } from 'react'
import axios from 'axios'
import api, { getDeviceEntryPath } from '@/api'
import { errorMessage } from '@/api/httpErrors'
import { fetchRuntimeItemLogs, type RuntimeSource } from '@/api/runtime'
import { useCatalogPolling } from '@/components/catalog/useCatalogPolling'
import { runtimeTask, type RelatedProcess, type RuntimeTask } from './runtimeDetail'

export function taskPath(entryId: string, taskId: string, suffix = '') {
  return getDeviceEntryPath(entryId, `/task/${encodeURIComponent(taskId)}${suffix}`)
}

export async function fetchRelatedProcesses(entryId: string, taskId: string, signal: AbortSignal) {
  const response = await api.get<RelatedProcess[]>(taskPath(entryId, taskId, '/related_processes'), { signal })
  return response.data
}

async function commandLogs(entryId: string, taskId: string, signal: AbortSignal) {
  try {
    return (await fetchRuntimeItemLogs(entryId, 'command', taskId, 500, signal)).logs
  } catch (error) {
    const status = axios.isAxiosError(error) ? error.response?.status : null
    if (signal.aborted || (status !== 404 && status !== 405)) throw error
    const result = await api.get<{ logs: string[] }>(taskPath(entryId, taskId, '/logs'), { params: { n: 500 }, signal })
    return result.data.logs
  }
}

type Snapshot = { task: RuntimeTask | null; logs: string[]; error: string; accessDenied: boolean }
const empty: Snapshot = { task: null, logs: [], error: '', accessDenied: false }
const denied = (error: unknown) => axios.isAxiosError(error) && [401, 403].includes(error.response?.status ?? 0)

export function useRuntimeDetail(entryId: string, source: RuntimeSource, taskId: string) {
  const [snapshot, setSnapshot] = useState(empty)
  const read = useCallback(async (signal: AbortSignal) => {
    try {
      if (source === 'builtin') {
        const payload = await fetchRuntimeItemLogs(entryId, source, taskId, 500, signal)
        if (!signal.aborted) setSnapshot({ task: runtimeTask(payload, taskId, entryId), logs: payload.logs ?? [], error: '', accessDenied: false })
        return
      }
      const [task, logs] = await Promise.allSettled([
        api.get<RuntimeTask>(taskPath(entryId, taskId), { signal }), commandLogs(entryId, taskId, signal),
      ])
      if (signal.aborted) return
      const failures = [task, logs].flatMap(result => result.status === 'rejected' ? [result.reason] : [])
      const error = failures.map(errorMessage).join('；')
      if (failures.some(denied)) {
        setSnapshot({ ...empty, error, accessDenied: true })
        return
      }
      setSnapshot(previous => ({
        task: task.status === 'fulfilled' ? task.value.data : previous.task,
        logs: logs.status === 'fulfilled' ? logs.value ?? [] : previous.logs,
        error, accessDenied: false,
      }))
    } catch (failure) {
      if (!signal.aborted) setSnapshot(previous => ({
        ...(denied(failure) ? empty : previous), error: errorMessage(failure), accessDenied: denied(failure),
      }))
    }
  }, [entryId, source, taskId])

  return { ...snapshot, ...useCatalogPolling(read, 3000) }
}
