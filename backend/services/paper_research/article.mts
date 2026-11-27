import type { JsonBodyProjection } from '../web/forward-python.mts'

export const paperArticlePath = /^\/api\/paper-research\/papers\/[^/]+\/html$/

type DocumentFields = Record<string, unknown> & {
  affiliations?: string[]
  affiliations_original?: string[]
  author_groups?: string[]
}

type ArticleSnapshot = {
  document: DocumentFields
  recovered: { affiliations: string[]; author_groups: string[]; affiliation_notes: unknown[] } | null
  metadata_version: number
  valid_affiliations: string[]
}

function unique(names: string[]) {
  return [...new Set(names.filter(Boolean))]
}

/** Merge extracted author metadata with published article blocks for the reading page. */
export const paperArticleProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.paper-article-snapshot+json',
  nativeHeader: 'X-CodeYun-Paper-Article',
  maxBytes: 8 * 1024 * 1024,
  loopbackOnly: true,
  preserveCacheControl: true,
  transform(body) {
    const { document, recovered, metadata_version, valid_affiliations } = body as ArticleSnapshot
    const original = document.affiliations ?? []
    const allowed = new Set(valid_affiliations)
    if (!recovered) return { ...document, affiliations: original.filter(name => allowed.has(name)) }
    return {
      ...document,
      author_groups: unique([...(document.author_groups ?? []), ...recovered.author_groups]),
      affiliations: unique([...original, ...recovered.affiliations]).filter(name => allowed.has(name)),
      affiliations_original: unique([...(document.affiliations_original ?? original), ...recovered.affiliations]),
      affiliation_notes: recovered.affiliation_notes,
      metadata_parser_version: metadata_version,
    }
  },
}
