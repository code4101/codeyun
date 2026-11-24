export const MAX_LIGHTS_DIMENSION = 10

export interface LightPress { row: number; column: number }

/** Turn every light on by toggling each pressed cell and its orthogonal neighbours. */
export function solveLights(grid: readonly (readonly boolean[])[]): LightPress[] | null {
  const rows = grid.length
  const columns = grid[0]?.length ?? 0
  if (!rows || !columns || rows > MAX_LIGHTS_DIMENSION || columns > MAX_LIGHTS_DIMENSION
    || grid.some(row => row.length !== columns)) {
    throw new RangeError('灯阵须为 1 至 10 行、1 至 10 列的矩形。')
  }

  const transposed = rows < columns
  const height = Math.max(rows, columns)
  const width = Math.min(rows, columns)
  const mask = (1 << width) - 1
  const unlit: number[] = []
  for (let row = 0; row < height; row++) {
    let bits = 0
    for (let column = 0; column < width; column++) {
      const lit = transposed ? grid[column][row] : grid[row][column]
      if (!lit) bits |= 1 << column
    }
    unlit.push(bits)
  }

  // Once the first row's presses are chosen, each following row is forced by
  // the lights still off above it. Transposition bounds the search by 2^min(rows, columns).
  let best: number[] | undefined
  let bestWeight = rows * columns + 1
  for (let first = 0; first <= mask; first++) {
    const presses: number[] = []
    let previous = 0
    let current = first
    let weight = 0
    for (const row of unlit) {
      presses.push(current)
      for (let bits = current; bits; bits &= bits - 1) weight++
      const next = row ^ previous ^ current ^ ((current << 1) & mask) ^ (current >> 1)
      previous = current
      current = next
    }
    // The last row has no row below it to fix any remaining unlit cells.
    if (current === 0 && weight < bestWeight) {
      best = presses
      bestWeight = weight
      if (weight === 0) break
    }
  }
  if (!best) return null

  const result: LightPress[] = []
  for (let row = 0; row < height; row++) {
    for (let column = 0; column < width; column++) {
      if (best[row] & (1 << column)) result.push(transposed ? { row: column, column: row } : { row, column })
    }
  }
  return result
}
