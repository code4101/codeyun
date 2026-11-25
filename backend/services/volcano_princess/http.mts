import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { audioCategories, createAudioCatalogReader, normalizeAudioNeedle, type AudioCatalogQuery } from './catalog.mts'

type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void
type ValidationError = {
  type: string
  loc: ['path' | 'query', string]
  msg: string
  input: string
  ctx?: Record<string, string | number>
}

const audioPath = '/api/volcano-princess/audio'
const audioPrefix = `${audioPath}/`
const projectionHeaders = { 'Cache-Control': 'private, no-cache', 'X-CodeYun-Volcano-Catalog': 'typescript' }
const categories = ['', ...audioCategories] as const
const sortFields = ['path_id', 'name', 'duration'] as const
const sortOrders = ['asc', 'desc'] as const

export function isVolcanoAudioPath(decodedPath: string): boolean {
  if (decodedPath === audioPath) return true
  if (!decodedPath.startsWith(audioPrefix)) return false
  const segment = decodedPath.slice(audioPrefix.length)
  return segment.length > 0 && !segment.includes('/')
}

function select<Choice extends string>(input: string, field: string, choices: readonly Choice[], errors: ValidationError[]): Choice {
  const match = choices.find(choice => choice === input)
  if (match !== undefined) return match
  const pattern = `^(${choices.join('|')})$`
  errors.push({
    type: 'string_pattern_mismatch', loc: ['query', field], msg: `String should match pattern '${pattern}'`, input, ctx: { pattern },
  })
  return choices[0]
}

function integer(input: string, loc: ValidationError['loc'], errors: ValidationError[]): bigint | undefined {
  // FastAPI's integer parser has a separate size error for large decimal inputs.
  if (input.length > 4300) throw new Error('Input requires Python integer validation')
  const token = input.replace(/^\p{White_Space}+|\p{White_Space}+$/gu, '')
  if (/^[+-]?\d(?:_?\d)*(?:\.0+)?$/.test(token)) {
    return BigInt(token.split('.', 1)[0].replaceAll('_', ''))
  }
  errors.push({ type: 'int_parsing', loc, msg: 'Input should be a valid integer, unable to parse string as an integer', input })
}

function safeInteger(value: bigint | undefined) {
  const converted = Number(value)
  if (!Number.isSafeInteger(converted)) throw new Error('Input requires Python integer precision')
  return converted
}

function pagination(input: string, field: 'page' | 'page_size', errors: ValidationError[]): bigint | undefined {
  const loc: ValidationError['loc'] = ['query', field]
  const value = integer(input, loc, errors)
  if (value === undefined) return
  if (value < 1n) {
    errors.push({ type: 'greater_than_equal', loc, msg: 'Input should be greater than or equal to 1', input, ctx: { ge: 1 } })
  } else if (field === 'page_size' && value > 200n) {
    errors.push({ type: 'less_than_equal', loc, msg: 'Input should be less than or equal to 200', input, ctx: { le: 200 } })
  }
  return value
}

function parseQuery(target: string, path: string, errors: ValidationError[]): AudioCatalogQuery | undefined {
  if (path === `${audioPrefix}meta`) return { kind: 'audio_meta' }
  if (path !== audioPath) {
    const value = integer(path.slice(audioPrefix.length), ['path', 'path_id'], errors)
    if (errors.length) return
    return { kind: 'audio_entry', path_id: safeInteger(value) }
  }
  const queryStart = target.indexOf('?')
  const params = new URLSearchParams(queryStart < 0 ? '' : target.slice(queryStart))
  const last = (key: string, fallback: string) => params.getAll(key).at(-1) ?? fallback
  const category = select(last('category', ''), 'category', categories, errors)
  const sort_by = select(last('sort_by', 'path_id'), 'sort_by', sortFields, errors)
  const sort_order = select(last('sort_order', 'asc'), 'sort_order', sortOrders, errors)
  const page = pagination(last('page', '1'), 'page', errors)
  const page_size = pagination(last('page_size', '50'), 'page_size', errors)
  if (errors.length) return
  return {
    kind: 'audio_list', needle: normalizeAudioNeedle(last('q', '')), category, sort_by, sort_order,
    page: safeInteger(page), page_size: safeInteger(page_size),
  }
}

/** Serve audio catalog reads after the caller has checked feature access. A 503 allows gateway replay through FastAPI. */
export function createVolcanoAudioHandler(catalogPath: string) {
  const project = createAudioCatalogReader(catalogPath)
  return (request: IncomingMessage, response: ServerResponse, decodedPath: string, sendJson: SendJson): boolean => {
    if (!isVolcanoAudioPath(decodedPath)) return false
    if (request.method !== 'GET') {
      sendJson(response, 405, { detail: 'Method Not Allowed' }, { Allow: 'GET' })
      return true
    }
    try {
      const errors: ValidationError[] = []
      const query = parseQuery(request.url ?? '', decodedPath, errors)
      if (query) {
        const { status, body } = project(query)
        sendJson(response, status, body, projectionHeaders)
      } else {
        sendJson(response, 422, { detail: errors })
      }
    } catch {
      if (!response.destroyed && !response.headersSent) {
        sendJson(response, 503, { detail: 'Audio catalog unavailable' }, { 'Cache-Control': 'private, no-store' })
      }
    }
    return true
  }
}
