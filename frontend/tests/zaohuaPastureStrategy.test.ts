import assert from 'node:assert/strict'
import test from 'node:test'
import { calculateStrategy, PlantingSearchLimit } from '../src/standard/zaohua/pasture/pastureStrategy.ts'

const plots = [1, 2, 3].map((coefficient, index) => ({ index, coefficient }))
const targets = [0, 1].map(row => ({ row, herbId: 11 + row, demand: 1, grade: '下品' }))

test('exact planting assignment maximizes the slowest target', () => {
  const plan = calculateStrategy({ plots, targets })
  assert.ok(plan)
  assert.equal(plan.daysPerUnit, 10 / 3)
  assert.deepEqual([...plan.ratios], [[0, 1], [1, 1]])
  assert.deepEqual([...plan.herbByCell], [[0, 11], [1, 11], [2, 12]])
})

test('separate requirements for one herb keep separate ratios', () => {
  const plan = calculateStrategy({ plots: plots.slice(1), targets: targets.map(target => ({ ...target, herbId: 11 })) })
  assert.ok(plan)
  assert.deepEqual([...plan.ratios].map(([row, ratio]) => [row, ratio.toFixed(2)]), [[0, '1.00'], [1, '1.50']])
  assert.equal(calculateStrategy({ plots: plots.slice(0, 1), targets }), null)
})

test('too many reachable states fails explicitly without a partial allocation', () => {
  const sample = Array.from({ length: 9 }, (_, row) => ({ ...targets[0]!, row }))
  const cells = sample.map(({ row: index }) => ({ index, coefficient: index + 1 }))
  assert.throws(() => calculateStrategy({ plots: cells, targets: sample }), PlantingSearchLimit)
})
