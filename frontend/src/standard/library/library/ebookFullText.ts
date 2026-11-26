export interface EbookSearchArticle {
  anchor: string
  title: string
  segments: string[]
}

export interface EbookSearchHit {
  anchor: string
  title: string
  matchOrdinal: number
  before: string
  match: string
  after: string
}

export const EBOOK_SEARCH_LIMIT = 200

function literalQuery(query: string) {
  return new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'giu')
}

export function ebookTextNodes(root: HTMLElement): Text[] {
  const nodes: Text[] = []
  const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  while (walker.nextNode()) {
    const node = walker.currentNode as Text
    if (node.data.trim()) nodes.push(node)
  }
  return nodes
}

/** Matches are numbered in the same text-node order used by the document renderer. */
export function searchEbook(articles: readonly EbookSearchArticle[], term: string) {
  const results: EbookSearchHit[] = []
  let total = 0
  let chapterCount = 0
  const query = term.trim()
  if (!query) return { results, total, chapterCount }
  const pattern = literalQuery(query)

  for (const article of articles) {
    let matchOrdinal = 0
    for (const segment of article.segments) {
      for (const hit of segment.matchAll(pattern)) {
        const start = hit.index!
        const end = start + hit[0].length
        if (results.length < EBOOK_SEARCH_LIMIT) {
          const contextStart = Math.max(0, start - 32)
          const contextEnd = Math.min(segment.length, end + 48)
          results.push({
            anchor: article.anchor, title: article.title, matchOrdinal,
            before: `${contextStart ? '…' : ''}${segment.slice(contextStart, start)}`.replace(/\s+/g, ' '),
            match: hit[0],
            after: `${segment.slice(end, contextEnd)}${contextEnd < segment.length ? '…' : ''}`.replace(/\s+/g, ' '),
          })
        }
        matchOrdinal++
      }
    }
    total += matchOrdinal
    if (matchOrdinal) chapterCount++
  }
  return { results, total, chapterCount }
}

export function highlightEbookMatches(root: HTMLElement, query: string) {
  if (!query.trim() || typeof NodeFilter === 'undefined') return
  const pattern = literalQuery(query.trim())
  let matchOrdinal = 0
  for (const node of ebookTextNodes(root)) {
    const source = node.data
    const matches = [...source.matchAll(pattern)]
    if (!matches.length) continue
    const fragment = root.ownerDocument.createDocumentFragment()
    let cursor = 0
    for (const hit of matches) {
      const start = hit.index!
      if (start > cursor) fragment.append(source.slice(cursor, start))
      const mark = root.ownerDocument.createElement('mark')
      mark.className = 'book-search-hit'
      mark.dataset.searchOrdinal = String(matchOrdinal++)
      mark.tabIndex = -1
      mark.textContent = hit[0]
      fragment.append(mark)
      cursor = start + hit[0].length
    }
    if (cursor < source.length) fragment.append(source.slice(cursor))
    node.replaceWith(fragment)
  }
}
