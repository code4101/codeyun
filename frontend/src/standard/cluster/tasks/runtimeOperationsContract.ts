import type { Device } from '@/api/deviceEntries'
import type { RuntimeStatusResponse } from '@/api/runtime'

export interface RuntimeOperationsState {
  devices: Device[]
  device?: Device
  runtime?: RuntimeStatusResponse
  loading: boolean
  connectionError: boolean
}

export interface RuntimeOperationsBinding {
  state: RuntimeOperationsState
  signal: AbortSignal
  refreshStatus: () => Promise<void>
  refreshDevices: (selectEntry?: string) => Promise<void>
  selectDevice: (entryId: string) => void
  navigate: (target: string) => void
}

export interface MountedRuntimeOperations {
  update: (state: RuntimeOperationsState) => void
  unmount: () => void
  openDeviceDialog: () => void
}
