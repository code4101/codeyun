import { compatibilityRoutes, type CompatibilityRoute } from './compatibilityRoutes'
import { parseUiLevel } from './uiPresentation'

type QueryValue = string | null
export type BrowserQuery = Record<string, QueryValue | QueryValue[]>

function decodeQuery(value: string) {
  const text = value.replace(/\+/g, ' ')
  try { return decodeURIComponent(text) } catch { return text }
}

export function readBrowserQuery(search: string): BrowserQuery {
  const query: BrowserQuery = Object.create(null)
  for (const pair of search.replace(/^\?/, '').split('&')) {
    if (!pair) continue
    const separator = pair.indexOf('=')
    const key = decodeQuery(separator === -1 ? pair : pair.slice(0, separator))
    const value = separator === -1 ? null : decodeQuery(pair.slice(separator + 1))
    const previous = query[key]
    query[key] = previous === undefined ? value : Array.isArray(previous) ? [...previous, value] : [previous, value]
  }
  return query
}

function stringifyBrowserQuery(query: BrowserQuery) {
  return Object.entries(query).flatMap(([key, value]) => (Array.isArray(value) ? value : [value]).map(item => {
    const pair = new URLSearchParams([[key, item ?? '']]).toString()
    return item === null ? pair.slice(0, -1) : pair
  })).join('&')
}

export function compatibilityPattern(rule: CompatibilityRoute) {
  return rule.prefix ? `${rule.path}/:pathMatch(.*)*` : rule.path
}

export function compatibilityHref(target: { path: string; query: BrowserQuery; hash: string }) {
  const query = stringifyBrowserQuery(target.query)
  return `${target.path}${query ? `?${query}` : ''}${target.hash}`
}

/** Explicit query and hash in the destination take precedence over the input URL. */
export function resolveCompatibilityTarget(rule: CompatibilityRoute, input: { path: string; query: BrowserQuery; hash: string }) {
  const destination = new URL(rule.target, 'https://codeyun.invalid')
  const suffix = rule.prefix ? input.path.slice(rule.path.length) : ''
  const path = (suffix ? `${destination.pathname.replace(/\/$/, '')}${suffix}` : destination.pathname).replace(/^\/+/, '/')
  const query = { ...input.query, ...readBrowserQuery(destination.search) }
  if (rule.standalone) query.ui = String(parseUiLevel(input.query.ui) ?? 1)
  return { path, query, hash: destination.hash || input.hash, ...(rule.standalone ? { replace: true } : {}) }
}

export function followCompatibilityUrl(input: URL) {
  let url = input
  let replace = false
  const visited = new Set<string>()
  while (true) {
    if (visited.has(url.pathname)) throw new Error(`兼容规则形成循环：${url.pathname}`)
    visited.add(url.pathname)
    const path = url.pathname.replace(/\/$/, '').toLowerCase()
    const rule = compatibilityRoutes.find(rule => rule.path === path || rule.aliases?.includes(path)
      || (rule.prefix && path.startsWith(`${rule.path}/`)))
    if (!rule) return { url, replace }
    const target = resolveCompatibilityTarget(rule, { path: url.pathname, query: readBrowserQuery(url.search), hash: url.hash })
    url = new URL(compatibilityHref(target), url.origin)
    replace ||= target.replace === true
  }
}
