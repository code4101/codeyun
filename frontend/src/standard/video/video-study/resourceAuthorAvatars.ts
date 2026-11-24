import type { ResourceNode } from '@/components/resource-explorer/resourceTree'

export type ResourceAuthor = { mid: number; name: string; face: string }
type Video = { id: string; parent: string | null; owner?: ResourceAuthor }
type Folder = { id: string; parent: string | null; name: string }

export function resourceAuthorAvatars(
  nodes: readonly ResourceNode[], videos: readonly Video[], folders: readonly Folder[], authorGroups: ReadonlyMap<string, number>,
) {
  const foldersById = new Map(folders.map(folder => [folder.id, folder]))
  const authorByVideo = new Map<string, ResourceAuthor>()
  const authorByMid = new Map<number, ResourceAuthor>()
  const folderAuthors = new Map<string, number | null>()
  for (const video of videos) {
    const author = video.owner
    const mid = author?.mid || null
    if (author && mid !== null) {
      authorByVideo.set(video.id, author)
      if (author.face || !authorByMid.has(mid)) authorByMid.set(mid, author)
    }
    let folder = video.parent ? foldersById.get(video.parent) : undefined
    while (folder) {
      const known = folderAuthors.get(folder.id)
      if (known === null) break
      const match = known === undefined || known === mid ? mid : null
      folderAuthors.set(folder.id, match)
      folder = folder.parent ? foldersById.get(folder.parent) : undefined
    }
  }
  const avatars = new Map<string, ResourceAuthor>()
  function visit(branch: readonly ResourceNode[], inherited?: number) {
    for (const node of branch) {
      if (node.kind === 'file') {
        const owner = authorByVideo.get(node.resourceId ?? node.id)
        if (owner && owner.mid !== inherited && owner.face) avatars.set(node.id, owner)
        continue
      }
      const groupMid = authorGroups.get(node.id)
      const folderMid = folderAuthors.get(node.id)
      const owner = authorByMid.get(groupMid ?? folderMid ?? 0)
      const representsAuthor = owner && (groupMid !== undefined || node.name.trim() === owner.name.trim())
      if (representsAuthor && owner.mid !== inherited && owner.face) avatars.set(node.id, owner)
      if (node.children) visit(node.children, representsAuthor ? owner.mid : inherited)
    }
  }
  visit(nodes)
  return avatars
}
