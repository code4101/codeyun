import { readFileSync, statSync } from 'node:fs'
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

type RecordData = Record<string, unknown>
export type AudioCatalogQuery =
  | { kind: 'audio_meta' }
  | { kind: 'audio_entry'; path_id: number }
  | { kind: 'audio_list'; needle: string; category: string; sort_by: 'path_id' | 'name' | 'duration';
      sort_order: 'asc' | 'desc'; page: number; page_size: number }
type Query = AudioCatalogQuery | { kind: 'theater' }

const protocol = 1
export const audioCategories = ['music_or_ambience', 'voice_or_effect', 'short_clip'] as const
const audioUrl = '/api/volcano-princess/media/audio/'
const utf8 = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })
const newerCaseMappings = new Set([0x1c89, 0xa7cb, 0xa7cc, 0xa7ce, 0xa7d2, 0xa7d4, 0xa7da, 0xa7dc])

function isRecord(value: unknown): value is RecordData {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function metadata(value: unknown): RecordData {
  if (value === undefined || value === null) return {}
  if (!isRecord(value)) throw new Error('Invalid catalog metadata')
  return value
}

function list(value: unknown): unknown[] {
  if (value === undefined || value === null) return []
  if (!Array.isArray(value)) throw new Error('Invalid catalog array')
  return value
}

function text(value: unknown, fallback = '') {
  if (!value) return fallback
  if (typeof value !== 'string') throw new Error('Invalid catalog text')
  return value
}

function number(value: unknown, integer = false) {
  if (typeof value === 'string' && value && !(integer ? /^[+-]?\d+$/ : /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i).test(value.trim())) {
    throw new Error('Invalid catalog number text')
  }
  if (value != null && !['number', 'string', 'boolean'].includes(typeof value)) throw new Error('Invalid catalog number')
  const result = Number(value || 0)
  if (!Number.isFinite(result) || (integer && !Number.isSafeInteger(result))) throw new Error('Invalid catalog number')
  return result
}

// Python's casefold matches per-code-point upper/lower folding with these exceptions.
function folded(value: string) {
  let result = ''
  for (const character of value) {
    const code = character.codePointAt(0)!
    // Keep the case mappings added after the Python host's Unicode 15.1 unchanged.
    if (code === 0x0131 || newerCaseMappings.has(code) || (code >= 0x10d50 && code <= 0x10d65)
      || (code >= 0x16ea0 && code <= 0x16eb8)) result += character
    else if (code === 0x1e9e) result += 'ss'
    else if ((code >= 0x13a0 && code <= 0x13ff) || (code >= 0xab70 && code <= 0xabbf)) result += character.toUpperCase()
    else result += character.toUpperCase().toLowerCase()
  }
  return result
}

export function normalizeAudioNeedle(value: string) {
  return folded(value.replace(/^[\p{White_Space}\u001c-\u001f]+|[\p{White_Space}\u001c-\u001f]+$/gu, ''))
}

function compareText(left: string, right: string) {
  for (let offset = 0; offset < Math.min(left.length, right.length);) {
    const a = left.codePointAt(offset)!, b = right.codePointAt(offset)!
    if (a !== b) return a - b
    offset += a > 0xffff ? 2 : 1
  }
  return left.length - right.length
}

function serializeAudio(row: RecordData) {
  const id = number(row.path_id, true)
  return {
    id: text(row.id, `resources.assets:${id}`), path_id: id, name: text(row.name, `AudioClip #${id}`),
    category: text(row.category, 'voice_or_effect'), duration_seconds: number(row.duration_seconds),
    channels: number(row.channels, true), frequency_hz: number(row.frequency_hz, true), source_asset: text(row.source_asset),
    media_bytes: number(row.media_bytes, true), media_sha256: text(row.media_sha256), media_url: `${audioUrl}${id}`,
  }
}

function audioProjection(catalog: RecordData) {
  if (!Array.isArray(catalog.entries)) throw new Error('Missing audio entries')
  const entries = catalog.entries.filter(isRecord).map(row => ({
    entry: serializeAudio(row), key: folded(text(row.name)),
    idText: row.path_id === true ? 'True' : String(row.path_id || ''), category: row.category,
  }))
  const byPathId = new Map<number, typeof entries[number]['entry']>()
  for (const { entry } of entries) {
    if (!byPathId.has(entry.path_id)) byPathId.set(entry.path_id, entry)
  }
  const sortedEntries = new Map<string, typeof entries>()
  const { game_root: _gameRoot, asset_path: _assetPath, ...source } = metadata(catalog.source)
  return {
    entries, byPathId, sortedEntries,
    metadata: { app_id: catalog.app_id ?? null, app_name: catalog.app_name ?? null, generated_at: catalog.generated_at ?? null,
      source, summary: metadata(catalog.summary), categories: audioCategories },
    source: { build_id: source.build_id ?? null, engine: source.engine ?? null },
  }
}

function listAudio(audio: ReturnType<typeof audioProjection>, query: Extract<AudioCatalogQuery, { kind: 'audio_list' }>) {
  const { needle, category, sort_by, sort_order, page, page_size } = query
  const sort = `${sort_by}:${sort_order}`
  let order = audio.sortedEntries.get(sort)
  if (!order) {
    const direction = sort_order === 'desc' ? -1 : 1
    order = [...audio.entries].sort((a, b) => {
      const primary = sort_by === 'name' ? compareText(a.key, b.key) :
        sort_by === 'duration' ? a.entry.duration_seconds - b.entry.duration_seconds : 0
      return (primary || a.entry.path_id - b.entry.path_id) * direction
    })
    audio.sortedEntries.set(sort, order)
  }
  const rows = needle || category ? order.filter(row => (!category || row.category === category) &&
    (!needle || row.key.includes(needle) || row.idText.includes(needle))) : order
  const start = (page - 1) * page_size
  return { items: rows.slice(start, start + page_size).map(row => row.entry), page, page_size, total: rows.length,
    total_pages: Math.max(1, Math.ceil(rows.length / page_size)), source: audio.source }
}

function theaterProjection(catalog: RecordData) {
  if (!Array.isArray(catalog.questions) || !Array.isArray(catalog.dramas)) throw new Error('Missing theater entries')
  const { game_root: _gameRoot, ...source } = metadata(catalog.source)
  const images = list(catalog.images).filter(isRecord).filter(row => row.id)
    .map(row => ({ ...row, media_url: `/api/volcano-princess/theater/images/${text(row.id)}` }))
  return { generated_at: catalog.generated_at ?? null, source, summary: metadata(catalog.summary),
    mechanics: metadata(catalog.mechanics), images, line_types: list(catalog.line_types), drama_categories: list(catalog.drama_categories),
    nature_names: list(catalog.nature_names), questions: catalog.questions, dramas: catalog.dramas }
}

// Media extraction updates the catalog on disk. Cache by the file revision, independently of worker source reloads.
function catalogReader<T>(path: string, project: (raw: RecordData) => T, parse: (text: string) => unknown = JSON.parse) {
  let cache: { revision: string; value: T } | undefined
  function revision() {
    const stat = statSync(path, { bigint: true })
    if (!stat.isFile()) throw new Error('Missing catalog file')
    return `${stat.ino}:${stat.size}:${stat.mtimeNs}`
  }
  return () => {
    const before = revision()
    if (cache?.revision === before) return cache.value
    const raw = parse(utf8.decode(readFileSync(path)))
    if (!isRecord(raw) || raw.schema_version !== 1 || revision() !== before) throw new Error('Invalid or changed catalog')
    const value = project(raw)
    cache = { revision: before, value }
    return value
  }
}

/** Read the public theater catalog, refreshing the projection when the source data changes. */
export function createTheaterCatalogReader(path: string): () => unknown {
  return catalogReader(path, theaterProjection, content => JSON.parse(content.replace(/^\uFEFF/, '')))
}

export function createTheaterImageIndex(path: string) {
  return catalogReader(path, catalog => {
    if (!Array.isArray(catalog.questions) || !Array.isArray(catalog.dramas)) throw new Error('Invalid theater catalog')
    const images = new Map<string, string>()
    for (const row of list(catalog.images)) {
      if (!isRecord(row)) continue
      const id = text(row.id)
      if (id && !images.has(id)) images.set(id, text(row.media_path).trim().replaceAll('\\', '/'))
    }
    return images
  }, content => JSON.parse(content.replace(/^\uFEFF/, '')))
}

function parseAudioCatalog(content: string): unknown {
  return JSON.parse(content, (key: string, value: unknown, context?: { source?: string }) => {
    if (typeof value === 'number' && (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value)))) {
      throw new Error('Catalog number requires Python precision')
    }
    if (key === 'path_id' && typeof value === 'number' && !/^-?\d+$/.test(context?.source ?? '')) {
      // Python preserves the decimal representation of float path IDs during text search.
      throw new Error('Catalog path ID requires Python number formatting')
    }
    if (!key.isWellFormed() || (typeof value === 'string' && !value.isWellFormed())) throw new Error('Invalid catalog text')
    return value
  })
}

