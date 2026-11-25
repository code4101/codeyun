import { open, realpath, type FileHandle } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { extname, isAbsolute, relative, resolve, sep } from 'node:path'
import { streamMedia } from '../web/file-stream.mts'
import { createTheaterImageIndex } from './catalog.mts'

const prefix = '/api/volcano-princess/theater/images/'
type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void

export function isTheaterImagePath(path: string) {
  return path.startsWith(prefix) && path.length > prefix.length && !path.slice(prefix.length).includes('/')
}

/** Input reaches this handler only after the shared theater policy check. */
export function createTheaterImageHandler(catalog: string, root: string, runtimeHeaders: OutgoingHttpHeaders, sendJson: SendJson) {
  const readIndex = createTheaterImageIndex(catalog)
  const headers = { ...runtimeHeaders, 'Cache-Control': 'private, no-cache' }
  return async (request: IncomingMessage, response: ServerResponse, path: string) => {
    const missing = () => sendJson(response, 404, { detail: '剧院场景图不存在' }, headers)
    const fallback = () => sendJson(response, 503, { detail: 'Theater image unavailable' }, { 'Cache-Control': 'private, no-store' })
    let handle: FileHandle | undefined
    try {
      const entry = readIndex().get(path.slice(prefix.length))
      if (!entry || entry.split('/').includes('..')) return missing()
      const [mediaRoot, target] = await Promise.all([
        realpath(resolve(root, 'media', 'images', 'theater')), realpath(resolve(root, entry)),
      ])
      const child = relative(mediaRoot, target)
      if (!child || isAbsolute(child) || child === '..' || child.startsWith(`..${sep}`)
          || extname(target).toLowerCase() !== '.png') return missing()
      handle = await open(target, 'r')
      const outcome = await streamMedia(request, response, handle, 'image/png', headers)
      if (outcome === 'missing') return missing()
      if (outcome === 'unsupported') return fallback()
    } catch (error) {
      if (response.destroyed || response.headersSent) return
      const code = (error as NodeJS.ErrnoException)?.code
      if (code === 'ENOENT' || code === 'ENOTDIR' || code === 'EISDIR') return missing()
      return fallback()
    } finally {
      await handle?.close().catch(() => {})
    }
  }
}
