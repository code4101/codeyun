import { open, realpath, type FileHandle } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { extname, isAbsolute, relative, resolve, sep } from 'node:path'
import { streamMedia } from '../web/file-stream.mts'

export const mystiaAssetPrefix = '/api/mystia/asset/'
type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void

export interface MystiaAssetSource {
  root: string
  mediaTypes: Record<string, string>
}

function within(root: string, target: string) {
  const location = relative(root, target)
  return location !== '..' && !location.startsWith(`..${sep}`) && !isAbsolute(location)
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
      const result = await streamMedia(request, response, handle, type, runtimeHeaders)
      if (result === 'missing') return notFound()
      if (result === 'unsupported') return fallback()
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
    if (!path.startsWith(mystiaAssetPrefix)) return false
    if (request.method !== 'GET') sendJson(response, 405, { detail: 'Method Not Allowed' }, { Allow: 'GET' })
    else void streamAsset(request, response, path.slice(mystiaAssetPrefix.length), sendJson)
    return true
  }
}
