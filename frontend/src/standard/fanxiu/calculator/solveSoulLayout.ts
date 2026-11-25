import type { SoulLayout } from './soulLayout'

interface Placement {
  cells: number[]
  mask: bigint
}

export interface SoulSolution {
  score: number
  grid: number[]
  rows: number
  cols: number
}

export function shapeCells(code: string, custom = false) {
  const lines = custom ? code.split(/\r?\n/) : code.trim().split(/[\n;]/)
  const cells = lines.flatMap((line, row) => line.split('').flatMap((character, col) =>
    character === '.' || character === ' ' || character === '0' ? [] : [{ row, col }]))
  return { cells, rows: lines.length, cols: Math.max(0, ...lines.map(line => line.length)) }
}

function placementsFor(shape: ReturnType<typeof shapeCells>, rows: number, cols: number) {
  const placements: Placement[] = []
  for (let row = 0; row <= rows - shape.rows; row++) {
    for (let col = 0; col <= cols - shape.cols; col++) {
      const cells = shape.cells.map(cell => (row + cell.row) * cols + col + cell.col)
      const mask = cells.reduce((occupied, index) => occupied | (1n << BigInt(index)), 0n)
      placements.push({ cells, mask })
    }
  }
  return placements
}

/** Tries all legal placements in score and board order, preserving deterministic ties. */
export function solveSoulLayout({ rows, cols, items }: SoulLayout): SoulSolution | null {
  const candidates = items.map((item, index) => {
    const shape = shapeCells(item.isCustomMode ? item.customVal : item.code, item.isCustomMode)
    return { id: index + 1, score: item.score, shape }
  }).filter(item => item.shape.cells.length > 0).sort((a, b) => b.score - a.score)
  if (!candidates.length) return null

  const entries = candidates.map(item => ({ ...item, placements: placementsFor(item.shape, rows, cols) }))
    .filter(item => item.placements.length > 0)
  const capacity = rows * cols
  // Relax the placement constraints to a cell budget. This is an upper bound
  // on every continuation because all placements of one item use the same area.
  const totalScore = entries.reduce((total, item) => total + item.score, 0)
  const exactIntegerScores = Number.isSafeInteger(totalScore) && entries.every(item => Number.isSafeInteger(item.score))
  const scoreBound = exactIntegerScores
    ? Array.from({ length: entries.length + 1 }, () => new Float64Array(capacity + 1))
    : null
  if (scoreBound) {
    for (let index = entries.length - 1; index >= 0; index--) {
      const item = entries[index]!
      const area = item.shape.cells.length
      const next = scoreBound[index + 1]!
      const current = scoreBound[index]!
      for (let cells = 0; cells <= capacity; cells++) {
        current[cells] = cells < area ? next[cells]! : Math.max(next[cells]!, item.score + next[cells - area]!)
      }
    }
  }
  const grid = new Array<number>(capacity).fill(0)
  let bestScore = -1
  let bestGrid = grid.slice()

  function visit(index: number, score: number, occupied: bigint, freeCells: number) {
    // For fractional scores, compare in traversal order to avoid rounding the
    // bound below a result reachable by the same sequence of additions.
    let upper = score
    if (scoreBound) upper += scoreBound[index]![freeCells]!
    else for (let next = index; next < entries.length; next++) upper += entries[next]!.score
    if (upper <= bestScore) return
    const item = entries[index]
    if (!item) {
      bestScore = score
      bestGrid = grid.slice()
      return
    }
    for (const place of item.placements) {
      if ((occupied & place.mask) !== 0n) continue
      for (const cell of place.cells) grid[cell] = item.id
      visit(index + 1, score + item.score, occupied | place.mask, freeCells - place.cells.length)
      for (const cell of place.cells) grid[cell] = 0
    }
    visit(index + 1, score, occupied, freeCells)
  }

  visit(0, 0, 0n, capacity)
  return { score: bestScore, grid: bestGrid, rows, cols }
}
