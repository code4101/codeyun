import { readFileSync, statSync } from 'node:fs'
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http'

type Row = Record<string, unknown>
export type CatalogQuery = {
  kind: MystiaKind
  q: string
  needle: string
  page: number
  page_size: number
  sort_by: string
  sort_order: '' | 'asc' | 'desc'
}
type ParsedCatalog = { data: Row; floats: WeakMap<object, Set<string>>; integerKeys: boolean; search: WeakMap<Row, string> }
const protocol = 1
export const mystiaKinds = ['foods', 'ingredients', 'beverages', 'guests', 'special_guests', 'special_guest_records', 'locations', 'images', 'audio'] as const
export type MystiaKind = (typeof mystiaKinds)[number]
const kinds = new Set<string>(mystiaKinds)

export function isMystiaKind(value: unknown): value is MystiaKind {
  return typeof value === 'string' && kinds.has(value)
}

function isRow(value: unknown): value is Row {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isIntegerKey(key: string) {
  return /^(?:0|[1-9]\d*)$/.test(key) && Number(key) < 2 ** 32 - 1
}

function parseCatalog(raw: string, version: number): ParsedCatalog {
  const floats = new WeakMap<object, Set<string>>()
  let integerKeys = false
  // Older Python exports may have unquoted NaN or Infinity. Keep them internally, without changing HTTP serialization.
  let nanToken = '1e10000000000001'
  while (raw.includes(nanToken)) nanToken += '0'
  const source = raw.replace(/"(?:[^"\\]|\\[\s\S])*"|(-?Infinity|NaN)\b/g, (token, special: string | undefined) => {
    if (!special) return token
    if (special === 'NaN') return nanToken
    return special === '-Infinity' ? '-1e9999' : '1e9999'
  })
  const data: unknown = JSON.parse(source, function (this: object, key: string, value: unknown, context?: { source?: string }) {
    if (!Array.isArray(this) && isIntegerKey(key)) integerKeys = true
    if (typeof value !== 'number') return value
    const token = context?.source
    if (!token) throw new Error('Unsupported catalog number')
    if (token === nanToken) return NaN
    if (/[.eE]/.test(token)) {
      let keys = floats.get(this)
      if (!keys) { keys = new Set(); floats.set(this, keys) }
      keys.add(key)
    } else if (!Number.isSafeInteger(value)) {
      throw new Error('Catalog integer would lose precision')
    }
    return value
  })
  if (!isRow(data) || data.schema_version !== version) throw new Error('Unexpected catalog schema')
  return { data, floats, integerKeys, search: new WeakMap() }
}

// Search results include raw fields, so keep the Python JSON separators and float notation.
function pythonFloat(value: number) {
  if (Object.is(value, -0)) return '-0.0'
  const [mantissa, exponentText] = value.toExponential().split('e')
  const exponent = Number(exponentText)
  if (exponent < -4 || exponent >= 16) {
    return `${mantissa}e${exponent < 0 ? '-' : '+'}${String(Math.abs(exponent)).padStart(2, '0')}`
  }
  const decimal = String(value)
  return decimal.includes('.') ? decimal : `${decimal}.0`
}

function quotedString(value: string) {
  const quote = value.includes("'") && !value.includes('"') ? '"' : "'"
  let text = quote
  for (const character of value) {
    if (character === quote || character === '\\') text += `\\${character}`
    else if (character === '\n') text += '\\n'
    else if (character === '\r') text += '\\r'
    else if (character === '\t') text += '\\t'
    else if (character !== ' ' && /[\p{C}\p{Z}]/u.test(character)) {
      const code = character.codePointAt(0)!
      const [prefix, digits] = code < 256 ? ['x', 2] : code < 65536 ? ['u', 4] : ['U', 8]
      text += `\\${prefix}${code.toString(16).padStart(digits, '0')}`
    } else text += character
  }
  return text + quote
}

