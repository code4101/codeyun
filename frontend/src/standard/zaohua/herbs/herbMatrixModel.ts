import type { ZaohuaHerb } from '@/api/zaohua'

/** Group production herbs by rank and crafting attribute pattern. */

export type MatrixGroup = 'cycle' | 'polarity' | 'variant' | 'shop'
export type MatrixColumn = { key: string; label: string }
export type MatrixPriceColumn = MatrixColumn & { slotKeys: string[] }
export const plantingDaysByRank = [10, 20, 30, 360, 720, 1080, 3600, 7200, 10800, 36000, 72000, 108000]

export const MATRIX_GROUPS: Array<{ value: MatrixGroup; code: string; label: string }> = [
  { value: 'cycle', code: 'A', label: '五行互生' },
  { value: 'polarity', code: 'B', label: '五行阴阳' },
  { value: 'variant', code: 'C', label: '异灵根' },
  { value: 'shop', code: '', label: '灵材铺' },
]

const MATRIX_COLUMNS: MatrixColumn[] = [
  { key: 'mix_gold_water', label: '金水' },
  { key: 'mix_water_wood', label: '水木' },
  { key: 'mix_wood_fire', label: '木火' },
  { key: 'mix_fire_soil', label: '火土' },
  { key: 'mix_soil_gold', label: '土金' },
  { key: 'yang_gold', label: '阳金' }, { key: 'yin_gold', label: '阴金' },
  { key: 'yang_water', label: '阳水' }, { key: 'yin_water', label: '阴水' },
  { key: 'yang_wood', label: '阳木' }, { key: 'yin_wood', label: '阴木' },
  { key: 'yang_fire', label: '阳火' }, { key: 'yin_fire', label: '阴火' },
  { key: 'yang_soil', label: '阳土' }, { key: 'yin_soil', label: '阴土' },
  { key: 'yang_ice', label: '阳冰' }, { key: 'yin_ice_yang_water', label: '阴冰' },
  { key: 'yang_wind', label: '阳风' }, { key: 'yin_wind_yang_wood', label: '阴风' },
  { key: 'yang_thunder', label: '阳雷' }, { key: 'yin_thunder_yang_fire', label: '阴雷' },
]
const MATRIX_GROUP_RANGES: Record<MatrixGroup, [number, number]> = {
  cycle: [0, 5],
  polarity: [5, 15],
  variant: [15, 21],
  shop: [0, 0],
}

export function matrixColumns(group: MatrixGroup) {
  const [start, end] = MATRIX_GROUP_RANGES[group]
  return MATRIX_COLUMNS.slice(start, end)
}

export function matrixPriceColumns(group: MatrixGroup, columns: MatrixColumn[]): MatrixPriceColumn[] {
  if (group === 'shop') return []
  if (group === 'cycle') return [{ key: 'cycle', label: '互生价', slotKeys: columns.map(item => item.key) }]
  return [
    { key: 'yang', label: '阳价', slotKeys: columns.filter(item => item.key.startsWith('yang_')).map(item => item.key) },
    { key: 'yin', label: '阴价', slotKeys: columns.filter(item => item.key.startsWith('yin_')).map(item => item.key) },
  ]
}

