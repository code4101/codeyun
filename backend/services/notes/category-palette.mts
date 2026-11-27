import type { JsonBodyProjection } from '../web/forward-python.mts'

export const noteCategoryPalettePaths = ['/api/notes/category-palette', '/api/notes/type-palette'] as const

interface Candidate {
  key: string
  label: string
  color: string | null
  description?: string | null
  order: number
  builtin: boolean
  source: 'builtin' | 'custom' | 'legacy' | 'import'
  generated_from_color?: string | null
  anchor_start_at?: number | null
  sort_label: string
}

function paletteCandidates(value: unknown): Candidate[] {
  if (!Array.isArray(value) || !value.every(item => typeof item?.key === 'string'
    && typeof item.label === 'string' && typeof item.sort_label === 'string'
    && Number.isSafeInteger(item.order))) throw new Error('Invalid note category candidates')
  return value
}

/** Merge saved and discovered categories from one authenticated account. */
export const noteCategoryPaletteProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.note-category-palette-snapshot+json',
  nativeHeader: 'X-CodeYun-Note-Category-Palette',
  maxBytes: 512 * 1024,
  loopbackOnly: true,
  transform(body) {
    const { preferred_items, discovered_items, usage_counts } = body as Record<string, unknown>
    const items = new Map(paletteCandidates(preferred_items).map(item => [item.key, item]))
    for (const item of paletteCandidates(discovered_items)) {
      if (!items.has(item.key)) items.set(item.key, item)
    }
    const usage = new Map(Object.entries(usage_counts as Record<string, number>))
    const ordered = [...items.values()].map(item => ({
      item,
      // UTF-8 comparison gives Python's code-point order for the lowercase label,
      // including characters outside the BMP where UTF-16 sort differs.
      label: Buffer.from(item.sort_label),
    }))
    ordered.sort((left, right) => left.item.order - right.item.order || Buffer.compare(left.label, right.label))
    return {
      items: ordered.map(({ item }) => ({
        key: item.key,
        label: item.label,
        color: item.color,
        description: item.description ?? null,
        order: item.order,
        builtin: item.builtin,
        source: item.source,
        generated_from_color: item.generated_from_color ?? null,
        usage_count: usage.get(item.key) ?? 0,
        anchor_start_at: item.anchor_start_at ?? null,
      })),
    }
  },
}
