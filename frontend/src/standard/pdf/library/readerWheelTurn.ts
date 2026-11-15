/** 一次滚轮/触控板手势只翻一组；累计小位移，忽略同一手势的惯性尾部。 */
export function createReaderWheelTurn() {
  let lastEvent = -Infinity
  let lastTurn = -Infinity
  let accumulated = 0
  let direction = 0
  let consumed = false
  return {
    reset() { lastEvent = lastTurn = -Infinity; accumulated = direction = 0; consumed = false },
    push(delta: number, now: number): number {
      if (!Number.isFinite(delta) || delta === 0) return 0
      const sign = Math.sign(delta)
      if (now - lastEvent > 160 || sign !== direction) { accumulated = 0; consumed = false }
      lastEvent = now
      direction = sign
      if (consumed || now - lastTurn < 320) return 0
      accumulated += delta
      if (Math.abs(accumulated) < 48) return 0
      consumed = true
      lastTurn = now
      return sign
    },
  }
}
