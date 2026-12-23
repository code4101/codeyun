import api from './index'

export interface PbzProcessStatus {
  running: boolean
  pid: number | null
  name: string | null
  exe: string | null
  memory_mb: number | null
}

export interface PbzSnapshot {
  address: string
  level: number
  health: number
  health_base: number
  health_max: number
  health_max_base: number
  health_max_lv1: number
  shield: number
  shield_max: number
  attack: number
  attack_lv1: number
  vtable: string
  class_pointer: string
}

export interface PbzStatus {
  process: PbzProcessStatus
  enabled: boolean
  target: string | null
  target_snapshot: PbzSnapshot | null
  percent: number
  interval_ms: number
  ticks: number
  last_tick_at: number | null
  last_error: string | null
  candidates: PbzSnapshot[]
  last_scan_at: number | null
  checked_at: number
}

export interface PbzLaunchResult {
  launched: boolean
  message: string
  status: PbzStatus
}

export async function fetchPbzStatus(signal?: AbortSignal): Promise<PbzStatus> {
  const response = await api.get('/pbz/status', { signal })
  return response.data
}

export async function launchPbz(signal?: AbortSignal): Promise<PbzLaunchResult> {
  const response = await api.post('/pbz/launch', undefined, { signal })
  return response.data
}

export async function scanPbz(signal?: AbortSignal): Promise<PbzStatus> {
  const response = await api.post('/pbz/scan', undefined, { signal, timeout: 180_000 })
  return response.data
}

export async function selectPbzTarget(address: string, signal?: AbortSignal): Promise<PbzStatus> {
  const response = await api.post('/pbz/target', { address }, { signal })
  return response.data
}

export async function setPbzRegen(enabled: boolean, address?: string, signal?: AbortSignal): Promise<PbzStatus> {
  const response = await api.post('/pbz/regen', { enabled, address }, { signal })
  return response.data
}
