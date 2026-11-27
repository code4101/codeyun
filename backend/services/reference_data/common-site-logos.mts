import { open, realpath } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { basename, dirname, isAbsolute, join } from 'node:path'
import { streamMedia } from '../web/file-stream.mts'

export const commonSiteLogoPath = '/api/common-sites/logo'
export const commonSiteLogoMetadataPath = '/api/common-sites/_logo-cache'
const metadataType = 'application/vnd.codeyun.site-logo-cache+json'

/** FastAPI validates the account, URL and cache entry. Node streams the validated cache generation. */
export function createCommonSiteLogoReader(directory: string, pythonPort: number, runtimeHeaders: OutgoingHttpHeaders) {
  if (!isAbsolute(directory)) throw new Error('Invalid common site logo directory')
  const upstream = `http://127.0.0.1:${pythonPort}${commonSiteLogoMetadataPath}`
  return async (request: IncomingMessage, response: ServerResponse): Promise<boolean> => {
    const raw = request.url ?? ''
    if (raw.split('?', 1)[0] !== commonSiteLogoPath) return false
    const query = raw.slice(commonSiteLogoPath.length)
    const endpoint = new URL(upstream + query)
    if (endpoint.search !== query) return false
    const range = request.headers.range
    const span = range && /^bytes=([0-9]+)-([0-9]*)$/.exec(range)
    if (range && !span) return false

    const headers: Record<string, string> = { Accept: metadataType }
    if (request.headers.authorization) headers.Authorization = request.headers.authorization
    if (request.headers.cookie) headers.Cookie = request.headers.cookie
    const metadata = await fetch(endpoint, { headers, redirect: 'manual', signal: AbortSignal.timeout(2000) })
    if (metadata.status !== 200 || metadata.headers.get('content-type') !== metadataType) {
      await metadata.body?.cancel()
      return false
    }
    const file = await metadata.json()
    if (response.destroyed) return true
    if (!file || typeof file.name !== 'string' || !/^[a-f0-9]{64}\.bin$/.test(file.name)
      || !Number.isSafeInteger(file.size) || file.size < 0 || typeof file.mtime_ns !== 'string' || !/^-?\d+$/.test(file.mtime_ns)
      || typeof file.content_type !== 'string' || !/^image\/[a-z0-9.+_-]+$/i.test(file.content_type)
      || typeof file.modified !== 'string' || typeof file.etag !== 'string' || typeof file.cache_control !== 'string') return false
    if (span && (BigInt(span[1]!) >= file.size || (span[2] && BigInt(span[2]) < BigInt(span[1]!)))) return false

    const root = await realpath(directory)
    const path = await realpath(join(root, file.name))
    if (dirname(path) !== root || basename(path) !== file.name) return false
    const handle = await open(path, 'r')
    try {
      return await streamMedia(request, response, handle, file.content_type, {
        ...runtimeHeaders,
        'X-CodeYun-Common-Site-Logo': 'typescript',
        'Cache-Control': file.cache_control,
      }, { size: file.size, mtimeNs: BigInt(file.mtime_ns), modified: file.modified, etag: file.etag }) === 'sent'
    } finally {
      await handle.close()
    }
  }
}
