import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isAbsolute } from 'node:path'
import { createPythonFileReader } from '../web/python-file-reader.mts'

const ebookResourcePath = /^\/api\/linux-do-books\/[^/]+\/resources\/[^/]+$/
export const ebookResourceMediaType = 'application/vnd.codeyun.ebook-resource-file+json'

export function isEbookResourceRead(path: string, method?: string) {
  return method === 'GET' && ebookResourcePath.test(path)
}

export function createEbookResourceReader(root: string, pythonPort: number, headers: OutgoingHttpHeaders) {
  if (!isAbsolute(root)) throw new Error('Invalid ebook resources root')
  const read = createPythonFileReader(pythonPort, ebookResourceMediaType, {
    ...headers, 'X-CodeYun-Ebook-Resource': 'typescript',
  })
  return (request: IncomingMessage, response: ServerResponse) => read(request, response, root)
}
