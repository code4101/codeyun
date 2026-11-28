import type { JsonBodyProjection } from '../web/forward-python.mts'

export const freebillRecordsPath = '/api/freebill/records'
export const freebillBranchRecordsPath = '/api/freebill/category-branch-records'
export const freebillFiltersPath = '/api/freebill/filter-options'

type RecordPage = {
  total: number
  override_fields: string[]
  items: Array<Record<string, unknown> & {
    effective_standard_nature: string | null
    effective_standard_direction: string | null
    manual_overrides: Record<string, unknown>
  }>
}

/** The provider chooses rows and validates edits. This view preserves the original values for editing. */
export const freebillRecordsProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.freebill-records-snapshot+json',
  nativeHeader: 'X-CodeYun-Freebill-Records',
  maxBytes: 8 * 1024 * 1024,
  loopbackOnly: true,
  transform(body) {
    const { total, items, override_fields } = body as RecordPage
    return { total, items: items.map(item => {
      const { effective_standard_nature, effective_standard_direction, manual_overrides, ...stored } = item
      const rawValues = Object.fromEntries(override_fields.map(field => [
        field, Object.hasOwn(stored, field) ? stored[field] : null,
      ]))
      const view = {
        ...stored,
        standard_nature: effective_standard_nature,
        standard_direction: effective_standard_direction,
        ...manual_overrides,
        raw_direction: stored.direction,
        raw_type: stored.type,
        raw_values: rawValues,
        manual_overrides,
      }
      return view.standard_direction ? { ...view, direction: view.standard_direction } : view
    }) }
  },
}

type FilterSnapshot = {
  sources: string[]
  directions: string[]
  types: string[]
  categories: string[]
  direction_priority: string[]
  type_priority: string[]
}

function sortPreferred(values: string[], preferred: string[]): string[] {
  const priority = new Map(preferred.map((value, index) => [value, index]))
  return values.map(value => ({ value, rank: priority.get(value) ?? priority.size, key: Buffer.from(value) }))
    .sort((a, b) => a.rank - b.rank || Buffer.compare(a.key, b.key)).map(({ value }) => value)
}

export const freebillFiltersProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.freebill-filters-snapshot+json',
  nativeHeader: 'X-CodeYun-Freebill-Filters',
  maxBytes: 8 * 1024 * 1024,
  loopbackOnly: true,
  transform(body) {
    const { sources, directions, types, categories, direction_priority, type_priority } = body as FilterSnapshot
    return { sources, directions: sortPreferred(directions, direction_priority),
      types: sortPreferred(types, type_priority), categories }
  },
}
