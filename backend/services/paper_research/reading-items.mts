import { open, realpath } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { basename, isAbsolute, resolve } from 'node:path'
import { isWithinFileRoot } from '../web/python-file-reader.mts'

const readingItemsPath = /^\/api\/paper-research\/papers\/([^/]+)\/(faq|highlights)$/
const formats = {
  faq: { mediaType: 'application/vnd.codeyun.paper-faq+json', header: 'X-CodeYun-Paper-Faq' },
  highlights: { mediaType: 'application/vnd.codeyun.paper-highlights+json', header: 'X-CodeYun-Paper-Highlights' },
} as const
const maxBytes = 8 * 1024 * 1024
const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })

export function paperReadingItemsRoute(path: string, method?: string) {
  const match = method === 'GET' ? readingItemsPath.exec(path) : null
  if (!match) return null
  const kind = match[2] as keyof typeof formats
  return { ...formats[kind], kind, key: match[1]! }
}

async function readItems(root: string, filename: string): Promise<unknown[] | null> {
  const resolved = await realpath(filename).catch((error: NodeJS.ErrnoException) => {
    if (error.code === 'ENOENT') return null
    throw error
  })
  if (!resolved) return []
  if (resolved !== filename || !isWithinFileRoot(root, resolved)) return null
  const file = await open(resolved, 'r')
  try {
    const stat = await file.stat()
    if (!stat.isFile() || stat.size > maxBytes) return null
    const bytes = await file.readFile()
    if (bytes.length > maxBytes) return null
    const snapshot = JSON.parse(decoder.decode(bytes), (_key, value: unknown) => {
      if (typeof value === 'number' && (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value)))) {
        throw new Error('Paper reading snapshot requires Python number precision')
      }
      return value
    })
    return Array.isArray(snapshot?.items) ? snapshot.items : null
  } finally {
    await file.close()
  }
}

type SendJson = (response: ServerResponse, status: number, body: unknown, headers: OutgoingHttpHeaders) => void

/** Read atomically replaced data after Python authorizes the exact paper and account. */
export function createPaperReadingItemsReader(dataRoot: string, pythonPort: number) {
  if (!isAbsolute(dataRoot)) throw new Error('Invalid paper data directory')
  const upstream = `http://127.0.0.1:${pythonPort}`
  return async (request: IncomingMessage, response: ServerResponse,
    route: NonNullable<ReturnType<typeof paperReadingItemsRoute>>, send: SendJson) => {
    const raw = request.url ?? ''
    if (!raw.startsWith('/api/')) return false
    const endpoint = new URL(upstream + raw)
    if (endpoint.pathname !== raw.split('?', 1)[0]) return false
    const headers: Record<string, string> = { Accept: route.mediaType }
    if (request.headers.authorization) headers.Authorization = request.headers.authorization
    if (request.headers.cookie) headers.Cookie = request.headers.cookie
    const metadata = await fetch(endpoint, {
      headers, redirect: 'manual', signal: AbortSignal.timeout(2_000),
    })
    if (!metadata.ok || metadata.headers.get('content-type') !== route.mediaType) {
      await metadata.body?.cancel()
      return false
    }
    const access = await metadata.json()
    if (response.destroyed) return true
    if (typeof access?.editable !== 'boolean' || typeof access.path !== 'string'
      || isAbsolute(access.path)) return false
    if (route.kind === 'faq' && basename(access.path) !== 'paper_faq.json') return false
    if (route.kind === 'highlights') {
      const [directory, paper, accountFile, ...rest] = access.path.split('/')
      if (directory !== 'paper-highlights' || paper !== route.key || !accountFile?.endsWith('.json')
        || accountFile.includes('\\') || rest.length || !access.editable) return false
    }
    const root = await realpath(dataRoot)
    const filename = resolve(root, access.path)
    if (!isWithinFileRoot(root, filename)) return false
    const items = await readItems(root, filename)
    if (!items) return false
    if (!response.destroyed) send(response, 200, { items, editable: access.editable }, {
      [route.header]: 'typescript',
      ...(route.kind === 'highlights' ? { 'Cache-Control': 'private, no-store' } : {}),
    })
    return true
  }
}
