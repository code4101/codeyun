import type { JsonBodyProjection } from '../web/forward-python.mts'

export const paperAuthorSearchPath = '/api/paper-research/authors'

type Author = Record<string, unknown> & {
  zh_name_status: string
  canonical_name_zh: string | null
}

type AuthorSearchRecord = {
  author: Author
  names: string[]
  searchable: string
  affiliations: string[]
  matches_paper: boolean
  sort_name: string
}

type AuthorSearchSnapshot = {
  records: AuthorSearchRecord[]
  query: string
  normalized_query: string
  affiliation: string | null
  has_paper_filter: boolean
  limit: number
  offset: number
}

function nameScore(record: AuthorSearchRecord, query: string): number | null {
  if (!query) return 0
  if (record.names.includes(query)) return 120
  if (record.names.some(name => name.startsWith(query))) return 95
  if (record.names.some(name => name.includes(query))) return 80
  return record.searchable.includes(query) ? 55 : null
}

/** Rank the authorized author directory while leaving identity resolution with the store. */
export const paperAuthorSearchProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.paper-author-search-snapshot+json',
  nativeHeader: 'X-CodeYun-Paper-Author-Search',
  maxBytes: 4 * 1024 * 1024,
  loopbackOnly: true,
  transform(body) {
    const { records, query, normalized_query, affiliation, has_paper_filter, limit, offset } = body as AuthorSearchSnapshot
    const ranked = []
    for (const record of records) {
      if (!record.matches_paper
        || (affiliation !== null && !record.affiliations.some(value => value.includes(affiliation)))) continue
      const score = nameScore(record, normalized_query)
      if (score === null) continue
      ranked.push({
        author: record.author,
        score: score + (affiliation === null ? 0 : 20) + (has_paper_filter ? 20 : 0),
        unverified: Number(record.author.zh_name_status !== 'verified'),
        missingChineseName: Number(record.author.canonical_name_zh === null),
        // UTF-8 byte order matches Python's Unicode code-point order, including supplementary characters.
        nameKey: Buffer.from(record.sort_name),
      })
    }
    ranked.sort((a, b) => b.score - a.score || a.unverified - b.unverified
      || a.missingChineseName - b.missingChineseName || Buffer.compare(a.nameKey, b.nameKey))
    const items = ranked.slice(offset, offset + limit).map(({ author }) => author)
    return { items, count: items.length, total: ranked.length, offset, limit, query }
  },
}
