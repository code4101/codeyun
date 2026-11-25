import { fetchCodexOverviewForEntry, type CodexOverviewResponse, type CodexThreadSummary } from '@/api/codexSessions'
import type { Device } from '@/api/deviceEntries'
import { errorMessage } from '@/api/httpErrors'

export const ALL_HISTORY_DEVICES = '__all__'
export const HISTORY_PAGE_SIZE = 100
const MAX_OVERVIEW_PAGE_SIZE = 2000

export type HistoryThread = CodexThreadSummary & {
  source_entry_id: string
  source_device_name: string
  source_root_dir?: string
}

export interface HistoryIndex {
  threads: HistoryThread[]
  total: number
  rootDir?: string
  warning?: string
}

export interface HistorySource {
  entryId: string
  devices: readonly Device[]
  rootDir?: string
}

export function threadKey(thread: HistoryThread) {
  return JSON.stringify([thread.source_entry_id, thread.source_root_dir ?? '', thread.id])
}

export function historyTimestamp(value?: number | string | null) {
  if (value == null || value === '') return 0
  const numeric = Number(value)
  if (Number.isFinite(numeric)) return numeric < 1_000_000_000_000 ? numeric * 1000 : numeric
  return Date.parse(String(value)) || 0
}

function sortThreads(threads: HistoryThread[]) {
  return threads.sort((left, right) =>
    historyTimestamp(right.updated_at) - historyTimestamp(left.updated_at)
    || historyTimestamp(right.created_at) - historyTimestamp(left.created_at)
    || threadKey(right).localeCompare(threadKey(left)))
}

function readThreads(payload: CodexOverviewResponse, device: Device, requestedRoot?: string): HistoryThread[] {
  return payload.groups.flatMap(group => group.threads.map(thread => ({
    ...thread,
    source_entry_id: device.id,
    source_device_name: device.name || device.device_id,
    source_root_dir: payload.root_dir || requestedRoot,
  })))
}

async function readPrefix(device: Device, count: number, signal: AbortSignal) {
  const threads: HistoryThread[] = []
  let total = 0
  for (let offset = 0; offset < count;) {
    const payload = await fetchCodexOverviewForEntry(device.id, {
      threadOffset: offset,
      threadLimit: Math.min(count - offset, MAX_OVERVIEW_PAGE_SIZE),
      timeoutMs: device.mode === 'remote' ? 4000 : undefined,
      signal,
    })
    const batch = readThreads(payload, device)
    threads.push(...batch)
    total = payload.total_threads
    offset += batch.length
    if (!batch.length || offset >= total) break
  }
  return { threads, total }
}

export async function loadHistoryIndex(source: HistorySource, page: number, signal: AbortSignal): Promise<HistoryIndex> {
  const offset = (page - 1) * HISTORY_PAGE_SIZE
  if (source.entryId !== ALL_HISTORY_DEVICES) {
    const device = source.devices[0]
    if (!device) return { threads: [], total: 0 }
    const payload = await fetchCodexOverviewForEntry(device.id, {
      rootDir: source.rootDir, threadOffset: offset, threadLimit: HISTORY_PAGE_SIZE, signal,
    })
    return {
      threads: sortThreads(readThreads(payload, device, source.rootDir)),
      total: payload.total_threads,
      rootDir: payload.root_dir || source.rootDir,
    }
  }

  const results = await Promise.allSettled(source.devices.map(device => readPrefix(device, offset + HISTORY_PAGE_SIZE, signal)))
  const fulfilled: HistoryIndex[] = []
  const failed: string[] = []
  results.forEach((result, index) => {
    if (result.status === 'fulfilled') fulfilled.push(result.value)
    else failed.push(`${source.devices[index].name}（${errorMessage(result.reason)}）`)
  })
  signal.throwIfAborted()
  const warning = failed.length ? `${failed.length} 台设备读取失败：${failed.join('；')}` : undefined
  if (warning && !fulfilled.length) throw new Error(warning)
  return {
    threads: sortThreads(fulfilled.flatMap(result => result.threads)).slice(offset, offset + HISTORY_PAGE_SIZE),
    total: fulfilled.reduce((sum, result) => sum + result.total, 0),
    warning: warning ? `${warning}，已显示其余设备` : undefined,
  }
}
