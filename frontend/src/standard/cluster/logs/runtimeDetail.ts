import type { RuntimeItemLogsResponse } from '@/api/runtime'

export interface TaskFields {
  name: string
  command: string
  cwd: string
  description: string
  device_id: string
  schedule: string
  timeout: number | null
}

export interface RuntimeTask extends TaskFields {
  id: string
  kind?: string
  schedule_label?: string
  action_labels?: Record<string, string>
  action_success_messages?: Record<string, string>
  action_error_messages?: Record<string, string>
  status: {
    running: boolean
    pid?: number
    started_at?: number | string | null
    finished_at?: number | string | null
    cpu_percent?: number
    memory_rss?: number
    message?: string
  }
}

export interface RelatedProcess {
  pid: number
  name: string
  exe?: string
  cmdline: string
  cmd_args?: string
  started_at?: number | string
  memory_rss?: number
  score: number
}

export function runtimeTask(payload: RuntimeItemLogsResponse, key: string, entryId: string): RuntimeTask {
  const status = payload.status ?? {}
  const latest = status.latest_run ?? {}
  return {
    id: payload.key || key, name: payload.title || payload.key || key, kind: payload.kind,
    command: payload.command || payload.description || '', description: payload.description || '',
    cwd: payload.cwd || '', device_id: entryId, schedule: payload.schedule || '',
    schedule_label: payload.schedule_label || '', timeout: payload.timeout ?? null,
    action_labels: payload.action_labels,
    action_success_messages: payload.action_success_messages,
    action_error_messages: payload.action_error_messages,
    status: {
      running: Boolean(status.running || payload.active),
      pid: status.pid, started_at: status.started_at ?? latest.started_at,
      finished_at: status.finished_at ?? latest.finished_at, cpu_percent: status.cpu_percent, memory_rss: status.memory_rss,
      message: status.message || status.stage_label || latest.stage_label || [status.state_label, status.last_error].filter(Boolean).join(' · '),
    },
  }
}

export function timestampSeconds(value: number | string | null | undefined) {
  if (!value) return undefined
  const numeric = Number(value)
  if (Number.isFinite(numeric) && numeric > 0) return numeric > 100_000_000_000 ? numeric / 1000 : numeric
  if (typeof value !== 'string') return undefined
  const parsed = Date.parse(value.trim().replace(' ', 'T'))
  return Number.isFinite(parsed) ? parsed / 1000 : undefined
}

export function formatTime(value: Parameters<typeof timestampSeconds>[0]) {
  const seconds = timestampSeconds(value)
  return seconds ? new Date(seconds * 1000).toLocaleString() : '-'
}

export function formatBytes(bytes: number | undefined) {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return '-'
  if (bytes === 0) return '0 B'
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB']
  const index = Math.min(sizes.length - 1, Math.max(0, Math.floor(Math.log(bytes) / Math.log(1024))))
  return `${Number((bytes / 1024 ** index).toFixed(2))} ${sizes[index]}`
}

export function formatDuration(seconds: number | undefined | null) {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return '不限制'
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const remainder = seconds % 60
  return [hours && `${hours}小时`, minutes && `${minutes}分`, remainder && `${remainder}秒`].filter(Boolean).join('') || '0秒'
}

export function parseScheduleText(text: string): Partial<Pick<TaskFields, 'schedule' | 'timeout'>> | null {
  const minute = text.match(/每(\d+)分钟/)
  if (minute) return { schedule: `*/${minute[1]} * * * *` }
  if (text.includes('每小时')) return { schedule: '0 * * * *' }
  const day = text.match(/每天(\d+)点/)
  if (day) return { schedule: `0 ${day[1]} * * *` }
  const timeout = text.match(/超时(\d+)(小时|分钟)/)
  return timeout ? { timeout: Number(timeout[1]) * (timeout[2] === '小时' ? 3600 : 60) } : null
}
