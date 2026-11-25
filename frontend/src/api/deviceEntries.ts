import api from '@/api'

export interface Device {
  id: string // Entry in the current account.
  device_id: string // Identity of the underlying device.
  name: string
  server_url?: string
  mode: 'local' | 'remote'
  type: string
  token?: string
  owner_id?: number
}

interface DeviceEntryResponse {
  id: string
  device_id: string
  name?: string
  alias?: string
  server_url?: string
  mode?: Device['mode']
  user_id?: number
  device?: { name?: string; server_url?: string; type?: string }
}

export function mapUserDeviceEntry(item: DeviceEntryResponse): Device {
  const device = item.device
  return {
    id: item.id,
    device_id: item.device_id,
    name: item.name || item.alias || device?.name || 'Unknown',
    server_url: item.server_url ?? device?.server_url,
    mode: item.mode || (device?.type === 'LocalDevice' ? 'local' : 'remote'),
    type: device?.type || 'RemoteDevice',
    owner_id: item.user_id,
  }
}

export async function fetchDevices(signal?: AbortSignal): Promise<Device[]> {
  const response = await api.get<DeviceEntryResponse[]>('/devices/', { signal })
  return response.data.map(mapUserDeviceEntry)
}
