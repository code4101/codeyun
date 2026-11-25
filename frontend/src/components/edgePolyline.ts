export interface EdgePoint {
  x: number
  y: number
}

export interface EdgeSection {
  startPoint?: EdgePoint
  bendPoints?: EdgePoint[]
  endPoint?: EdgePoint
}

export interface EdgeRouteData {
  routePoints?: EdgePoint[]
  elkSections?: EdgeSection[]
}

const near = (a: number, b: number) => Math.abs(a - b) < 0.5

function routePoints(data?: EdgeRouteData) {
  if (Array.isArray(data?.routePoints) && data.routePoints.length > 1) return data.routePoints
  if (!Array.isArray(data?.elkSections)) return []
  return data.elkSections.flatMap(({ startPoint, bendPoints, endPoint }) => [
    ...(startPoint ? [startPoint] : []),
    ...(Array.isArray(bendPoints) ? bendPoints : []),
    ...(endPoint ? [endPoint] : []),
  ])
}

function compress(points: EdgePoint[]) {
  const result: EdgePoint[] = []
  for (const point of points) {
    const previous = result[result.length - 1]
    if (previous && near(previous.x, point.x) && near(previous.y, point.y)) continue
    result.push(point)
    while (result.length >= 3) {
      const a = result[result.length - 3]!
      const b = result[result.length - 2]!
      const c = result[result.length - 1]!
      const sameX = near(a.x, b.x) && near(b.x, c.x)
      const sameY = near(a.y, b.y) && near(b.y, c.y)
      if (!sameX && !sameY) break
      result.splice(result.length - 2, 1)
    }
  }
  return result
}

/** Build the routed path and place its label halfway along the actual line. */
export function edgePolyline(data?: EdgeRouteData) {
  const points = compress(routePoints(data))
  const first = points[0]
  if (!first || points.length < 2) return undefined

  const segments = points.slice(1).map((end, index) => {
    const start = points[index]!
    return { start, end, length: Math.hypot(end.x - start.x, end.y - start.y) }
  })
  const path = `M ${first.x} ${first.y}${points.slice(1).map(point => ` L ${point.x} ${point.y}`).join('')}`
  let remaining = segments.reduce((length, segment) => length + segment.length, 0) / 2
  for (const { start, end, length } of segments) {
    if (remaining <= length) {
      const ratio = length ? remaining / length : 0
      return { path, x: start.x + (end.x - start.x) * ratio, y: start.y + (end.y - start.y) * ratio }
    }
    remaining -= length
  }
  return { path, x: first.x, y: first.y }
}
