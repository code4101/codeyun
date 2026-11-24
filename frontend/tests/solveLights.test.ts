import assert from 'node:assert/strict'
import test from 'node:test'
import { solveLights, type LightPress } from '../src/standard/magic-craft/xor-matrix/solveLights.ts'

const offsets = [[0, 0], [0, 1], [0, -1], [1, 0], [-1, 0]]

function applyPresses(grid: boolean[][], presses: LightPress[]) {
  const result = grid.map(row => row.slice())
  for (const { row, column } of presses) {
    for (const [dr, dc] of offsets) {
      const cells = result[row + dr]
      const cell = column + dc
      if (cells && cell >= 0 && cell < cells.length) cells[cell] = !cells[cell]
    }
  }
  return result
}

test('the solver matches exhaustive minimum press counts for every board up to 3×3', () => {
  for (const rows of [1, 2, 3]) for (const columns of [1, 2, 3]) {
    const states = 1 << (rows * columns)
    const allLit = Array.from({ length: rows }, () => Array.from({ length: columns }, () => true))
    const minima = new Map<string, number>()
    for (let mask = 0; mask < states; mask++) {
      const presses = Array.from({ length: rows * columns }, (_, cell) => cell)
        .filter(cell => mask & (1 << cell)).map(cell => ({ row: Math.floor(cell / columns), column: cell % columns }))
      const pattern = JSON.stringify(applyPresses(allLit, presses))
      minima.set(pattern, Math.min(minima.get(pattern) ?? Infinity, presses.length))
    }
    for (let mask = 0; mask < states; mask++) {
      const grid = allLit.map((cells, row) => cells.map((_, column) => Boolean(mask & (1 << (row * columns + column)))))
      const minimum = minima.get(JSON.stringify(grid))
      const solved = solveLights(grid)
      assert.equal(solved?.length, minimum, `${rows}×${columns} board ${mask}`)
      if (solved) assert.deepEqual(applyPresses(grid, solved), allLit)
    }
  }
})

test('a full 10×10 board can be solved and invalid dimensions fail explicitly', () => {
  const allLit = Array.from({ length: 10 }, () => Array.from({ length: 10 }, () => true))
  const presses = [{ row: 0, column: 9 }, { row: 9, column: 0 }, { row: 5, column: 5 }]
  const board = applyPresses(allLit, presses)
  const solved = solveLights(board)
  assert.ok(solved && solved.length <= presses.length)
  assert.deepEqual(applyPresses(board, solved), allLit)
  assert.throws(() => solveLights([[true], []]), RangeError)
  assert.throws(() => solveLights([new Array(11).fill(false)]), RangeError)
})
