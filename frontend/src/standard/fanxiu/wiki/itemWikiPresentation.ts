import type { FanxiuItemCard, FanxiuItemIconOption, FanxiuItemSearchItem } from '@/api/fanxiu/items'

type Item = FanxiuItemCard | FanxiuItemSearchItem

export function getItemQualityLabel(item: Item) {
  const rich = String((item as Item & { quality_rich_name?: string }).quality_rich_name || '').trim()
  const name = String(item.quality_name || '').trim()
  const quality = item.quality
  return rich || name || (quality === null || quality === undefined || quality === '' ? '品质未知' : `品质 ${quality}`)
}

export function getItemQualityTitle(item: FanxiuItemCard) {
  const fields = item as FanxiuItemCard & { quality_rank?: string | number; quality_type_name?: string; quality_tab?: string }
  return [
    item.quality ? `品质ID ${item.quality}` : '',
    fields.quality_rank ? `阶级 ${fields.quality_rank}` : '',
    fields.quality_type_name ? `类型 ${fields.quality_type_name}` : '',
    fields.quality_tab ? `品质 ${fields.quality_tab}` : '',
  ].filter(Boolean).join(' / ')
}

export function getItemCategoryLabel(item: FanxiuItemSearchItem | FanxiuItemCard | null | undefined) {
  const typeName = String(item?.type_name || '').trim()
  const subTypeName = String(item?.sub_type_name || '').trim()
  if (typeName && subTypeName && !subTypeName.includes(typeName)) return `${typeName} · ${subTypeName}`
  return subTypeName || typeName
}

export function getItemTypeDisplay(item: FanxiuItemCard | null | undefined) {
  const name = String(item?.type_name || '').trim()
  const raw = String(item?.type ?? '').trim()
  if (name && raw) return `${name} (${raw})`
  return name || raw
}

export function getItemSubTypeDisplay(item: FanxiuItemCard | null | undefined) {
  const name = String(item?.sub_type_name || '').trim()
  const raw = String(item?.sub_type ?? '').trim()
  if (name && raw) return `${name} (${raw})`
  return name || raw
}

export function getItemIconSourceDisplay(item: FanxiuItemCard | null | undefined) {
  const table = String(item?.icon_source_table || '').trim()
  const field = String(item?.icon_source_field || '').trim()
  if (table && field) return `${table}.${field}`
  return table || field
}

export function getItemIconQualityDisplay(item: FanxiuItemCard | null | undefined) {
  const reuseCount = Number(item?.icon_reuse_count || 0)
  if (reuseCount <= 1) return ''
  return String(item?.icon_quality_note || '').trim() || `主图标共用 ${reuseCount} 项`
}

export function getItemSmallIconQualityDisplay(item: FanxiuItemCard | null | undefined) {
  const reuseCount = Number(item?.small_icon_reuse_count || 0)
  if (reuseCount <= 1) return ''
  return String(item?.small_icon_quality_note || '').trim() || `小图标共用 ${reuseCount} 项`
}

export function getItemIconGroupTitle(option: FanxiuItemIconOption) {
  const parts = [String(option.value || '')]
  if (option.count) parts.push(`${option.count} 个道具`)
  if (option.type_summary) parts.push(`类型：${option.type_summary}`)
  if (option.review_hint) parts.push(`判断：${option.review_hint}`)
  const sampleText = (option.samples || [])
    .map(sample => `${sample.id ?? ''}:${sample.name ?? ''}`.replace(/^:/, '').trim())
    .filter(Boolean)
    .join(' | ')
  if (sampleText) parts.push(`样本：${sampleText}`)
  return parts.filter(Boolean).join('\n')
}
