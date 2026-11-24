import type { ZaohuaAlchemyElementLimit, ZaohuaAlchemyMeta, ZaohuaAlchemyRecipe } from '@/api/zaohua'
import { mixWeightedColors, toHex } from '@/features/color-tools/colorMath'
import { formatChineseCompactNumber } from '@/utils/numberFormat'

const CRAFTING_EXP_BY_GRADE_RANK = [4, 8, 16, 50, 100, 200, 600, 1200, 2400, 7200, 14400, 28800]

export const alchemyMatrix = (grades: ZaohuaAlchemyMeta['grades'], recipes: readonly ZaohuaAlchemyRecipe[]) => grades.map(gradeItem => {
  const items = recipes.filter(item => item.output.grade_name === gradeItem.name)
  const countFrequency = new Map<number, number>()
  for (const item of items) {
    const count = Number(item.output.count || 0)
    countFrequency.set(count, (countFrequency.get(count) || 0) + 1)
  }
  const highestFrequency = Math.max(0, ...countFrequency.values())
  const commonCounts = [...countFrequency.entries()]
    .filter(([, frequency]) => frequency === highestFrequency)
    .map(([count]) => count)
    .sort((left, right) => left - right)
  const toleranceValues = [...new Set(items
    .map(item => Number(item.output.drug_max || 0))
    .filter(value => value > 0))]
    .sort((left, right) => left - right)
  return {
    rank: gradeItem.order,
    gradeName: gradeItem.name,
    recipeCount: items.length || gradeItem.count,
    costDays: items[0]?.cost_days || 0,
    craftingExp: CRAFTING_EXP_BY_GRADE_RANK[gradeItem.order - 1] || 0,
    commonCounts,
    toleranceValues,
  }
})

export const formatCraftingTime = (days: number) => {
  const normalizedDays = Math.max(0, Math.trunc(Number(days) || 0))
  if (normalizedDays >= 360 && normalizedDays % 360 === 0) {
    return `${normalizedDays / 360} 年`
  }
  return `${normalizedDays} 天`
}

const ELEMENT_COLORS: Record<string, string> = {
  gold: '#9a6b00',
  water: '#1769aa',
  wood: '#2f7d32',
  fire: '#c43b2f',
  soil: '#8a5a2b',
  earth: '#8a5a2b',
  ice: '#2f8798',
  wind: '#527c72',
  thunder: '#7449a8',
}

export const elementStyle = (element: string) => ({
  '--element-color': ELEMENT_COLORS[element.toLowerCase()] || '#4f5960',
})

export const mixedElementColor = (limits: readonly ZaohuaAlchemyElementLimit[]) => {
  const entries = limits
    .map(item => ({
      color: ELEMENT_COLORS[item.element.toLowerCase()] || '#4f5960',
      weight: Number(item.value) || 0,
    }))
    .filter(item => item.weight > 0)
  const totalWeight = entries.reduce((sum, item) => sum + item.weight, 0)
  const mixed = mixWeightedColors(entries, { fillToWeight: totalWeight })
  return mixed ? toHex(mixed) : '#2f3437'
}

export const formatPrice = (value?: number) => Number.isFinite(value)
  ? formatChineseCompactNumber(value)
  : '—'
