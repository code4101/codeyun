import { readFileSync, statSync } from 'node:fs'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { parsePydanticInteger } from '../web/pydantic-integer.mts'

type Row = Record<string, unknown>
type Grade = { order: number; color_index: number; color_hex: string }
type Furnace = {
  itemId: number; gradeId: number; displayOrder: number; search: string
  gradeName: string; elementKey: string; elementName: string; data: Row
}
type ValidationError = {
  type: string; loc: ['path' | 'query', string]; msg: string; input: string
  ctx?: Record<string, string | number>
}
type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void

export const furnacesPath = '/api/zaohua/furnaces'
const metaPath = `${furnacesPath}/meta`
const furnacesPrefix = `${furnacesPath}/`
const headers = { 'X-CodeYun-Zaohua-Furnaces': 'typescript' }
const gradeDefinitions = JSON.parse(readFileSync(new URL('../../core/zaohua/grade_definitions.json', import.meta.url), 'utf8')) as Record<number, Grade>
const utf8 = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })
const maxSafe = BigInt(Number.MAX_SAFE_INTEGER)

export function isFurnacePath(path: string) {
  if (path === furnacesPath) return true
  if (!path.startsWith(furnacesPrefix)) return false
  const name = path.slice(furnacesPrefix.length)
  return name.length > 0 && !name.includes('/')
}

function row(value: unknown): Row {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) throw new Error('Invalid catalog object')
  return value as Row
}

function strip(text: string) {
  return text.replace(/^[\p{White_Space}\u001c-\u001f]+|[\p{White_Space}\u001c-\u001f]+$/gu, '')
}

function field(value: unknown, fallback = '') {
  if (!value) return fallback
  if (typeof value === 'string') return value
  throw new Error('Unsupported catalog text')
}

function buildId(value: unknown) {
  return typeof value === 'number' && Number.isSafeInteger(value) ? String(value || '') : field(value)
}

function integer(value: unknown) {
  if (!value) return 0
  if (typeof value !== 'number' || !Number.isSafeInteger(value)) throw new Error('Unsupported catalog integer')
  return value
}

function grade(gradeId: number): Grade {
  const definition = gradeDefinitions[gradeId]
  return {
    order: definition?.order ?? 10_000 + gradeId,
    color_index: definition?.color_index ?? 0,
    color_hex: definition?.color_hex ?? '#757575',
  }
}

function furnace(value: unknown): Furnace {
  const raw = row(value)
  const gradeId = integer(raw.grade_id)
  const visual = grade(gradeId)
  const icon = strip(field(raw.icon_path)).replaceAll('\\', '/').replace(/^\/+|\/+$/g, '')
  return {
    itemId: integer(raw.item_id), gradeId, displayOrder: integer(raw.display_order),
    search: field(raw.search_text), gradeName: field(raw.grade_name),
    elementKey: field(raw.element_key), elementName: field(raw.element_name),
    data: { ...raw, icon_url: icon ? `/api/zaohua/media/icons/${icon}` : '',
      grade_order: visual.order, grade_color_index: visual.color_index, grade_color_hex: visual.color_hex,
      grade_rank: visual.order <= 15 ? visual.order : 0, source_build_id: buildId(raw.source_build_id) },
  }
}

function describe(rows: Furnace[], buildId: string) {
  const grades = new Map<string, { count: number; id: number }>()
  const elements = new Map<string, { key: string; name: string; count: number }>()
  for (const item of rows) {
    const name = item.gradeName || '未命名'
    grades.set(name, { count: (grades.get(name)?.count ?? 0) + 1, id: item.gradeId })
    const key = item.elementKey || 'none'
    const element = item.elementName || '无'
    const identity = JSON.stringify([key, element])
    elements.set(identity, { key, name: element, count: (elements.get(identity)?.count ?? 0) + 1 })
  }
  return {
    furnace_count: rows.length, build_ids: [buildId], storage: 'static_catalog',
    grades: [...grades].map(([name, { count, id }]) => ({ name, count, grade_id: id, ...grade(id) }))
      .sort((a, b) => a.order - b.order || (a.name < b.name ? -1 : Number(a.name > b.name))),
    elements: [...elements.values()],
  }
}

function load(path: string) {
  const data = row(JSON.parse(utf8.decode(readFileSync(path)), (_key, value: unknown) => {
    if (typeof value === 'number' && (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value)))) {
      throw new Error('Unsupported catalog precision')
    }
    return value
  }))
  if (data.schema_version !== 1 || !Array.isArray(data.furnaces)) throw new Error('Unexpected furnace catalog schema')
  const rows = data.furnaces.map(furnace)
  const build = buildId(row(data.source ?? {}).steam_build_id)
  return { rows, meta: describe(rows, build) }
}