/** Project audio reads from one catalog revision for both HTTP entry points. */
export function createAudioCatalogReader(path: string) {
  const read = catalogReader(path, audioProjection, parseAudioCatalog)
  return (query: AudioCatalogQuery) => {
    const audio = read()
    if (query.kind === 'audio_meta') return { status: 200, body: audio.metadata }
    if (query.kind === 'audio_list') return { status: 200, body: listAudio(audio, query) }
    const entry = audio.byPathId.get(query.path_id)
    return entry ? { status: 200, body: entry } : { status: 404, body: { detail: '音频不存在' } }
  }
}

function isQuery(value: unknown): value is Query {
  if (!isRecord(value)) return false
  switch (value.kind) {
    case 'audio_meta': case 'theater': return true
    case 'audio_entry': return Number.isSafeInteger(value.path_id)
    case 'audio_list': return typeof value.needle === 'string'
      && typeof value.category === 'string' && (!value.category || audioCategories.some(category => category === value.category))
      && ['path_id', 'name', 'duration'].some(sort => sort === value.sort_by)
      && (value.sort_order === 'asc' || value.sort_order === 'desc')
      && typeof value.page === 'number' && Number.isSafeInteger(value.page) && value.page >= 1
      && typeof value.page_size === 'number' && Number.isSafeInteger(value.page_size) && value.page_size >= 1 && value.page_size <= 200
    default: return false
  }
}

