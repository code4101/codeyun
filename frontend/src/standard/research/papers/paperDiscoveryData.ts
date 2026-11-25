export const papersPath = '/paper-research/papers'
export const discoveryPath = '/paper-research/discovery'

export type PaperGroup = 'mine' | 'references'

export interface DiscoveryPaper {
  id: string
  title: string
  title_zh: string
  abstract: string
  abstract_zh: string
  topic: string
  collection: string
  collection_name: string
  mine: boolean
  href: string
  cited_by: { id: string; title: string }[]
  meta?: {
    authors?: string[]
    people?: { authors?: Record<string, { zh?: string | null }> }
    published?: string
    venue?: { name: string }
  }
}

export interface PaperDirectory {
  items: DiscoveryPaper[]
  counts?: Record<PaperGroup, number>
}

export function filterPapers(papers: DiscoveryPaper[], group: PaperGroup, collection: string, search: string) {
  const query = search.trim().toLowerCase()
  return papers.filter(paper => {
    if (paper.mine !== (group === 'mine') || (collection && paper.collection !== collection)) return false
    if (!query) return true
    const localNames = Object.values(paper.meta?.people?.authors ?? {}).map(author => author.zh ?? '')
    return [paper.title, paper.title_zh, paper.topic, ...(paper.meta?.authors ?? []), ...localNames]
      .join(' ').toLowerCase().includes(query)
  }).sort((a, b) => (b.meta?.published?.slice(0, 4) ?? '').localeCompare(a.meta?.published?.slice(0, 4) ?? ''))
}
