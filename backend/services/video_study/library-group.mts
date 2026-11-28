import type { JsonBodyProjection } from '../web/forward-python.mts'

export const videoGroupPath = /^\/api\/video-study\/groups\/[^/]+$/

type Placement = Record<string, unknown> & { parent?: string | null }
type Video = Placement & { id: string }
type Folder = Placement & { id: string }
type Series = { id: string; name: string }
type GroupSnapshot = {
  group: string
  title: string
  source: Record<string, unknown> & { folders: Folder[] }
  videos: Video[]
  folders: [id: string, override: Placement | null][]
  parents: [id: string, parent: string | null][]
  collections: [id: string, collection: { name: string; members: string[] }][]
  manual_series: [id: string, name: string][]
}

export const videoGroupProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.video-group-snapshot+json',
  nativeHeader: 'X-CodeYun-Video-Group',
  loopbackOnly: true,
  preserveCacheControl: true,
  maxBytes: 4 * 1024 * 1024,
  transform(input) {
    const snapshot = input as GroupSnapshot
    const source = new Map(snapshot.source.folders.map(({ id, ...folder }) => [id, folder]))
    const folders = new Map(source)
    for (const [id, override] of snapshot.folders) {
      if (override === null) folders.delete(id)
      else if (source.has(id) || id.startsWith('folder-')) folders.set(id, { ...source.get(id), ...override })
    }
    const resolveParent = (parent: Placement['parent']) => parent != null && folders.has(parent) ? parent : null
    const parentOverrides = new Map(snapshot.parents)
    const manualSeries = new Map(snapshot.manual_series)
    const includedVideos = new Set(snapshot.videos.map(video => video.id))
    const seriesByVideo = new Map<string, Series[]>()
    for (const [id, collection] of snapshot.collections) {
      const series = { id: `bilibili:${id}`, name: collection.name }
      for (const videoId of collection.members) {
        if (!includedVideos.has(videoId)) continue
        const seriesList = seriesByVideo.get(videoId) ?? []
        seriesList.push(series)
        seriesByVideo.set(videoId, seriesList)
      }
    }
    return {
      ...snapshot.source,
      group: snapshot.group,
      title: snapshot.title,
      folders: Array.from(folders, ([id, folder]) => ({ id, ...folder, parent: resolveParent(folder.parent) })),
      items: snapshot.videos.map(video => {
        const series = seriesByVideo.get(video.id) ?? []
        const manual = manualSeries.get(video.id)
        if (manual !== undefined) series.push({ id: `manual:${manual}`, name: manual })
        const parent = parentOverrides.has(video.id) ? parentOverrides.get(video.id) : video.parent
        return { ...video, parent: resolveParent(parent), series, manual_series: manual ?? '' }
      }),
    }
  },
}
