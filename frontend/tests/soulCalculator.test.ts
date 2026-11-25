import assert from 'node:assert/strict'
import test from 'node:test'
import { newSoul, parseLayout } from '../src/standard/fanxiu/calculator/soulLayout.ts'
import { shapeCells, solveSoulLayout } from '../src/standard/fanxiu/calculator/solveSoulLayout.ts'

test('packs the best subset and retains list indices after sorting by score', () => {
  const solution = solveSoulLayout({
    rows: 1, cols: 4, items: [newSoul('111', 8), newSoul('11', 6), newSoul('11', 6)],
  })
  assert.deepEqual(solution, { rows: 1, cols: 4, score: 12, grid: [2, 2, 3, 3] })
})

test('supports decimal scores and every cell on a ten-column board', () => {
  const shape = '0000000001'
  const sparse = `${'0000000000;'.repeat(9)}${shape}`
  const solution = solveSoulLayout({ rows: 10, cols: 10, items: [newSoul(sparse, 1.25), newSoul('1', 0.1)] })
  assert.equal(solution?.score, 1.35)
  assert.equal(solution?.grid[99], 1)
  assert.equal(solution?.grid[0], 2)
})

test('restores old imports and normalizes malformed IDs and board bounds', () => {
  const layout = parseLayout({ rows: '2', cols: 99, items: [
    { id: 'old', val: 'custom', custom: ' #\r\n##', score: '4.5' },
    { id: 'old', val: '1', score: -20 },
  ] })
  assert.ok(layout)
  assert.equal(layout.rows, 2)
  assert.equal(layout.cols, 10)
  assert.notEqual(layout.items[0]?.id, layout.items[1]?.id)
  assert.deepEqual(shapeCells(layout.items[0]!.customVal, true).cells,
    [{ row: 0, col: 1 }, { row: 1, col: 0 }, { row: 1, col: 1 }])
  assert.equal(layout.items[0]?.score, 4.5)
  assert.equal(layout.items[1]?.score, 0)
  assert.equal(parseLayout({}), null)
})