type ShopPool = {
  startRank: number
  endRank: number
  drawCount: number
  label: string
  perItem: 'one' | 'random'
  note?: string
}
type ShopStage = { key: string; label: string; pools: ShopPool[] }
export const SHOP_STAGES: ShopStage[] = [
  {
    key: 'chapter-1',
    label: '第一章',
    pools: [
      { startRank: 1, endRank: 1, drawCount: 20, label: '一阶下品池', perItem: 'random' },
      { startRank: 2, endRank: 2, drawCount: 10, label: '一阶中品池', perItem: 'one' },
    ],
  },
  {
    key: 'chapter-2-6',
    label: '第二至六章',
    pools: [
      { startRank: 1, endRank: 1, drawCount: 20, label: '一阶下品池', perItem: 'random' },
      { startRank: 2, endRank: 2, drawCount: 10, label: '一阶中品池', perItem: 'one', note: '第三章仙缘城抽20株，单种数量随机' },
      { startRank: 3, endRank: 3, drawCount: 5, label: '一阶上品池', perItem: 'one' },
    ],
  },
  {
    key: 'chapter-7',
    label: '第七章',
    pools: [
      { startRank: 1, endRank: 3, drawCount: 20, label: '一阶合池', perItem: 'one' },
      { startRank: 4, endRank: 4, drawCount: 10, label: '二阶下品池', perItem: 'one' },
    ],
  },
  {
    key: 'map-1005',
    label: '赤霄秘境',
    pools: [
      { startRank: 1, endRank: 6, drawCount: 20, label: '一至二阶合池', perItem: 'one' },
      { startRank: 7, endRank: 9, drawCount: 10, label: '三阶合池', perItem: 'one' },
    ],
  },
]
export const shopPoolForRank = (stage: ShopStage, rank: number) => (
  stage.pools.find(pool => rank >= pool.startRank && rank <= pool.endRank)
)

export const matrixPriceEntries = (row: { cells: Map<string, ZaohuaHerb[]> }, column: MatrixPriceColumn) => {
  const herbs = column.slotKeys.flatMap(key => row.cells.get(key) || [])
  const byPrice = new Map<number, string[]>()
  for (const herb of herbs) byPrice.set(herb.price, [...(byPrice.get(herb.price) || []), herb.name])
  return [...byPrice.entries()]
    .sort(([left], [right]) => left - right)
    .map(([price, names]) => ({ price, names }))
}

const matrixSlotKey = (herb: ZaohuaHerb) => {
  const values = new Map(herb.crafting_attributes.map(item => [item.element, item.value]))
  const positive = [...values].filter(([, value]) => value > 0).map(([key]) => key)
  const negative = [...values].filter(([, value]) => value < 0).map(([key]) => key)
  const pair = (left: string, right: string) => positive.includes(left) && positive.includes(right) && values.size === 2
  if (pair('gold', 'water')) return 'mix_gold_water'
  if (pair('water', 'wood')) return 'mix_water_wood'
  if (pair('wood', 'fire')) return 'mix_wood_fire'
  if (pair('fire', 'soil')) return 'mix_fire_soil'
  if (pair('soil', 'gold')) return 'mix_soil_gold'
  if (negative.includes('ice') && positive.includes('water')) return 'yin_ice_yang_water'
  if (negative.includes('wind') && positive.includes('wood')) return 'yin_wind_yang_wood'
  if (negative.includes('thunder') && positive.includes('fire')) return 'yin_thunder_yang_fire'
  if (values.size === 1) {
    const [elementKey, value] = [...values][0] || []
    if (elementKey && value) return `${value < 0 ? 'yin' : 'yang'}_${elementKey}`
  }
  return 'other'
}

export function buildMatrixRows(herbs: readonly ZaohuaHerb[]) {
  const byGrade = new Map<number, ZaohuaHerb[]>()
  for (const herb of herbs) byGrade.set(herb.grade_rank, [...(byGrade.get(herb.grade_rank) || []), herb])
  const rows = [...byGrade.entries()].sort(([left], [right]) => left - right).map(([rank, gradeHerbs]) => {
    const cells = new Map<string, ZaohuaHerb[]>()
    for (const herb of gradeHerbs) {
      const key = matrixSlotKey(herb)
      cells.set(key, [...(cells.get(key) || []), herb])
    }
    return {
      rank,
      gradeName: gradeHerbs[0]?.grade_name || '',
      cells,
    }
  })
  for (const [rank, gradeName] of [[13, '五阶下品'], [14, '五阶中品'], [15, '五阶上品']] as const) {
    if (!byGrade.has(rank)) rows.push({ rank, gradeName, cells: new Map<string, ZaohuaHerb[]>() })
  }
  return rows.sort((left, right) => left.rank - right.rank)
}
