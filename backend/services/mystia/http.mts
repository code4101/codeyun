import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { createCatalogProjection, isMystiaKind, mystiaKinds, type CatalogQuery } from './catalog.mts'

type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void
type ValidationError = {
  type: string
  loc: ['path' | 'query', string]
  msg: string
  input: string
  ctx?: Record<string, string | number>
}

const catalogRoute = '/api/mystia/catalog'
const categoryPrefix = `${catalogRoute}/`
const listedKinds = mystiaKinds.map(kind => `'${kind}'`)
const expectedKinds = `${listedKinds.slice(0, -1).join(', ')} or ${listedKinds.at(-1)}`
const sortPattern = '^(|asc|desc)$'
const projectionHeaders = { 'X-CodeYun-Mystia-Catalog': 'typescript' }
const integerWhitespace = /\p{White_Space}/u
const pythonWhitespace = /[\p{White_Space}\u001c-\u001f]/u

function strip(value: string, whitespace: RegExp) {
  let start = 0, end = value.length
  while (start < end && whitespace.test(value[start])) start++
  while (start < end && whitespace.test(value[end - 1])) end--
  return value.slice(start, end)
}

function pagination(input: string, field: 'page' | 'page_size', errors: ValidationError[]): number {
  const loc: ValidationError['loc'] = ['query', field]
  // The legacy parser has special error behavior around its integer size limit.
  if (input.length > 4300) throw new Error('Pagination requires Python integer validation')
  const token = strip(input, integerWhitespace)
  if (!/^[+-]?\d(?:_?\d)*(?:\.0+)?$/.test(token)) {
    errors.push({ type: 'int_parsing', loc, msg: 'Input should be a valid integer, unable to parse string as an integer', input })
    return 1
  }
  const value = BigInt(token.split('.', 1)[0].replaceAll('_', ''))
  if (value < 1n) {
    errors.push({ type: 'greater_than_equal', loc, msg: 'Input should be greater than or equal to 1', input, ctx: { ge: 1 } })
  } else if (field === 'page_size' && value > 200n) {
    errors.push({ type: 'less_than_equal', loc, msg: 'Input should be less than or equal to 200', input, ctx: { le: 200 } })
  }
  // The projection clamps page to the number of pages, even for very large integers.
  return Math.min(Number(value), Number.MAX_SAFE_INTEGER)
}

/** Serve the catalog reads. The gateway replays 503 responses through FastAPI. */
export function createMystiaCatalogHandler({ path, version }: { path: string; version: number }) {
  const project = createCatalogProjection(path, version)
  return (request: IncomingMessage, response: ServerResponse, decodedPath: string, sendJson: SendJson): boolean => {
    const summary = decodedPath === catalogRoute
    const kind = decodedPath.startsWith(categoryPrefix) ? decodedPath.slice(categoryPrefix.length) : ''
    if (!summary && (!kind || kind.includes('/'))) return false
    if (request.method !== 'GET') {
      sendJson(response, 405, { detail: 'Method Not Allowed' }, { Allow: 'GET' })
      return true
    }

    try {
      if (summary) {
        sendJson(response, 200, project('summary'), projectionHeaders)
        return true
      }

      const target = request.url ?? ''
      const queryStart = target.indexOf('?')
      const params = new URLSearchParams(queryStart < 0 ? '' : target.slice(queryStart))
      const last = (key: string, fallback = '') => params.getAll(key).at(-1) ?? fallback
      const errors: ValidationError[] = []
      const validKind = isMystiaKind(kind)
      if (!validKind) {
        errors.push({ type: 'literal_error', loc: ['path', 'kind'], msg: `Input should be ${expectedKinds}`, input: kind, ctx: { expected: expectedKinds } })
      }
      const page = pagination(last('page', '1'), 'page', errors)
      const page_size = pagination(last('page_size', '50'), 'page_size', errors)
      const sortOrder = last('sort_order')
      const validSortOrder = sortOrder === '' || sortOrder === 'asc' || sortOrder === 'desc'
      if (!validSortOrder) {
        errors.push({ type: 'string_pattern_mismatch', loc: ['query', 'sort_order'], msg: `String should match pattern '${sortPattern}'`, input: sortOrder, ctx: { pattern: sortPattern } })
      }
      if (!validKind || !validSortOrder || errors.length) {
        sendJson(response, 422, { detail: errors })
        return true
      }

      const q = last('q')
      const sort_by = strip(last('sort_by'), pythonWhitespace)
      const query: CatalogQuery = {
        kind, q, needle: strip(q, pythonWhitespace).toLowerCase(), page, page_size, sort_by,
        sort_order: sort_by ? sortOrder : '',
      }
      sendJson(response, 200, project(query), projectionHeaders)
    } catch {
      if (!response.destroyed && !response.headersSent) sendJson(response, 503, { detail: 'Catalog unavailable' })
    }
    return true
  }
}
