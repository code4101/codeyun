import type { ResourceGroupPath } from '@/components/resource-explorer/resourceGrouping'

type Scope = { parent: string | null; path: ResourceGroupPath }
type Folder = { id: string; name: string; parent: string | null }
type Video = {
  id: string
  parent: string | null
  owner?: { mid: number; name: string }
  series?: { id: string }[]
}

type BatchScope = {
  parent: string | null
  mid?: number
  year?: number
  month?: number
  collection_id?: string
  collection_seed?: string
}

/** Infer a source only when the selected view identifies its remote membership. */
export function bilibiliImportScope({ parent, path }: Scope, folders: readonly Folder[], videos: readonly Video[]): BatchScope | undefined {
  if (path.some(([, key]) => key === null)) return
  const dimensions = new Map(path)
  const scope: BatchScope = { parent }
  const author = dimensions.get('author')
  const series = dimensions.get('series')
  const year = dimensions.get('year')
  const month = dimensions.get('month')
  if (author) scope.mid = Number(author)
  if (year) scope.year = Number(year)
  if (month) scope.month = Number(month)

  if (series) {
    const collectionId = /^bilibili:([1-9]\d*)$/.exec(series)?.[1]
    if (!collectionId) return
    const seed = videos.find(video => (!scope.mid || video.owner?.mid === scope.mid) && video.series?.some(item => item.id === series))
    if (!seed) return
    return { ...scope, collection_id: collectionId, collection_seed: seed.id }
  }
  if (scope.mid) return scope

  const folder = folders.find(folder => folder.id === parent)
  if (!folder) return
  const descendants = new Set([folder.id])
  for (const id of descendants) {
    for (const child of folders) if (child.parent === id) descendants.add(child.id)
  }
  const owners = new Map(videos.filter(video => video.parent && descendants.has(video.parent))
    .map(video => [video.owner?.mid, video.owner]))
  const [owner] = owners.values()
  if (owners.size === 1 && owner?.mid && owner.name.trim() === folder.name.trim()) {
    return { ...scope, mid: owner.mid }
  }
}
