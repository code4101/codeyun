import assert from 'node:assert/strict'
import test from 'node:test'
import type { ZaohuaHerb } from '../src/api/zaohua.ts'
import { buildMatrixRows, matrixColumns, matrixPriceColumns, matrixPriceEntries, SHOP_STAGES, shopPoolForRank } from '../src/standard/zaohua/herbs/herbMatrixModel.ts'

function herb(name: string, price: number, values: Record<string, number>) {
  return { name, price, grade_rank: 1, grade_name: '一阶下品',
    crafting_attributes: Object.entries(values).map(([element, value]) => ({ element, label: element, value })),
  } as ZaohuaHerb
}

test('matrix places reciprocal, yin and variant patterns and groups prices', () => {
  const rows = buildMatrixRows([
    herb('甲', 30, { gold: 1, water: 2 }), herb('乙', 30, { water: 1, wood: 1 }),
    herb('丙', 20, { wood: 1, fire: 1 }), herb('丁', 40, { ice: -1, water: 2 }), herb('戊', 30, { gold: -1 }),
  ])
  assert.deepEqual(rows.map(row => row.rank), [1, 13, 14, 15])
  const [first] = rows
  assert.ok(first)
  assert.equal(first.cells.get('yin_ice_yang_water')?.[0]?.name, '丁')
  assert.equal(first.cells.get('yin_gold')?.[0]?.name, '戊')
  const [price] = matrixPriceColumns('cycle', matrixColumns('cycle'))
  assert.ok(price)
  assert.deepEqual(matrixPriceEntries(first, price), [{ price: 20, names: ['丙'] }, { price: 30, names: ['甲', '乙'] }])
  assert.deepEqual((['cycle', 'polarity', 'variant', 'shop'] as const).map(group => matrixColumns(group).length), [5, 10, 6, 0])
})

test('shop pools retain their rank bounds and draw rules', () => {
  const stage = SHOP_STAGES.find(item => item.key === 'map-1005')
  assert.ok(stage)
  assert.equal(shopPoolForRank(stage, 1)?.endRank, 6)
  assert.equal(shopPoolForRank(stage, 7)?.drawCount, 10)
  assert.equal(shopPoolForRank(stage, 9)?.perItem, 'one')
  assert.equal(shopPoolForRank(stage, 10), undefined)
})
