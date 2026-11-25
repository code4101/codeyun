import { useLayoutEffect, useRef, useState } from 'react'
import { fetchDeviceDuplicateAnalysis, startDeviceDuplicateAnalysis, type DeviceDuplicateAnalysis, type DeviceFileSelector } from '@/api/deviceFiles'
import { errorMessage } from '@/api/httpErrors'
import { monitorPolledTask } from '@/utils/longTask'
import { pageSize, readDuplicateSettings, readyFilters, saveDuplicateSettings, type DuplicateSettings } from './duplicateSettings'

const failure = '重复文件分析失败'

export function useDuplicateAnalysis(entryId: string, request: DeviceFileSelector) {
  const pending = useRef<AbortController | null>(null)
  const [settings, setSettings] = useState(readDuplicateSettings)
  const [listing, setListing] = useState<DeviceDuplicateAnalysis | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useLayoutEffect(() => () => pending.current?.abort(), [])

  function update(changes: Partial<DuplicateSettings>) {
    const next = { ...settings, ...changes }
    pending.current?.abort()
    pending.current = null
    setSettings(next)
    setError('')
    setListing(null)
    setBusy(false)
    saveDuplicateSettings(next)
  }

  async function analyze(page = 1, taskId?: string) {
    if (!entryId || pending.current) return
    const controller = new AbortController()
    const { signal } = controller
    pending.current = controller
    setBusy(true)
    setError('')
    const poll = (id: string) => fetchDeviceDuplicateAnalysis(entryId, id, { page, page_size: pageSize }, signal)
    try {
      const first = taskId ? await poll(taskId) : await startDeviceDuplicateAnalysis(entryId, {
        ...request, recursive: true, rules: settings.rules, filter_rules: readyFilters(settings.filterRules),
        sort_mode: settings.sortMode, source: settings.source, min_size: settings.minSizeMb * 1024 * 1024,
        scan_limit: 200000, page, page_size: pageSize, snapshot_id: '',
      }, signal)
      signal.throwIfAborted()
      setListing(first)
      await monitorPolledTask({
        initial: first, poll: task => poll(task.task_id),
        isRunning: task => task.running && !signal.aborted,
        getUpdatedAt: task => task.updated_at,
        getError: task => task.status === 'failed' ? task.error || task.message || failure : '',
        pollIntervalMs: 1200,
        onUpdate: task => { if (!signal.aborted) setListing(task) },
      })
    } catch (error) {
      if (!signal.aborted) setError(errorMessage(error) || failure)
    } finally {
      if (pending.current === controller) pending.current = null
      if (!signal.aborted) setBusy(false)
    }
  }
  return { settings, update, listing, busy, error, analyze }
}
