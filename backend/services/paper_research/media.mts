import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isAbsolute } from 'node:path'
import { createPythonFileReader } from '../web/python-file-reader.mts'

const paperFilePath = /^\/api\/paper-research\/papers\/[^/]+\/(?:pdf|zh|refs\/[^/]+\.pdf|html\/assets\/.+)$/
export const paperFileMediaType = 'application/vnd.codeyun.paper-file+json'

export function isPaperFileRead(path: string, method?: string) {
  return method === 'GET' && paperFilePath.test(path)
}

export function createPaperFileReader(root: string, pythonPort: number, runtimeHeaders: OutgoingHttpHeaders) {
  if (!isAbsolute(root)) throw new Error('Invalid paper file root')
  // Python may encode the display image before returning its metadata on the first read.
  const read = createPythonFileReader(pythonPort, paperFileMediaType, {
    ...runtimeHeaders, 'X-CodeYun-Paper-Media': 'nodejs',
  }, 10_000)
  return (request: IncomingMessage, response: ServerResponse) => read(request, response, root)
}
