import { http } from './httpErrors'

interface AuthorPaper {
  paper_id: string
  title: string
  role_label: string
  author_order?: number | null
  name_as_published: string
  affiliation_as_published?: string | null
}

interface AuthorEvidence {
  source_type: string
  title: string
  url: string
  quote: string
  checked_at: string
}

export interface PaperAuthor {
  id: string
  canonical_name_en: string
  canonical_name_zh?: string | null
  aliases: string[]
  pinyin_variants: string[]
  homepage?: string | null
  affiliations: string[]
  identity_confidence: string
  zh_name_status: string
  notes: string
  verified_at: string
  papers?: AuthorPaper[]
  evidence?: AuthorEvidence[]
}

export async function searchAuthors(q: string, signal: AbortSignal) {
  const authors: PaperAuthor[] = []
  let total: number
  do {
    signal.throwIfAborted()
    const { data } = await http.get<{ items: PaperAuthor[]; total?: number }>('/paper-research/authors', {
      params: { q, limit: 200, offset: authors.length }, signal, timeout: 20_000,
    })
    if (!data.items.length) break
    authors.push(...data.items)
    total = data.total ?? authors.length
  } while (authors.length < total)
  return authors
}

export async function fetchAuthor(id: string, signal: AbortSignal) {
  const { data } = await http.get<PaperAuthor>(`/paper-research/authors/${encodeURIComponent(id)}`, { signal, timeout: 20_000 })
  return data
}
