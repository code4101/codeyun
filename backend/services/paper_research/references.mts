import type { JsonBodyProjection } from '../web/forward-python.mts'

export const paperReferencesPath = /^\/api\/paper-research\/papers\/[^/]+\/refs$/

type JsonObject = Record<string, unknown>

function object(value: unknown): JsonObject {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error('Invalid paper reference snapshot')
  }
  return value as JsonObject
}

/** Join citation metadata with metrics, current PDF availability and site links. */
export const paperReferencesProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.paper-references-snapshot+json',
  nativeHeader: 'X-CodeYun-Paper-References',
  maxBytes: 2 * 1024 * 1024,
  loopbackOnly: true,
  preserveCacheControl: true,
  transform(body) {
    const { key, refs, metrics, site, cached_pdfs } = object(body)
    const citations = object(refs)
    const stats = object(metrics)
    const papers = object(site)
    const pdfs = object(cached_pdfs)
    if (typeof key !== 'string') throw new Error('Invalid paper key in reference snapshot')
    return Object.fromEntries(Object.entries(citations).map(([citation, value]) => {
      const reference: JsonObject = { ...object(value), metrics: Object.hasOwn(stats, citation) ? stats[citation] : null }
      if (Object.hasOwn(pdfs, citation)) reference.pdf = pdfs[citation]
      const arxiv = reference.arxiv
      const paper = typeof arxiv === 'string' && Object.hasOwn(papers, arxiv) ? papers[arxiv] : null
      if (typeof paper === 'string' && paper !== key) reference.paper = paper
      return [citation, reference]
    }))
  },
}
