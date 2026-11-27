import { open, realpath } from 'node:fs/promises'
import { type IncomingMessage, type OutgoingHttpHeaders, type ServerResponse } from 'node:http'
import { isAbsolute, relative, resolve, sep } from 'node:path'
import { streamMedia } from './file-stream.mts'

export function isWithinFileRoot(root: string, target: string): boolean {
  const name = relative(root, target)
  return Boolean(name) && !isAbsolute(name) && name !== '..' && !name.startsWith('..' + sep)
}

/** Stream a previously authorized file within its configured root using the Python HTTP metadata. */
export function createPythonFileReader(
  pythonPort: number, mediaType: string, headers: OutgoingHttpHeaders, metadataTimeoutMs = 2_000,
) {
  const upstream = `http://127.0.0.1:${pythonPort}`
  return async (request: IncomingMessage, response: ServerResponse, artifactRoot: string): Promise<boolean> => {
    const raw = request.url ?? ''
    const endpoint = new URL(upstream + raw)
    // Keep unusual Range syntax and path normalization on the original HTTP adapter.
    const range = request.headers.range
    const span = range && /^bytes=([0-9]+)-([0-9]*)$/.exec(range)
    if ((range && !span) || endpoint.pathname !== raw.split('?', 1)[0]) return false
    const metadataHeaders: Record<string, string> = { Accept: mediaType }
    if (request.headers.authorization) metadataHeaders.Authorization = request.headers.authorization
    if (request.headers.cookie) metadataHeaders.Cookie = request.headers.cookie
    const metadata = await fetch(endpoint, {
      headers: metadataHeaders, redirect: 'manual', signal: AbortSignal.timeout(metadataTimeoutMs),
    })
    if (!metadata.ok || metadata.headers.get('content-type') !== mediaType) {
      await metadata.body?.cancel()
      return false
    }
    const file = await metadata.json()
    if (response.destroyed) return true
    if (typeof file.path !== 'string' || !Number.isSafeInteger(file.size) || file.size < 0
      || typeof file.mtime_ns !== 'string' || !/^-?\d+$/.test(file.mtime_ns)
      || typeof file.modified !== 'string' || typeof file.etag !== 'string'
      || typeof file.content_type !== 'string' || typeof file.disposition !== 'string'
      || (file.cache_control != null && typeof file.cache_control !== 'string')) return false
    if (span) {
      const start = BigInt(span[1]!)
      if (start >= file.size || (span[2] && BigInt(span[2]) < start)) return false
    }

    const root = await realpath(artifactRoot)
    const candidate = resolve(root, file.path)
    if (!isWithinFileRoot(root, candidate)) return false
    const filename = await realpath(candidate)
    if (!isWithinFileRoot(root, filename)) return false
    const handle = await open(filename, 'r')
    try {
      const served = await streamMedia(request, response, handle, file.content_type, {
        ...headers, ...(file.disposition ? { 'Content-Disposition': file.disposition } : {}),
        ...(file.cache_control ? { 'Cache-Control': file.cache_control } : {}),
      }, { size: file.size, mtimeNs: BigInt(file.mtime_ns), modified: file.modified, etag: file.etag })
      return served === 'sent'
    } finally {
      await handle.close()
    }
  }
}
