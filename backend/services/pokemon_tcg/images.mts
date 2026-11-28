import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isAbsolute } from 'node:path'
import { createPythonFileReader } from '../web/python-file-reader.mts'

export const tcgImagePrefix = '/api/pokemon-tcg/images/'
export const tcgImageMediaType = 'application/vnd.codeyun.tcg-image-file+json'

export function createTcgImageReader(root: string, pythonPort: number, headers: OutgoingHttpHeaders) {
  if (!isAbsolute(root)) throw new Error('Invalid Pokémon TCG image root')
  const read = createPythonFileReader(pythonPort, tcgImageMediaType, {
    ...headers, 'X-CodeYun-Tcg-Image': 'typescript',
  })
  return (request: IncomingMessage, response: ServerResponse) => read(request, response, root)
}
