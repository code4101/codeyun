import type { DeviceImageRecord } from '@/api/deviceFiles'
import type { CourseMediaItem } from './clipSelection'

export interface CourseToolbarScope {
  selectedEntryId: string
  selectedPath: string
  mediaItems: CourseMediaItem[]
  canBrowse: boolean
  recursiveDisplay: boolean
  mediaScanLimit: number
}

export interface CourseFileBrowser {
  openMediaClip: (id: string, start: number, end: number) => Promise<void>
  openMediaRecordClip: (record: DeviceImageRecord, start: number, end: number) => Promise<void>
  ensureMediaPlayableUrl: (id: string) => Promise<string>
  ensureMediaRecordPlayableUrl: (record: DeviceImageRecord) => Promise<string>
}

export interface CourseToolbarTarget {
  host: HTMLElement
  scope: CourseToolbarScope
}
