import { getFolderPath, type GalleryImage } from '@/features/media/imageGalleryModel'

type PermissionState = 'granted' | 'denied' | 'prompt'
type PermissionOptions = { mode: 'readwrite' }

interface LocalFileHandle {
  kind: 'file'
  name: string
  getFile: () => Promise<File>
}

interface LocalDirectoryHandle {
  kind: 'directory'
  name: string
  entries: () => AsyncIterableIterator<[string, LocalFileHandle | LocalDirectoryHandle]>
  removeEntry: (name: string) => Promise<void>
  queryPermission?: (options: PermissionOptions) => Promise<PermissionState>
  requestPermission?: (options: PermissionOptions) => Promise<PermissionState>
}

type DirectoryPicker = (options: PermissionOptions & { id: string; startIn: string }) => Promise<LocalDirectoryHandle>

export interface LocalMedia extends GalleryImage {
  url: string
  kind: 'image' | 'video'
  fileHandle: LocalFileHandle
  parentHandle: LocalDirectoryHandle
}

const imageExtensions = new Set(['avif', 'bmp', 'gif', 'heic', 'jpeg', 'jpg', 'png', 'svg', 'tif', 'tiff', 'webp'])
const videoExtensions = new Set(['avi', 'm4v', 'mkv', 'mov', 'mp4', 'mpeg', 'mpg', 'ogv', 'webm'])

export function getDirectoryPicker(): DirectoryPicker | null {
  if (typeof window === 'undefined' || !window.isSecureContext) return null
  const host = window as Window & { showDirectoryPicker?: DirectoryPicker }
  return typeof host.showDirectoryPicker === 'function' ? host.showDirectoryPicker.bind(host) : null
}

export async function ensureWritePermission(handle: LocalDirectoryHandle) {
  const options = { mode: 'readwrite' } as const
  const current = await handle.queryPermission?.(options)
  if (current === 'granted') return true
  const requested = await handle.requestPermission?.(options)
  return requested === 'granted' || (requested === undefined && current === undefined)
}

function extension(name: string) {
  const dot = name.lastIndexOf('.')
  return dot < 0 ? '' : name.slice(dot + 1).toLowerCase()
}

function mediaKind(file: File): LocalMedia['kind'] | null {
  if (file.type.startsWith('image/')) return 'image'
  if (file.type.startsWith('video/')) return 'video'
  const suffix = extension(file.name)
  if (imageExtensions.has(suffix)) return 'image'
  return videoExtensions.has(suffix) ? 'video' : null
}

export function mediaFormat(media: LocalMedia) {
  return extension(media.name) || media.mimeType?.split('/')[1]?.toLowerCase() || media.kind
}

export function revokeLocalMedia(items: LocalMedia[]) {
  for (const media of items) URL.revokeObjectURL(media.url)
}

export async function collectLocalMedia(root: LocalDirectoryHandle, signal: AbortSignal) {
  const items: LocalMedia[] = []
  const rootName = root.name.trim()

  async function visit(directory: LocalDirectoryHandle, folder: string) {
    signal.throwIfAborted()
    for await (const [, handle] of directory.entries()) {
      signal.throwIfAborted()
      const path = folder ? `${folder}/${handle.name}` : handle.name
      if (handle.kind === 'directory') {
        await visit(handle, path)
        continue
      }
      const file = await handle.getFile()
      signal.throwIfAborted()
      const kind = mediaKind(file)
      if (!kind) continue
      const relativePath = folder ? `${folder}/${file.name}` : file.name
      const folderPath = getFolderPath(relativePath)
      items.push({
        id: `${relativePath}:${file.size}:${file.lastModified}`,
        name: file.name,
        relativePath,
        folderPath,
        folderDisplayPath: folderPath ? `${rootName}/${folderPath}` : rootName,
        size: file.size,
        modifiedAt: file.lastModified,
        url: URL.createObjectURL(file),
        width: null,
        height: null,
        kind,
        mimeType: file.type || null,
        duration: null,
        fileHandle: handle,
        parentHandle: directory,
      })
    }
  }

  try {
    await visit(root, '')
    return items
  } catch (error) {
    revokeLocalMedia(items)
    throw error
  }
}
