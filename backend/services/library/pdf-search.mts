import type { JsonBodyProjection } from '../web/forward-python.mts'

export const pdfSearchPath = /^\/api\/pdf-documents\/[^/]+\/search$/

type SearchInputs = {
  term: string
  offset: number
  cached_pages: number
  scope_pages: number
  pages: [page: number, blocks: string[]][]
}
type SearchHit = { page: number; occurrence: number; block: number; start: number; end: number; snippet: string }
type PageMatch = { page: number; count: number; snippet: string }

export const pdfSearchProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.pdf-search-snapshot+json',
  nativeHeader: 'X-CodeYun-PDF-Search',
  loopbackOnly: true,
  preserveCacheControl: true,
  maxBytes: 8 * 1024 * 1024,
  transform(input) {
    const { term, offset, pages, cached_pages, scope_pages } = input as SearchInputs
    const hits: SearchHit[] = []
    const pageMatches: PageMatch[] = []
    let total = 0
    if (term) {
      const termCharacters = Array.from(term).length
      for (const [page, blocks] of pages) {
        let occurrence = 0
        let firstSnippet = ''
        for (const [block, text] of blocks.entries()) {
          let position = text.indexOf(term)
          if (position < 0) continue
          const characters = Array.from(text)
          let characterPosition = 0
          let codeUnitPosition = 0
          while (position >= 0) {
            const selected = offset <= total && total < offset + 50
            if (occurrence === 0 || selected) {
              // Matching uses UTF-16 indices. The public offsets are Python Unicode character indices.
              while (codeUnitPosition < position) codeUnitPosition += characters[characterPosition++].length
              const start = Math.max(0, characterPosition - 24)
              const end = Math.min(characters.length, characterPosition + termCharacters + 40)
              const snippet = characters.slice(start, end).join('')
              if (occurrence === 0) firstSnippet = snippet
              if (selected) hits.push({ page, occurrence, block, start, end, snippet })
            }
            occurrence++
            total++
            position = text.indexOf(term, position + term.length)
          }
        }
        if (occurrence) pageMatches.push({ page, count: occurrence, snippet: firstSnippet })
      }
    }
    return { hits, pages: pageMatches, total, indexed_pages: term ? pages.length : cached_pages, scope_pages }
  },
}
