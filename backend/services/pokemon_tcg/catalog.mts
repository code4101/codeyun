import type { JsonBodyProjection } from '../web/forward-python.mts'

export const tcgMetaPath = '/api/pokemon-tcg/meta'
export const tcgCardsPath = '/api/pokemon-tcg/cards'
const snapshotLimit = 4 * 1024 * 1024

type MetaSnapshot = {
  metadata: Record<string, unknown>
  labels: Record<string, string>
  rows: [set: string, type: string][]
}

type CardRow = {
  card: Record<string, unknown>
  type_key: string
  search_text: string
  sort_key: [set: string, number: number, slug: string]
}

type CardsSnapshot = {
  rows: CardRow[]
  query: string
  set_slug: string
  type_key: string
  page: number
  page_size: number
}

export const tcgMetaProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.tcg-meta-snapshot+json',
  nativeHeader: 'X-CodeYun-Tcg-Catalog',
  maxBytes: snapshotLimit,
  loopbackOnly: true,
  preserveCacheControl: true,
  transform(body) {
    const { metadata, labels, rows } = body as MetaSnapshot
    const sets = new Map<string, number>()
    const types = new Map<string, { key: string; label: string; count: number }>()
    for (const [set, type] of rows) {
      sets.set(set, (sets.get(set) ?? 0) + 1)
      const count = types.get(type)
      if (count) count.count++
      else types.set(type, { key: type, label: Object.hasOwn(labels, type) ? labels[type]! : '无属性', count: 1 })
    }
    return { ...metadata, card_count: rows.length, set_counts: Object.fromEntries(sets), type_counts: Object.fromEntries(types) }
  },
}

/** Search the current provider generation; sort text by Python's Unicode code-point order. */
export const tcgCardsProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.tcg-cards-snapshot+json',
  nativeHeader: 'X-CodeYun-Tcg-Catalog',
  maxBytes: snapshotLimit,
  loopbackOnly: true,
  preserveCacheControl: true,
  transform(body) {
    const { rows, query, set_slug, type_key, page, page_size } = body as CardsSnapshot
    const matched = rows.filter(row => (!set_slug || row.card.set_slug === set_slug)
      && (!type_key || row.type_key === type_key || (type_key === 'none' && !row.type_key))
      && (!query || row.search_text.includes(query)))
    const ordered = matched.map(({ card, sort_key: [set, number, slug] }) => ({
      card, set: Buffer.from(set), number, slug: Buffer.from(slug),
    }))
    ordered.sort((a, b) => Buffer.compare(a.set, b.set) || a.number - b.number || Buffer.compare(a.slug, b.slug))
    const start = (page - 1) * page_size
    return { items: ordered.slice(start, start + page_size).map(({ card }) => card),
      page, page_size, total: ordered.length }
  },
}
