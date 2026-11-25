import { readFile } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'

type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void
type RegistryResult =
  | { status: 200; body: Record<string, unknown> }
  | { status: 404 | 500; body: { detail: string } }

export const musicInstrumentRegistryPath = '/api/music-tools/instrument-registry'
const projectionHeaders = { 'X-CodeYun-Music-Instruments': 'typescript' }
const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })

function isDictionary(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

async function readRegistry(path: string): Promise<RegistryResult> {
  let bytes: Buffer
  try {
    bytes = await readFile(path)
  } catch (error) {
    const { code } = error as NodeJS.ErrnoException
    return code === 'ENOENT' || code === 'ENOTDIR'
      ? { status: 404, body: { detail: '乐器资料表尚未生成' } }
      : { status: 500, body: { detail: '乐器资料表读取失败' } }
  }

  const text = decoder.decode(bytes)
  let payload: unknown
  try {
    payload = JSON.parse(text, (key: string, value: unknown, context?: { source: string }) => {
      if (!key.isWellFormed() || (typeof value === 'string' && !value.isWellFormed())) {
        throw new Error('Registry string requires Python Unicode handling')
      }
      if (typeof value === 'number' && (!Number.isFinite(value)
        || (!Number.isSafeInteger(value) && /^-?\d+$/.test(context?.source ?? '')))) {
        throw new Error('Registry number cannot be represented')
      }
      return value
    })
  } catch (error) {
    // Python's JSON reader also accepts non-finite numeric tokens.
    if (!(error instanceof SyntaxError) || /(?:NaN|Infinity)/.test(text)) throw error
    return { status: 500, body: { detail: '乐器资料表读取失败' } }
  }

  if (!isDictionary(payload) || !Array.isArray(payload.instruments)) {
    return { status: 500, body: { detail: '乐器资料表格式无效' } }
  }
  const { version, generated_at, sources, source_counts, total, instruments } = payload
  if (!Number.isSafeInteger(version) || typeof generated_at !== 'string'
    || !isDictionary(sources) || !Object.values(sources).every(value => typeof value === 'string')
    || !isDictionary(source_counts) || !Object.values(source_counts).every(Number.isSafeInteger)
    || !Number.isSafeInteger(total) || !instruments.every(isDictionary)) {
    throw new Error('Registry requires FastAPI response validation')
  }
  return { status: 200, body: { version, generated_at, sources, source_counts, total, instruments } }
}

/** Serve the public registry read. A 503 replays data that needs Python's JSON or response-model semantics. */
export function createMusicInstrumentRegistryHandler({ path }: { path: string }) {
  async function respond(response: ServerResponse, sendJson: SendJson) {
    try {
      const result = await readRegistry(path)
      if (!response.destroyed) {
        sendJson(response, result.status, result.body, result.status === 200 ? projectionHeaders : undefined)
      }
    } catch {
      if (!response.destroyed && !response.headersSent) {
        sendJson(response, 503, { detail: '乐器资料表暂不可用' })
      }
    }
  }

  return (request: IncomingMessage, response: ServerResponse, decodedPath: string, sendJson: SendJson): boolean => {
    if (decodedPath !== musicInstrumentRegistryPath) return false
    if (request.method !== 'GET') {
      sendJson(response, 405, { detail: 'Method Not Allowed' }, { Allow: 'GET' })
    } else {
      void respond(response, sendJson)
    }
    return true
  }
}
