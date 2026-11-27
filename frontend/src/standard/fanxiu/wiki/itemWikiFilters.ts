import { wikiQueryValue } from './NativeCatalogSearch'

export const itemPreferenceKeys = {
  quality_name: 'itemQualityFilter', type_key: 'itemTypeFilter', sub_type_key: 'itemSubTypeFilter',
  icon_quality: 'itemIconQualityFilter', icon_name: 'itemIconNameFilter',
  small_icon_quality: 'itemSmallIconQualityFilter', small_icon_name: 'itemSmallIconNameFilter',
} as const
export type ItemFacetKey = keyof typeof itemPreferenceKeys
export const itemFilterKeys = Object.keys(itemPreferenceKeys) as ItemFacetKey[]
export type ItemFilters = Record<ItemFacetKey, string>

export function readItemFilters(values: Record<string, unknown>, saved = false) {
  return Object.fromEntries(itemFilterKeys.map(key => [key, wikiQueryValue(values[saved ? itemPreferenceKeys[key] : key])])) as ItemFilters
}

export function updateItemFilter(filters: ItemFilters, key: ItemFacetKey, value: string): ItemFilters {
  const next = { ...filters, [key]: value }
  if (key === 'type_key') next.sub_type_key = ''
  if (key === 'icon_quality' && value !== 'high_reuse') next.icon_name = ''
  if (key === 'small_icon_quality' && value !== 'high_reuse') next.small_icon_name = ''
  if (key === 'icon_name' && value) next.icon_quality = 'high_reuse'
  if (key === 'small_icon_name' && value) next.small_icon_quality = 'high_reuse'
  return next
}
