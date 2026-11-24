import type { ZaohuaHerb, ZaohuaHerbCraftingAttribute } from '@/api/zaohua'
import { mixWeightedColors, toHex } from '@/features/color-tools/colorMath'
import { formatChineseCompactNumber } from '@/utils/numberFormat'
import { plantingDaysByRank } from './herbMatrixModel'

export const elementLabel = (key: string, name: string) => key === 'none' ? '无属性' : `${name}系`

export const formatNumber = (value?: number) => Number.isFinite(value)
  ? new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(Number(value))
  : '—'
export const formatPrice = (value?: number) => Number.isFinite(value)
  ? formatChineseCompactNumber(value)
  : '—'

export const plantingTimeLabel = (rank: number) => {
  const days = plantingDaysByRank[rank - 1]
  if (!days) return '未配置'
  return days >= 360 ? `${formatNumber(days / 360)}年` : `${formatNumber(days)}日`
}

const ELEMENT_COLORS: Record<string, string> = {
  gold: '#9a6b00',
  water: '#1769aa',
  wood: '#2f7d32',
  fire: '#c43b2f',
  soil: '#8a5a2b',
  ice: '#2f8798',
  wind: '#527c72',
  thunder: '#7449a8',
  none: '#697176',
}
export const elementColor = (key: string) => ELEMENT_COLORS[key.toLowerCase()] || '#697176'
export const elementStyle = (key: string) => ({
  '--element-color': elementColor(key),
})
export const craftingAttributeColor = (attributes: ZaohuaHerbCraftingAttribute[], fallbackKey = 'none') => {
  const entries = (attributes || [])
    .filter(item => Number.isFinite(item.value) && item.value !== 0)
    .map(item => ({
      color: elementColor(item.element),
      weight: Math.abs(item.value),
    }))
  const totalWeight = entries.reduce((sum, item) => sum + item.weight, 0)
  const mixed = totalWeight > 0 ? mixWeightedColors(entries, { fillToWeight: totalWeight }) : null
  return mixed ? toHex(mixed) : elementColor(fallbackKey)
}
export const herbGridEfficiency = (herb: ZaohuaHerb) => {
  const cellCount = herb.shape?.cells.length || 0
  if (!cellCount) return null
  const attributeTotal = herb.crafting_attributes.reduce((total, attribute) => total + Math.abs(attribute.value), 0)
  if (!attributeTotal) return null
  return { value: attributeTotal / cellCount, attributeTotal, cellCount }
}
export const formatGridEfficiency = (herb: ZaohuaHerb) => {
  const efficiency = herbGridEfficiency(herb)
  if (!efficiency) return '—'
  return Math.trunc(efficiency.value).toString()
}
export const gridEfficiencyTitle = (herb: ZaohuaHerb) => {
  const efficiency = herbGridEfficiency(herb)
  if (!efficiency) return '格效：缺少炼丹属性或占格数据'
  return `格效 ${formatGridEfficiency(herb)} = 属性绝对值 ${efficiency.attributeTotal} ÷ ${efficiency.cellCount} 格；越高表示单位丹炉空间提供的属性越多`
}
export const herbCultivationEfficiency = (herb: ZaohuaHerb) => {
  const plantingDays = plantingDaysByRank[herb.grade_rank - 1]
  if (!plantingDays) return null
  const attributeTotal = herb.crafting_attributes.reduce((total, attribute) => total + Math.abs(attribute.value), 0)
  if (!attributeTotal) return null
  return { value: attributeTotal / plantingDays * 30, attributeTotal, plantingDays }
}
export const formatCultivationEfficiency = (herb: ZaohuaHerb) => {
  const efficiency = herbCultivationEfficiency(herb)
  if (!efficiency) return '—'
  return Number(efficiency.value.toFixed(2)).toString()
}
export const cultivationEfficiencyTitle = (herb: ZaohuaHerb) => {
  const efficiency = herbCultivationEfficiency(herb)
  if (!efficiency) return '种效：缺少炼丹属性或种植时间'
  return `种效 ${formatCultivationEfficiency(herb)} = 属性绝对值 ${efficiency.attributeTotal} ÷ ${efficiency.plantingDays} 日 × 30；表示每30日可产出的炼丹属性值`
}
export const matrixAttributes = (herb: ZaohuaHerb, columnKey: string) => {
  if (!columnKey.startsWith('yin_')) return herb.crafting_attributes
  const variantElements = new Set(['ice', 'wind', 'thunder'])
  return [...herb.crafting_attributes].sort((left, right) => (
    Number(variantElements.has(right.element)) - Number(variantElements.has(left.element))
  ))
}