function probe() {
  const fixture = audioProjection({ source: { game_root: 'private', asset_path: 'private', build_id: 'probe' }, entries: [
    { path_id: 3, name: 'Straße', category: 'short_clip' },
    { path_id: 6, name: 'STRASSE', category: 'short_clip' },
    { path_id: 9, name: 'Other', category: 'short_clip' },
  ] })
  const result = listAudio(fixture, { kind: 'audio_list', needle: 'strasse', category: 'short_clip',
    sort_by: 'name', sort_order: 'desc', page: 2, page_size: 1 })
  const theater = theaterProjection({ source: { game_root: 'private' }, images: [{ id: 'stage' }], questions: [], dramas: [] })
  return { protocol, list: result, audioSource: fixture.metadata.source, theaterSource: theater.source, images: theater.images }
}

async function readJson(request: IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = []
  let size = 0
  for await (const buffer of request) {
    size += buffer.length
    if (size > 64 * 1024) throw new Error('Oversized projection request')
    chunks.push(buffer)
  }
  return JSON.parse(Buffer.concat(chunks).toString('utf8'))
}

function send(response: ServerResponse, status: number, data: object) {
  response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' })
  response.end(JSON.stringify(data))
}

function startWorker() {
  const [portText, owner, audioPath, theaterPath] = process.argv.slice(2)
  const port = Number(portText)
  if (!Number.isInteger(port) || port < 0 || port > 65535 || owner !== '--owned' || !audioPath || !theaterPath) {
    throw new Error('Start through the CodeYun catalog service launcher')
  }

  const projectAudio = createAudioCatalogReader(audioPath)
  const readTheater = createTheaterCatalogReader(theaterPath)
  const server = createServer({ requestTimeout: 2_000 }, async (request, response) => {
    try {
      if (request.method === 'GET' && request.url === '/health') return send(response, 200, { service: 'volcano-catalog', protocol })
      if (request.method === 'GET' && request.url === '/probe') return send(response, 200, probe())
      if (request.method !== 'POST' || request.url !== '/catalog') return send(response, 404, { detail: 'Unknown endpoint' })
      const query = await readJson(request).catch(() => null)
      if (!isQuery(query)) return send(response, 400, { detail: 'Invalid catalog query' })
      if (query.kind === 'theater') return send(response, 200, { protocol, status: 200, body: readTheater() })
      return send(response, 200, { protocol, ...projectAudio(query) })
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

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) startWorker()