function signature(path: string) {
  const stat = statSync(path, { bigint: true })
  return `${stat.ino}:${stat.size}:${stat.mtimeNs}:${stat.ctimeNs}`
}

function requestInteger(input: string, loc: ValidationError['loc'], errors: ValidationError[]) {
  const value = parsePydanticInteger(input)
  if (value === undefined) {
    errors.push({ type: 'int_parsing', loc, msg: 'Input should be a valid integer, unable to parse string as an integer', input })
    return 1n
  }
  const field = loc[1]
  if (loc[0] === 'query' && value < 1n) {
    errors.push({ type: 'greater_than_equal', loc, msg: 'Input should be greater than or equal to 1', input, ctx: { ge: 1 } })
  } else if (field === 'page_size' && value > 200n) {
    errors.push({ type: 'less_than_equal', loc, msg: 'Input should be less than or equal to 200', input, ctx: { le: 200 } })
  }
  return value
}

function pattern(input: string, field: string, choices: readonly string[], errors: ValidationError[]) {
  if (!choices.includes(input)) {
    const pattern = `^(${choices.join('|')})$`
    errors.push({ type: 'string_pattern_mismatch', loc: ['query', field],
      msg: `String should match pattern '${pattern}'`, input, ctx: { pattern } })
  }
}

/** Return false for data or inputs requiring the original Python route. */
export function createFurnaceHandler(path: string) {
  let cached: { signature: string; catalog: ReturnType<typeof load> } | undefined
  function snapshot() {
    const before = signature(path)
    if (cached?.signature === before) return cached.catalog
    const catalog = load(path)
    if (before !== signature(path)) throw new Error('Catalog changed while reading')
    cached = { signature: before, catalog }
    return catalog
  }

  return (request: IncomingMessage, response: ServerResponse, decodedPath: string, send: SendJson): boolean => {
    const sendResult = (status: number, body: unknown, extra: OutgoingHttpHeaders = {}) => {
      send(response, status, body, { ...headers, ...extra })
      return true
    }
    if (request.method !== 'GET') return sendResult(405, { detail: 'Method Not Allowed' }, { Allow: 'GET' })
    const errors: ValidationError[] = []
    const invalid = () => sendResult(422, { detail: errors })
    try {
      if (decodedPath === metaPath) return sendResult(200, snapshot().meta)
      if (decodedPath !== furnacesPath) {
        const id = requestInteger(decodedPath.slice(furnacesPrefix.length), ['path', 'item_id'], errors)
        if (errors.length) return invalid()
        const record = snapshot().rows.find(item => BigInt(item.itemId) === id)
        return record ? sendResult(200, record.data) : sendResult(404, { detail: '丹炉不存在' })
      }
      const target = request.url ?? ''
      const offset = target.indexOf('?')
      const query = new URLSearchParams(offset === -1 ? '' : target.slice(offset + 1))
      const param = (key: string, fallback = '') => query.getAll(key).at(-1) ?? fallback
      const sortBy = param('sort_by', 'number')
      const order = param('sort_order', 'asc')
      pattern(sortBy, 'sort_by', ['number', 'grade'], errors)
      pattern(order, 'sort_order', ['asc', 'desc'], errors)
      const page = requestInteger(param('page', '1'), ['query', 'page'], errors)
      const pageSize = requestInteger(param('page_size', '40'), ['query', 'page_size'], errors)
      if (errors.length) return invalid()
      if (page > maxSafe) return false

      const q = strip(param('q'))
      // Python and Node can use different Unicode releases for non-ASCII case mappings.
      if ([...q].some(character => character.charCodeAt(0) > 127 && character !== character.toLowerCase())) return false
      const needle = q.toLowerCase()
      const gradeName = param('grade')
      const element = param('element')
      const result = snapshot().rows.filter(item => (!needle || item.search.includes(needle))
        && (!gradeName || item.gradeName === gradeName) && (!element || item.elementKey === element))
      const key = (item: Furnace) => sortBy === 'grade' ? item.gradeId : item.displayOrder
      const direction = order === 'desc' ? -1 : 1
      result.sort((a, b) => direction * (key(a) - key(b) || a.itemId - b.itemId))
      const start = (page - 1n) * pageSize
      const items = start < result.length
        ? result.slice(Number(start), Number(start + pageSize)).map(item => item.data) : []
      return sendResult(200, { items, page: Number(page), page_size: Number(pageSize), total: result.length })
    } catch {
      return false
    }
  }
}
