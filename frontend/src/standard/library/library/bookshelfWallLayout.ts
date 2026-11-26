export interface WallSitePosition {
  shelfIndex: number
  xRatio: number
  yRatio: number
}

export type WallSitePositions = Record<string, WallSitePosition>

export function clampWallSiteRatio(pointerCoordinate: number, layerSize: number, itemSize: number) {
  if (layerSize <= 0) return 0.5
  const halfRatio = Math.min(0.5, itemSize / (2 * layerSize))
  return Math.min(1 - halfRatio, Math.max(halfRatio, pointerCoordinate / layerSize))
}

export function wallSitePosition(shelfIndex: number, layer: DOMRect, x: number, y: number, width: number, height: number): WallSitePosition {
  return {
    shelfIndex,
    xRatio: clampWallSiteRatio(x - layer.left, layer.width, width),
    yRatio: clampWallSiteRatio(y - layer.top, layer.height, height),
  }
}

type WallItem = { id: string; rect: DOMRect }

/** Align logo centers along their dominant axis and leave 12px between neighboring cards. */
export function alignWallSites(shelfIndex: number, layer: DOMRect, items: WallItem[]): WallSitePositions {
  const axisRange = (axis: 'x' | 'y') => {
    const centers = items.map(({ rect }) => axis === 'x' ? rect.x + rect.width / 2 : rect.y + rect.height / 2)
    return Math.max(...centers) - Math.min(...centers)
  }
  const horizontal = axisRange('x') >= axisRange('y')
  const direction = horizontal ? 'width' : 'height'
  const left = horizontal ? layer.left : layer.top
  const entries = items.map(({ id, rect }) => ({
    id, rect,
    axis: horizontal ? rect.x + rect.width / 2 : rect.y + rect.height / 2,
    cross: horizontal ? rect.y + rect.height / 2 : rect.x + rect.width / 2,
  })).sort((a, b) => a.axis - b.axis)
  const gap = 12
  const span = entries.reduce((total, item) => total + item.rect[direction], 0) + gap * (entries.length - 1)
  const center = entries.reduce((total, item) => total + item.axis, 0) / entries.length
  const cross = entries.reduce((total, item) => total + item.cross, 0) / entries.length
  let cursor = Math.min(Math.max(left, center - span / 2), left + Math.max(0, layer[direction] - span))
  const positions: WallSitePositions = {}
  for (const { id, rect } of entries) {
    const axis = cursor + rect[direction] / 2
    positions[id] = wallSitePosition(shelfIndex, layer, horizontal ? axis : cross, horizontal ? cross : axis, rect.width, rect.height)
    cursor += rect[direction] + gap
  }
  return positions
}
