/** Align zero-based positions to a spread, including a last unpaired page. */
export function spreadStart(index: number, columns: number) {
  return Math.floor(Math.max(0, index) / columns) * columns
}

export function turnSpread(page: number, total: number, direction: number, columns: number) {
  const start = spreadStart(page - 1, columns)
  return Math.max(1, Math.min(spreadStart(total - 1, columns) + 1, start + Math.sign(direction) * columns + 1))
}