function structuredText(value: unknown, floats: ParsedCatalog['floats'], pythonRepr = false, isFloat = false): string {
  if (typeof value === 'number' && !Number.isFinite(value)) {
    if (Number.isNaN(value)) return pythonRepr ? 'nan' : 'NaN'
    const infinity = pythonRepr ? 'inf' : 'Infinity'
    return value < 0 ? `-${infinity}` : infinity
  }
  if (typeof value === 'number' && isFloat) return pythonFloat(value)
  if (pythonRepr && typeof value === 'string') return quotedString(value)
  if (pythonRepr && typeof value === 'boolean') return value ? 'True' : 'False'
  if (pythonRepr && value === null) return 'None'
  if (Array.isArray(value)) {
    const numbers = floats.get(value)
    const members = value.map((item, index) => structuredText(item, floats, pythonRepr, numbers?.has(String(index))))
    return `[${members.join(', ')}]`
  }
  if (isRow(value)) {
    const numbers = floats.get(value)
    const entries = Object.entries(value)
    if (pythonRepr && entries.some(([key]) => isIntegerKey(key))) throw new Error('Sort requires original object order')
    const members = entries.map(([key, item]) => `${pythonRepr ? quotedString(key) : JSON.stringify(key)}: ${structuredText(item, floats, pythonRepr, numbers?.has(key))}`)
    return `{${members.join(', ')}}`
  }
  return JSON.stringify(value)
}

function compareText(left: string, right: string) {
  for (let offset = 0; offset < Math.min(left.length, right.length);) {
    const a = left.codePointAt(offset)!, b = right.codePointAt(offset)!
    if (a !== b) return a - b
    offset += a > 0xffff ? 2 : 1
  }
  return left.length - right.length
}

function sortKey(row: Row, field: string, floats: ParsedCatalog['floats']) {
  const value = Object.hasOwn(row, field) ? row[field] : null
  if (value == null || value === '') return null
  if (typeof value === 'number' && Number.isNaN(value)) throw new Error('Sort requires Python NaN ordering')
  if (typeof value === 'number' || typeof value === 'boolean') return Number(value)
  return (typeof value === 'string' ? value : structuredText(value, floats, true)).toLowerCase()
}

function compareKeys(a: string | number | null, b: string | number | null) {
  if (a === null || b === null) return Number(a === null) - Number(b === null)
  if (typeof a === 'string' && typeof b === 'string') return compareText(a, b)
  if (typeof a === 'number' && typeof b === 'number') return a - b
  throw new Error('Mixed sort field types')
}

function metadata({ data }: ParsedCatalog) {
  return { source: data.source === undefined ? {} : data.source, stats: data.stats === undefined ? {} : data.stats }
}

