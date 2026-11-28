import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isAbsolute } from 'node:path'
import { createPythonFileReader } from '../web/python-file-reader.mts'

export const videoFileMediaType = 'application/vnd.codeyun.video-study-file+json'
const filePath = /^\/api\/video-study\/[^/]+\/(media|keyframes\/[^/]+\/image)$/

export function isVideoFileRead(path: string, method?: string): boolean {
  return method === 'GET' && filePath.test(path)
}

export function createVideoFileReader(root: string, pythonPort: number, headers: OutgoingHttpHeaders) {
  if (!isAbsolute(root)) throw new Error('Invalid video study root')
  const read = createPythonFileReader(pythonPort, videoFileMediaType, { ...headers, 'X-CodeYun-Video-File': 'typescript' })
  return (request: IncomingMessage, response: ServerResponse) => read(request, response, root)
}
