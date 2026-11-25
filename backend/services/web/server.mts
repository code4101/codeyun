import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { createServer, type IncomingMessage, type OutgoingHttpHeaders, type ServerResponse } from 'node:http'
import { unescape as decodePath } from 'node:querystring'
import { createMystiaCatalogHandler } from '../mystia/http.mts'
import { createMystiaAssetHandler, type MystiaAssetSource } from '../mystia/assets.mts'
import { createTheaterCatalogReader } from '../volcano_princess/catalog.mts'
import { createVolcanoAudioHandler, isVolcanoAudioPath } from '../volcano_princess/http.mts'
import { createExchangeRatesHandler } from '../reference_data/http.mts'
import { createMusicInstrumentRegistryHandler } from '../music_tools/http.mts'
import { readOpenScoreCatalog } from '../music_tools/open_scores.mts'
import { createFeatureAccessCheck } from './feature-access.mts'

const guidePath = '/api/guigubahuang/guide'
const theaterPath = '/api/volcano-princess/theater'
const port = Number(process.argv[2])
if (!Number.isInteger(port) || port < 0 || port > 65535) {
  throw new Error('Usage: node backend/services/web/server.mts <port from 0 to 65535>')
}

// Load the same snapshot as the existing guide API before announcing readiness.
const guideBytes = readFileSync(new URL('../../core/guigubahuang/guide.json', import.meta.url))
const guide = JSON.parse(guideBytes.toString('utf8'))
const publicCatalogs = new Map<string, unknown>([
  [guidePath, guide],
  ['/api/music-tools/open-scores', readOpenScoreCatalog()],
])
const manifest = readFileSync(new URL('./release-files.json', import.meta.url))
const releaseRoot = new URL('../../../', import.meta.url)
const fileHash = (bytes: Buffer) => createHash('sha256').update(bytes).digest()
const digest = createHash('sha256').update(fileHash(manifest))
for (const file of JSON.parse(manifest.toString('utf8')) as string[]) {
  digest.update(fileHash(readFileSync(new URL(file, releaseRoot))))
}
const revision = digest.digest('hex')
const runtimeHeaders = { 'X-CodeYun-Web-Runtime': 'nodejs', 'X-CodeYun-Web-Revision': revision }
const policy: { origins?: string[]; originRegex?: string } = JSON.parse(process.env.CODEYUN_WEB_CORS || '{}')
const allowedOrigins = new Set(policy.origins || [])
const originPattern = policy.originRegex ? new RegExp(`^(?:${policy.originRegex})$`) : null
const corsMethods = ['DELETE', 'GET', 'HEAD', 'OPTIONS', 'PATCH', 'POST', 'PUT']
const mystiaConfig: { path: string; version: number; assets?: MystiaAssetSource } | null =
  JSON.parse(process.env.CODEYUN_WEB_MYSTIA || 'null')
const mystia = mystiaConfig && createMystiaCatalogHandler(mystiaConfig)
const mystiaAssets = mystiaConfig?.assets && createMystiaAssetHandler(mystiaConfig.assets, runtimeHeaders)
const exchange = process.env.CODEYUN_WEB_EXCHANGE
  ? createExchangeRatesHandler(JSON.parse(process.env.CODEYUN_WEB_EXCHANGE))
  : null
const musicInstruments = process.env.CODEYUN_WEB_MUSIC_INSTRUMENTS
  ? createMusicInstrumentRegistryHandler(JSON.parse(process.env.CODEYUN_WEB_MUSIC_INSTRUMENTS))
  : null
type CatalogConfig = { path: string; decisionPort: number }
type ProtectedCatalog = {
  authorize: ReturnType<typeof createFeatureAccessCheck>
  respond: (request: IncomingMessage, response: ServerResponse, path: string) => void
}

function applyCors(request: IncomingMessage, response: ServerResponse) {
  const origin = request.headers.origin
  if (!origin) return false
  const valid = allowedOrigins.has(origin) || originPattern?.test(origin)
  response.setHeader('Access-Control-Allow-Credentials', 'true')
  if (valid) {
    response.setHeader('Access-Control-Allow-Origin', origin)
    response.setHeader('Vary', 'Origin')
  }
  const method = request.headers['access-control-request-method']
  if (request.method !== 'OPTIONS' || typeof method !== 'string') return false
  response.setHeader('Vary', 'Origin')
  response.setHeader('Access-Control-Allow-Methods', corsMethods.join(', '))
  response.setHeader('Access-Control-Max-Age', '600')
  const requestedHeaders = request.headers['access-control-request-headers']
  if (typeof requestedHeaders === 'string') response.setHeader('Access-Control-Allow-Headers', requestedHeaders)
  const failures = [!valid && 'origin', !corsMethods.includes(method) && 'method',
    request.headers['access-control-request-private-network'] !== undefined && 'private-network'].filter(Boolean)
  const text = failures.length ? `Disallowed CORS ${failures.join(', ')}` : 'OK'
  response.writeHead(failures.length ? 400 : 200, { ...runtimeHeaders, 'Content-Type': 'text/plain; charset=utf-8', 'Content-Length': Buffer.byteLength(text) })
  response.end(text)
  return true
}

