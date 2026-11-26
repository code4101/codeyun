import type { WallSitePosition, WallSitePositions } from './bookshelfWallLayout'

type WallContext = { owner: number | null; shelf: string; generation: number; owned: boolean; active: boolean }
type PixelPositions = Record<string, { x: number; y: number }>
type CanvasExpansion = { from: number }
type WallSnapshot = {
  scope: string
  positions: WallSitePositions
  legacyPositions: PixelPositions
  minWidth: number
  expansion: CanvasExpansion | null
}

function readPositions(value: unknown) {
  const positions: WallSitePositions = {}
  const legacyPositions: PixelPositions = {}
  if (!value || typeof value !== 'object') return { positions, legacyPositions }
  const ratios: Array<[string, WallSitePosition]> = []
  const pixels: Array<[string, { x: number; y: number }]> = []
  for (const [id, raw] of Object.entries(value)) {
    if (!raw || typeof raw !== 'object') continue
    const [shelfIndex, xRatio, yRatio] = [raw.shelfIndex, raw.xRatio, raw.yRatio].map(Number)
    if ([shelfIndex, xRatio, yRatio].every(Number.isFinite)) {
      const clamp = (ratio: number) => Math.max(0, Math.min(1, ratio))
      ratios.push([id, { shelfIndex: Math.max(0, Math.floor(shelfIndex)), xRatio: clamp(xRatio), yRatio: clamp(yRatio) }])
    } else {
      const [x, y] = [raw.x, raw.y].map(Number)
      if (Number.isFinite(x) && Number.isFinite(y)) pixels.push([id, { x, y }])
    }
  }
  return { positions: Object.fromEntries(ratios), legacyPositions: Object.fromEntries(pixels) }
}

/** Persists browser-local wall positions and canvas width for the active account and shelf. */
export function createBookshelfWallSession({
  context, storage, siteIds,
}: {
  context: () => WallContext
  storage: () => Pick<Storage, 'getItem' | 'setItem'>
  siteIds: () => Iterable<string>
}) {
  const listeners = new Set<() => void>()
  let snapshot: WallSnapshot = { scope: '', positions: {}, legacyPositions: {}, minWidth: 0, expansion: null }
  let identity = ''
  let wallKey = ''
  let canvasKey = ''
  let revision = 0
  let disposed = false
  let weeklyPlaced = false
  const keyOf = ({ owner, shelf, generation }: WallContext) => JSON.stringify([owner, shelf, generation])

  function read(key: string) {
    try { return storage().getItem(key) } catch { return null }
  }
  function readJson(key: string): unknown {
    try { return JSON.parse(read(key) ?? 'null') } catch { return null }
  }
  function write(key: string, value: string) {
    try { storage().setItem(key, value) } catch { /* Retain the live snapshot when storage is unavailable. */ }
  }
  function publish(changes: Partial<WallSnapshot>) {
    snapshot = { ...snapshot, ...changes }
    listeners.forEach(listener => listener())
  }
  function sync() {
    const current = context()
    const key = keyOf(current)
    if (disposed || identity === key) return
    identity = key
    const suffix = `${current.owner ?? 'anonymous'}.${current.shelf || 'none'}`
    wallKey = 'codeyun.pdf-library.wall-sites.' + suffix
    canvasKey = 'codeyun.pdf-library.bookshelf.canvas.v2.' + suffix
    weeklyPlaced = read(wallKey + '.ruanyf-weekly-auto-placement.v1') === '1'
    const savedWidth = Number((readJson(canvasKey) as { minWidth?: unknown } | null)?.minWidth)
    publish({ scope: String(++revision), ...readPositions(readJson(wallKey)),
      minWidth: Number.isFinite(savedWidth) && savedWidth > 0 ? Math.floor(savedWidth) : 0, expansion: null })
  }
  function current(scope: string, change: 'canvas' | 'wall' | 'weekly') {
    const value = context()
    return !disposed && snapshot.scope === scope && identity === keyOf(value)
      && (change === 'canvas' || value.owned) && (change === 'weekly' || value.active)
  }
  function save(positions: WallSitePositions, legacyPositions = snapshot.legacyPositions, expansion = snapshot.expansion) {
    write(wallKey, JSON.stringify({ ...legacyPositions, ...positions }))
    publish({ positions, legacyPositions, expansion })
  }
  function known(positions: WallSitePositions) {
    const allowed = new Set(siteIds())
    return Object.fromEntries(Object.entries(positions).filter(([id]) => allowed.has(id)))
  }
  function commit(scope: string, positions: WallSitePositions, defaults: WallSitePositions = {}) {
    if (!current(scope, 'wall')) return false
    save({ ...known(defaults), ...snapshot.positions, ...known(positions) })
    return true
  }
  function migrate(scope: string, positions: WallSitePositions) {
    if (!current(scope, 'wall')) return
    const legacy = { ...snapshot.legacyPositions }
    const converted = Object.fromEntries(Object.entries(known(positions)).filter(([id]) =>
      Object.prototype.hasOwnProperty.call(legacy, id)))
    if (!Object.keys(converted).length) return
    for (const id of Object.keys(converted)) delete legacy[id]
    save({ ...converted, ...snapshot.positions }, legacy)
  }
  function placeWeekly(scope: string, id: string, shelfIndex: number) {
    if (!current(scope, 'weekly')) return
    const position = snapshot.positions[id]
    if (position && weeklyPlaced) return
    weeklyPlaced = true
    write(wallKey + '.ruanyf-weekly-auto-placement.v1', '1')
    save({ ...snapshot.positions, [id]: {
      shelfIndex: Math.max(0, shelfIndex), xRatio: position?.xRatio ?? .5, yRatio: position?.yRatio ?? .28,
    } })
  }
  function expand(scope: string, minWidth: number, from: number) {
    if (!current(scope, 'canvas')) return false
    if (minWidth <= snapshot.minWidth) return false
    write(canvasKey, JSON.stringify({ minWidth }))
    publish({ minWidth, expansion: from > 0 && context().owned ? { from } : null })
    return true
  }
  function finishExpansion(scope: string, expansion: CanvasExpansion, width: number) {
    if (!current(scope, 'wall') || snapshot.expansion !== expansion) return
    if (width <= expansion.from) {
      publish({ expansion: null })
      return
    }
    const ratio = expansion.from / width
    const positions = Object.fromEntries(Object.entries(snapshot.positions).map(([id, position]) =>
      [id, { ...position, xRatio: position.xRatio * ratio }]))
    save(positions, snapshot.legacyPositions, null)
  }
  return {
    sync, getSnapshot: () => snapshot, canEdit: (scope: string) => current(scope, 'wall'),
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    commit, migrate, placeWeekly, expand, finishExpansion,
    dispose() { disposed = true; listeners.clear() },
  }
}
