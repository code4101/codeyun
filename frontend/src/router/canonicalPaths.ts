type Params = Record<string, string>
type Segment = { literal: string } | { name: string; optional: boolean }

const parameter = /^:([A-Za-z0-9_]+)(\?)?$/

function pathSegments(path: string) {
  return path === '/' ? [] : path.replace(/^\//, '').replace(/\/$/, '').split('/')
}

function decodeParam(value: string) {
  try { return decodeURIComponent(value) } catch { return value }
}

function compile(path: string): Segment[] | null {
  const result: Segment[] = []
  let optionalSuffix = false
  for (const segment of pathSegments(path)) {
    if (!segment.startsWith(':')) {
      if (optionalSuffix) return null
      result.push({ literal: segment.toLowerCase() })
      continue
    }
    const match = parameter.exec(segment)
    if (!match || (optionalSuffix && !match[2])) return null
    optionalSuffix = Boolean(match[2])
    result.push({ name: match[1]!, optional: optionalSuffix })
  }
  return result
}

function matchPath(pattern: Segment[], path: string[]): Params | undefined {
  if (path.length > pattern.length) return undefined
  const params: Params = Object.create(null)
  for (const [index, segment] of pattern.entries()) {
    const part = path[index]
    if ('literal' in segment) {
      if (part?.toLowerCase() !== segment.literal) return undefined
    } else {
      if (!part && !(part === undefined && segment.optional)) return undefined
      params[segment.name] = part === undefined ? '' : decodeParam(part)
    }
  }
  return params
}

const specificity = (segment: Segment) => 'literal' in segment ? 3 : segment.optional ? 1 : 2

/** Canonical pages use literals and single-segment params, with optional params at the end. */
export function createCanonicalMatcher<Page extends { canonicalPath: string }>(pages: readonly Page[]) {
  const compiled = pages.flatMap(page => {
    const pattern = compile(page.canonicalPath)
    return pattern ? [{ page, pattern }] : []
  }).sort((a, b) => {
    for (const [index, left] of a.pattern.entries()) {
      const right = b.pattern[index]
      if (!right) break
      const difference = specificity(right) - specificity(left)
      if (difference) return difference
    }
    return a.pattern.length - b.pattern.length
  })

  return (pathname: string) => {
    const path = pathSegments(pathname)
    for (const { page, pattern } of compiled) {
      const params = matchPath(pattern, path)
      if (params) return { page, params }
    }
    return undefined
  }
}
