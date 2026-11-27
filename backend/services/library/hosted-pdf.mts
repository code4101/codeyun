import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isAbsolute } from 'node:path'
import { createPythonFileReader } from '../web/python-file-reader.mts'

export const hostedPdfMediaType = 'application/vnd.codeyun.pdf-file+json'

export function isHostedPdfRead(path: string, method?: string): boolean {
  return method === 'GET' && /^\/api\/pdf-documents\/\d+\/content$/.test(path)
}

export function createHostedPdfReader(root: string, pythonPort: number, runtimeHeaders: OutgoingHttpHeaders) {
  if (!isAbsolute(root)) throw new Error('Invalid hosted PDF root')
  const read = createPythonFileReader(pythonPort, hostedPdfMediaType, { ...runtimeHeaders, 'X-CodeYun-PDF-Media': 'nodejs' })
  return (request: IncomingMessage, response: ServerResponse) => read(request, response, root)
}
