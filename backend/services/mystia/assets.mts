import { createHash, randomBytes } from 'node:crypto'
import { open, realpath, type FileHandle } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { extname, isAbsolute, relative, resolve, sep } from 'node:path'
import { Readable } from 'node:stream'
import { pipeline } from 'node:stream/promises'

const assetPrefix = '/api/mystia/asset/'
type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void

export interface MystiaAssetSource {
  root: string
  mediaTypes: Record<string, string>
}

function within(root: string, target: string) {
  const location = relative(root, target)
  return location !== '..' && !location.startsWith(`..${sep}`) && !isAbsolute(location)
}

type ByteRange = { start: number; end: number }

function byteRanges(value: string, size: number): ByteRange[] | 'unsatisfiable' | 'fallback' {
  const request = /^\s*bytes\s*=(.*)$/i.exec(value)
  if (!request) return 'fallback'
  const length = BigInt(size)
  const ranges: ByteRange[] = []
  for (const part of request[1]!.split(',')) {
    const match = /^\s*(\d*)\s*-\s*(\d*)\s*$/.exec(part)
    if (!match || (!match[1] && !match[2])) return 'fallback'
    const start = match[1] ? BigInt(match[1]) : length - BigInt(match[2]!)
    if (start < 0n || start >= length) return 'unsatisfiable'
    const end = match[1] && match[2] ? BigInt(match[2]) : length - 1n
    if (end < start) return 'fallback'
    ranges.push({ start: Number(start), end: Number(end < length ? end : length - 1n) })
  }
  const merged: ByteRange[] = []
  for (const range of ranges.sort((first, second) => first.start - second.start)) {
    const previous = merged.at(-1)
    if (previous && range.start <= previous.end + 1) previous.end = Math.max(previous.end, range.end)
    else merged.push(range)
  }
  return merged
}

function multipartFile(handle: FileHandle, ranges: ByteRange[], size: number, type: string) {
  const boundary = randomBytes(13).toString('hex')
  const lineEnd = Buffer.from('\r\n')
  const ending = Buffer.from(`--${boundary}--\r\n`)
  const sections = ranges.map(range => ({
    range,
    prefix: Buffer.from(`--${boundary}\r\nContent-Type: ${type}\r\nContent-Range: bytes ${range.start}-${range.end}/${size}\r\n\r\n`),
  }))
  const length = sections.reduce((total, { prefix, range }) =>
    total + prefix.length + range.end - range.start + 1 + lineEnd.length, ending.length)
  async function* chunks() {
    for (const { range, prefix } of sections) {
      yield prefix
      yield* handle.createReadStream({ autoClose: false, ...range })
      yield lineEnd
    }
    yield ending
  }
  return { boundary, length, stream: Readable.from(chunks()) }
}

function validators(mtimeNs: bigint, size: number) {
  const ticksPerSecond = 1_000_000_000n
  const mtime = Number(mtimeNs / ticksPerSecond) + Number(mtimeNs % ticksPerSecond) / Number(ticksPerSecond)
  const rounded = Number.isInteger(mtime) ? `${mtime}.0` : String(mtime)
  return {
    modified: new Date(Math.floor(mtime) * 1_000).toUTCString(),
    etag: `"${createHash('md5').update(`${rounded}-${size}`).digest('hex')}"`,
  }
}

function isMissing(error: unknown) {
  const code = (error as NodeJS.ErrnoException)?.code
  return code === 'ENOENT' || code === 'ENOTDIR' || code === 'EISDIR'
}

/** Stream catalog media through a validated file descriptor, including byte ranges.
 * Keep FastAPI's interpretation of unsupported content types and range syntax. */
export function createMystiaAssetHandler(source: MystiaAssetSource, runtimeHeaders: OutgoingHttpHeaders) {
  const configuredRoot = resolve(source.root)

  async function streamAsset(request: IncomingMessage, response: ServerResponse, name: string, sendJson: SendJson) {
    const notFound = () => sendJson(response, 404, { detail: `素材不存在：${name}` })
    const forbidden = () => sendJson(response, 400, { detail: '非法素材路径' })
    const fallback = () => sendJson(response, 503, { detail: 'Asset requires the original endpoint' })
    let handle: FileHandle | undefined
    try {
      const root = await realpath(configuredRoot)
      const candidate = resolve(root, name)
      if (!within(root, candidate)) return forbidden()
      const actual = await realpath(candidate)
      if (!within(root, actual)) return forbidden()
      if (root === actual) return notFound()
      const type = source.mediaTypes[extname(actual).toLowerCase()]
      if (!type) return fallback()
      handle = await open(actual, 'r')
      const stat = await handle.stat({ bigint: true })
      if (!stat.isFile()) return notFound()
      if (response.destroyed) return
      const size = Number(stat.size)
      if (!Number.isSafeInteger(size)) return fallback()
      const { modified, etag } = validators(stat.mtimeNs, size)
      const ifRange = request.headers['if-range']
      const useRange = request.headers.range && (!ifRange || ifRange === etag || ifRange === modified)
      const ranges = useRange ? byteRanges(request.headers.range!, size) : []
      if (ranges === 'fallback') return fallback()
      if (ranges === 'unsatisfiable') {
        response.writeHead(416, { ...runtimeHeaders, 'Content-Range': `*/${size}`,
          'Content-Type': 'text/plain; charset=utf-8', 'Content-Length': 0 })
        response.end()
        return
      }
      const range = ranges[0]
      const headers: OutgoingHttpHeaders = {
        ...runtimeHeaders, 'Content-Type': type, 'Accept-Ranges': 'bytes', 'Last-Modified': modified, ETag: etag,
        'Content-Length': range ? range.end - range.start + 1 : size,
      }
      if (range && ranges.length > 1) {
        const multipart = multipartFile(handle, ranges, size, type)
        response.writeHead(206, {
          ...headers, 'Content-Type': `multipart/byteranges; boundary=${multipart.boundary}`,
          'Content-Length': multipart.length,
        })
        await pipeline(multipart.stream, response)
        return
      }
      if (range) headers['Content-Range'] = `bytes ${range.start}-${range.end}/${size}`
      response.writeHead(range ? 206 : 200, headers)
      if (size === 0) response.end()
      else await pipeline(handle.createReadStream({ autoClose: false, ...(range ?? { start: 0, end: size - 1 }) }), response)
    } catch (error) {
      if (!response.destroyed && !response.headersSent) {
        if (isMissing(error)) notFound()
        else fallback()
      }
    } finally {
      await handle?.close().catch(() => {})
    }
  }

  return (request: IncomingMessage, response: ServerResponse, path: string, sendJson: SendJson) => {
    if (!path.startsWith(assetPrefix)) return false
    if (request.method !== 'GET') sendJson(response, 405, { detail: 'Method Not Allowed' }, { Allow: 'GET' })
    else void streamAsset(request, response, path.slice(assetPrefix.length), sendJson)
    return true
  }
}