function sendJson(response: ServerResponse, status: number, body: unknown, headers: OutgoingHttpHeaders = {}) {
  const json = JSON.stringify(body)
  response.writeHead(status, { ...runtimeHeaders, 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(json), ...headers })
  response.end(json)
}

async function sendProtectedCatalog(request: IncomingMessage, response: ServerResponse, path: string, service: ProtectedCatalog) {
  response.setHeader('Vary', ['Authorization', response.getHeader('Vary')].filter(Boolean).join(', '))
  try {
    const decision = await service.authorize(request)
    if (response.destroyed) return
    if (!decision.allowed) {
      const headers: OutgoingHttpHeaders = { 'Cache-Control': 'private, no-store' }
      if (decision.challenge) headers['WWW-Authenticate'] = decision.challenge
      return sendJson(response, decision.status, decision.body, headers)
    }
    service.respond(request, response, path)
  } catch {
    if (!response.destroyed && !response.headersSent) {
      sendJson(response, 503, { detail: 'Catalog unavailable' }, { 'Cache-Control': 'private, no-store' })
    }
  }
}

function createTheaterRoute(config: CatalogConfig): ProtectedCatalog {
  const read = createTheaterCatalogReader(config.path)
  return {
    authorize: createFeatureAccessCheck(`${theaterPath}/access`, config.decisionPort),
    respond: (_request, response) => sendJson(response, 200, read(), {
      'Cache-Control': 'private, no-cache', 'X-CodeYun-Volcano-Catalog': 'typescript',
    }),
  }
}

function createAudioRoute(config: CatalogConfig): ProtectedCatalog {
  const handle = createVolcanoAudioHandler(config.path)
  return {
    authorize: createFeatureAccessCheck('/api/volcano-princess/access/audio', config.decisionPort),
    respond: (request, response, path) => handle(request, response, path, sendJson),
  }
}

const theaterConfig: CatalogConfig | null = JSON.parse(process.env.CODEYUN_WEB_THEATER || 'null')
const audioConfig: CatalogConfig | null = JSON.parse(process.env.CODEYUN_WEB_AUDIO || 'null')
const theater = theaterConfig && createTheaterRoute(theaterConfig)
const audio = audioConfig && createAudioRoute(audioConfig)

const server = createServer((request, response) => {
  if (applyCors(request, response)) return
  const target = request.url ?? ''
  const rawPath = target.split('?', 1)[0]
  const path = decodePath(rawPath)
  if (mystiaAssets?.(request, response, path, sendJson)) return
  if (mystia?.(request, response, path, sendJson)) return
  if (exchange?.(request, response, path, sendJson)) return
  if (musicInstruments?.(request, response, path, sendJson)) return

  if (path === `${guidePath}/`) {
    response.writeHead(307, { ...runtimeHeaders, Location: `${guidePath}${target.slice(rawPath.length)}` })
    response.end()
    return
  }
  const protectedCatalog = path === theaterPath ? theater : audio && isVolcanoAudioPath(path) ? audio : null
  if (!publicCatalogs.has(path) && path !== '/health' && !protectedCatalog) {
    return sendJson(response, 404, { detail: 'Not Found' })
  }
  if (request.method !== 'GET') {
    return sendJson(response, 405, { detail: 'Method Not Allowed' }, { Allow: 'GET' })
  }
  if (path === '/health') {
    return sendJson(response, 200, { service: 'codeyun-web', status: 'ok' })
  }
  if (protectedCatalog) {
    void sendProtectedCatalog(request, response, path, protectedCatalog)
    return
  }
  return sendJson(response, 200, publicCatalogs.get(path))
})

server.listen(port, '127.0.0.1', () => {
  const address = server.address()
  if (address && typeof address === 'object') console.log(JSON.stringify({ port: address.port }))
})

if (process.argv[3] === '--owned') {
  process.stdin.once('end', () => server.close())
  process.stdin.resume()
}

process.on('SIGINT', () => server.close())
process.on('SIGTERM', () => server.close())
