import api, { getDeviceEntryPath } from '@/api'
import type { Device } from '@/api/deviceEntries'
import { fetchRuntimeStatus, type RuntimeItem, type RuntimeStatusResponse } from '@/api/runtime'

type LegacyTask = Pick<RuntimeItem, 'id' | 'command' | 'cwd' | 'description' | 'schedule'
  | 'schedule_policy' | 'schedule_state' | 'schedule_status' | 'next_run_at' | 'timeout' | 'status'> & { name: string }

const selectionKey = 'codeyun.runtime-selected-device.v1'
const cacheTtl = 10 * 60 * 1000

export interface RuntimeReading {
  runtime: RuntimeStatusResponse
  legacy: boolean
}

export function readSelectedDevice(accountId: number) {
  try { return localStorage.getItem(`${selectionKey}:${accountId}`) ?? localStorage.getItem(selectionKey) ?? '' }
  catch { return '' }
}

export function storeSelectedDevice(accountId: number, entryId: string) {
  try { localStorage.setItem(`${selectionKey}:${accountId}`, entryId) }
  catch { /* The URL still retains the current entry. */ }
}

function cacheKey(accountId: number, entryId: string) {
  return `codeyun.runtime-status.v2:${accountId}:${entryId}`
}

export function readRuntimeCache(accountId: number, device: Device): RuntimeReading | undefined {
  try {
    const key = cacheKey(accountId, device.id)
    const cached = JSON.parse(localStorage.getItem(key) || 'null') as { savedAt: number; reading: RuntimeReading } | null
    if (cached && Date.now() - cached.savedAt <= cacheTtl && Array.isArray(cached.reading?.runtime?.items)
      && cached.reading.runtime.device_id === device.device_id) return cached.reading
    if (cached) localStorage.removeItem(key)
  } catch { /* The next successful request replaces malformed cache data. */ }
}

export function storeRuntimeCache(accountId: number, entryId: string, reading?: RuntimeReading) {
  try {
    const key = cacheKey(accountId, entryId)
    if (reading) localStorage.setItem(key, JSON.stringify({ savedAt: Date.now(), reading }))
    else localStorage.removeItem(key)
  } catch { /* Runtime state remains available in memory. */ }
}

export function runtimeErrorStatus(error: unknown) {
  return (error as { response?: { status?: number } } | null)?.response?.status
}

export async function loadRuntime(device: Device, signal: AbortSignal): Promise<RuntimeReading> {
  try {
    return { runtime: await fetchRuntimeStatus(device.id, signal), legacy: false }
  } catch (error) {
    if (signal.aborted || runtimeErrorStatus(error) !== 404) throw error
  }
  const { data: tasks } = await api.get<LegacyTask[]>(getDeviceEntryPath(device.id, '/task/'), { signal })
  const group = { id: 'service:legacy', kind: 'service' as const, title: '兼容旧任务接口 · 服务' }
  const items = tasks.map<RuntimeItem>(task => ({
    id: `command:${task.id}`, key: task.id, kind: 'service', source: 'command',
    group_id: group.id, group_title: group.title, title: task.name, description: task.description,
    command: task.command, cwd: task.cwd, runtime_kind: 'service', schedule: task.schedule,
    schedule_policy: task.schedule_policy, schedule_state: task.schedule_state, schedule_status: task.schedule_status,
    schedule_label: task.schedule || '', next_run_at: task.next_run_at, timeout: task.timeout, order: 0,
    active: Boolean(task.status?.running), status: task.status || { running: false },
    actions: ['start', 'stop', 'logs', 'delete', 'reorder'], raw: { ...task, entry_id: device.id },
  }))
  return {
    legacy: true,
    runtime: { device_id: device.device_id, device: {}, groups: [group], items, queue: null, runner_running: false, next_wake_at: null },
  }
}
