import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isAbsolute } from 'node:path'
import { createPythonFileReader } from '../web/python-file-reader.mts'

export type MusicMediaRoots = { audio: string; score: string }
const mediaRoute = /^\/api\/music-tools\/jobs\/[^/]+\/(audio\/[^/]+|score\/file\/[^/]+|log)$/
export const musicJobMediaType = 'application/vnd.codeyun.music-file+json'

export function isMusicJobMediaRead(path: string, method?: string): boolean {
  return method === 'GET' && mediaRoute.test(path)
}

export function createMusicJobMediaReader(roots: MusicMediaRoots, pythonPort: number, runtimeHeaders: OutgoingHttpHeaders) {
  if (!isAbsolute(roots.audio) || !isAbsolute(roots.score)) throw new Error('Invalid music media roots')
  const read = createPythonFileReader(pythonPort, musicJobMediaType, { ...runtimeHeaders, 'X-CodeYun-Music-Media': 'nodejs' })
  return (request: IncomingMessage, response: ServerResponse, path: string) =>
    read(request, response, path.includes('/score/file/') ? roots.score : roots.audio)
}