function listEntries(catalog: ParsedCatalog, query: CatalogQuery) {
  const value = catalog.data[query.kind] || []
  if (!Array.isArray(value) || !value.every(isRow)) throw new Error('Invalid catalog rows')
  let rows: Row[] = value
  if (query.needle) {
    // JavaScript reorders integer object keys. Preserve boundary-sensitive searches through Python.
    if (catalog.integerKeys && /[",:]/.test(query.needle)) throw new Error('Search requires original object order')
    rows = value.filter(row => {
      let text = catalog.search.get(row)
      if (text === undefined) {
        text = structuredText(row, catalog.floats).toLowerCase()
        catalog.search.set(row, text)
      }
      return text.includes(query.needle)
    })
  }
  const direction = query.sort_by ? query.sort_order : ''
  if (direction) {
    const factor = direction === 'desc' ? -1 : 1
    rows = rows.map(row => ({ row, key: sortKey(row, query.sort_by, catalog.floats) }))
      .sort((left, right) => factor * compareKeys(left.key, right.key)).map(item => item.row)
  }
  const total = rows.length
  const totalPages = Math.max(1, Math.ceil(total / query.page_size))
  const page = Math.min(query.page, totalPages)
  const start = (page - 1) * query.page_size
  return { kind: query.kind, query: query.q, page, page_size: query.page_size,
    sort_by: query.sort_by, sort_order: direction, total, total_pages: totalPages,
    items: rows.slice(start, start + query.page_size), ...metadata(catalog) }
}

function catalogReader(path: string, version: number) {
  let cache: { revision: string; catalog: ParsedCatalog } | undefined
  function revision() {
    const stat = statSync(path, { bigint: true })
    if (!stat.isFile()) throw new Error('Missing catalog file')
    return `${stat.ino}:${stat.size}:${stat.mtimeNs}:${stat.ctimeNs}`
  }
  return () => {
    const before = revision()
    if (cache?.revision === before) return cache.catalog
    const catalog = parseCatalog(readFileSync(path, 'utf8'), version)
    if (revision() !== before) throw new Error('Catalog changed during the read')
    cache = { revision: before, catalog }
    return catalog
  }
}

export function createCatalogProjection(path: string, version: number) {
  const readCatalog = catalogReader(path, version)
  return (query: 'summary' | CatalogQuery) => {
    const catalog = readCatalog()
    if (query === 'summary') return { schema_version: version, ...metadata(catalog) }
    return listEntries(catalog, query)
  }
}

function isQuery(value: Row): value is Row & CatalogQuery {
  return isMystiaKind(value.kind) && typeof value.q === 'string' && typeof value.needle === 'string'
    && typeof value.page === 'number' && Number.isSafeInteger(value.page) && value.page >= 1
    && typeof value.page_size === 'number' && Number.isSafeInteger(value.page_size) && value.page_size >= 1 && value.page_size <= 200
    && typeof value.sort_by === 'string' && (value.sort_order === '' || value.sort_order === 'asc' || value.sort_order === 'desc')
}

function probe() {
  const catalog = parseCatalog('{"schema_version":9,"foods":[{"id":1,"name":"赤","rate":1.0},{"id":2,"name":"赤","rate":1.0},{"id":3,"name":"蓝","rate":1}]}', 9)
  return { protocol, body: listEntries(catalog, {
    kind: 'foods', q: '"Rate": 1.0', needle: '"rate": 1.0', page: 9, page_size: 1, sort_by: 'id', sort_order: 'desc',
  }) }
}

async function readJson(request: IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = []
  let size = 0
  for await (const chunk of request) {
    size += chunk.length
    if (size > 64 * 1024) throw new Error('Oversized catalog query')
    chunks.push(chunk)
  }
  return JSON.parse(Buffer.concat(chunks).toString('utf8'))
}

function send(response: ServerResponse, status: number, body: object) {
  // Like the FastAPI response, JSON.stringify writes non-finite numbers as null.
  const json = JSON.stringify(body)
  response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' }).end(json)
}

function startWorker() {
  const [portText, owner, path, versionText] = process.argv.slice(2)
  const port = Number(portText), version = Number(versionText)
  if (!Number.isInteger(port) || port < 0 || port > 65535 || owner !== '--owned' || !path || !Number.isSafeInteger(version)) {
    throw new Error('Start through the CodeYun catalog service launcher')
  }

  const project = createCatalogProjection(path, version)
  const server = createServer({ requestTimeout: 2_000 }, async (request, response) => {
    try {
      if (request.method === 'GET' && request.url === '/health') return send(response, 200, { service: 'mystia-catalog', protocol })
      if (request.method === 'GET' && request.url === '/probe') return send(response, 200, probe())
      if (request.method !== 'POST' || request.url !== '/catalog') return send(response, 404, { detail: 'Unknown endpoint' })
      const query = await readJson(request).catch(() => null)
      if (!isRow(query) || (query.kind !== 'summary' && !isQuery(query))) return send(response, 400, { detail: 'Invalid catalog query' })
      if (query.kind === 'summary') return send(response, 200, { protocol, body: project('summary') })
      if (isQuery(query)) return send(response, 200, { protocol, body: project(query) })
    } catch {
      if (!response.destroyed && !response.headersSent) send(response, 503, { detail: 'Catalog unavailable' })
    }
  })

  server.listen(port, '127.0.0.1', () => {
    const address = server.address()
    if (address && typeof address === 'object') console.log(JSON.stringify({ port: address.port }))
  })
  process.stdin.once('end', () => server.close())
  process.stdin.resume()
  process.on('SIGINT', () => server.close())
  process.on('SIGTERM', () => server.close())
}

if (import.meta.main) startWorker()
