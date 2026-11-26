import { open, realpath } from 'node:fs/promises'
import { type IncomingMessage, type OutgoingHttpHeaders, type ServerResponse } from 'node:http'
import { isAbsolute, relative, resolve, sep } from 'node:path'
import { streamMedia } from '../web/file-stream.mts'

export type MusicMediaRoots = { audio: string; score: string }
const mediaRoute = /^\/api\/music-tools\/jobs\/[^/]+\/(audio\/[^/]+|score\/file\/[^/]+)$/
export const musicJobMediaType = 'application/vnd.codeyun.music-file+json'

export function isMusicJobMediaRead(path: string, method?: string): boolean {
  return method === 'GET' && mediaRoute.test(path)
}

function inside(root: string, target: string): boolean {
  const name = relative(root, target)
  return Boolean(name) && !isAbsolute(name) && name !== '..' && !name.startsWith('..' + sep)
}

/** Python owns job and score selection. Serve the resolved artifact with its original download headers. */
export function createMusicJobMediaReader(roots: MusicMediaRoots, pythonPort: number, runtimeHeaders: OutgoingHttpHeaders) {
  if (!isAbsolute(roots.audio) || !isAbsolute(roots.score)) throw new Error('Invalid music media roots')
  const upstream = `http://127.0.0.1:${pythonPort}`
  return async (request: IncomingMessage, response: ServerResponse, path: string): Promise<boolean> => {
    const raw = request.url ?? ''
    const endpoint = new URL(upstream + raw)
    // Keep unusual Range syntax and path normalization on the original HTTP adapter.
    const range = request.headers.range
    const span = range && /^bytes=([0-9]+)-([0-9]*)$/.exec(range)
    if ((range && !span) || endpoint.pathname !== raw.split('?', 1)[0]) return false
    const metadataHeaders: Record<string, string> = { Accept: musicJobMediaType }
    if (request.headers.authorization) metadataHeaders.Authorization = request.headers.authorization
    if (request.headers.cookie) metadataHeaders.Cookie = request.headers.cookie
    const metadata = await fetch(endpoint, {
      headers: metadataHeaders, redirect: 'manual', signal: AbortSignal.timeout(2_000),
    })
    if (!metadata.ok || metadata.headers.get('content-type') !== musicJobMediaType) {
      await metadata.body?.cancel()
      return false
    }
    const file = await metadata.json()
    if (response.destroyed) return true
    if (typeof file.path !== 'string' || !Number.isSafeInteger(file.size) || file.size < 0
      || typeof file.mtime_ns !== 'string' || !/^-?\d+$/.test(file.mtime_ns)
      || typeof file.modified !== 'string' || typeof file.etag !== 'string'
      || typeof file.content_type !== 'string' || typeof file.disposition !== 'string') return false
    if (span) {
      const start = BigInt(span[1]!)
      if (start >= file.size || (span[2] && BigInt(span[2]) < start)) return false
    }

    const root = await realpath(path.includes('/score/file/') ? roots.score : roots.audio)
    const candidate = resolve(root, file.path)
    if (!inside(root, candidate)) return false
    const filename = await realpath(candidate)
    if (!inside(root, filename)) return false
    const handle = await open(filename, 'r')
    try {
      const served = await streamMedia(request, response, handle, file.content_type, {
        ...runtimeHeaders, 'X-CodeYun-Music-Media': 'nodejs', 'Content-Disposition': file.disposition,
      }, { size: file.size, mtimeNs: BigInt(file.mtime_ns), modified: file.modified, etag: file.etag })
      return served === 'sent'
    } finally {
      await handle.close()
    }
  }
}
