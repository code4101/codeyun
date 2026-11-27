import type { JsonBodyProjection } from '../web/forward-python.mts'
import { stripPythonWhitespace } from '../web/python-text.mts'

export const paperCatalogPath = /^\/api\/paper-research\/papers(?:\/[^/]+)?$/

type PaperEntry = Record<string, unknown> & { id: string }
type CollectionEntry = Record<string, unknown> & { papers: PaperEntry[] }
type SummaryInputs = { has_pdf: boolean; has_html: boolean; meta: unknown; title_markup: string }
type CatalogSnapshot = {
  collections: CollectionEntry[]
  summaries: Record<string, SummaryInputs>
} | {
  paper: PaperEntry
  collection: { id: string; name: string }
  summary: SummaryInputs
}

function renderSummary({ title_markup, ...summary }: SummaryInputs) {
  return { ...summary, title_zh: stripPythonWhitespace(title_markup.replace(/<[^>]+>/g, '')) }
}

/** Render the paper catalog or a single entry from authorized metadata and source availability. */
export const paperCatalogProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.paper-catalog-snapshot+json',
  nativeHeader: 'X-CodeYun-Paper-Catalog',
  maxBytes: 8 * 1024 * 1024,
  loopbackOnly: true,
  preserveCacheControl: true,
  transform(body) {
    const snapshot = body as CatalogSnapshot
    if ('paper' in snapshot) {
      return { ...snapshot.paper, collection: snapshot.collection, ...renderSummary(snapshot.summary) }
    }
    return {
      collections: snapshot.collections.map(collection => ({
        ...collection,
        papers: collection.papers.map(paper => ({ ...paper, ...renderSummary(snapshot.summaries[paper.id]!) })),
      })),
    }
  },
}
