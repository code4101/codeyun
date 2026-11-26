import type { DeviceDirectoryListing } from '@/api/deviceFiles'
import type { RouteNavigation } from '@/router/reactRoute'

export interface FileMediaState {
  entryId: string
  path: string
  recursive: boolean
  scanLimit: number
  listing: DeviceDirectoryListing | null
  loading: boolean
  showSidebar: boolean
}

export interface FileMediaBinding {
  state: FileMediaState
  navigation: RouteNavigation
  setSidebar: (visible: boolean) => void
  reloadDirectory: () => void
  signal?: AbortSignal
}

export interface MountedFileMedia {
  update: (state: FileMediaState) => void
  unmount: () => void
}
