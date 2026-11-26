import { readFileSync } from 'node:fs'
import { open, readFile, readdir, stat } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isAbsolute, join } from 'node:path'
import { createFeatureAccessCheck } from '../web/feature-access.mts'
import { streamMedia } from '../web/file-stream.mts'

const route = '/api/admin/author-resume'
const latexRoute = `${route}/latex`
const imagePath = /^\/api\/admin\/author-resume\/images\/([0-9a-f]{64}\.(jpeg|png|webp|gif))$/
const pagePath = /^\/api\/admin\/author-resume\/latex\/([a-z0-9]+)\/pages\/(0|-?[1-9][0-9]{0,15})$/
const sourcePath = /^\/api\/admin\/author-resume\/latex\/([a-z0-9]+)\/source$/
const archivePage = process.platform === 'win32' ? /^page-([0-9]+)\.[pP][nN][gG]$/ : /^page-([0-9]+)\.png$/
const versions = JSON.parse(readFileSync(new URL('../../core/resources/author_resume_latex.json', import.meta.url), 'utf8')) as Record<string, string>
const nativeHeader = { 'X-CodeYun-Author-Resume': 'typescript' }
const utf8 = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })

export interface ResumeReaderConfig {
  document: string
  seed: string
  latex: string
  images: string
}
type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void

export function isAuthorResumeRead(path: string, method?: string) {
  return method === 'GET' && (path === route || path === latexRoute || imagePath.test(path)
    || pagePath.test(path) || sourcePath.test(path))
}

function errorCode(error: unknown) {
  return error instanceof Error && 'code' in error ? error.code : undefined
}

function isAbsent(error: unknown) {
  return ['ENOENT', 'ENOTDIR'].includes(String(errorCode(error)))
}

async function readResume({ document, seed }: ResumeReaderConfig) {
  const bytes = await readFile(document).catch(error => {
    if (errorCode(error) === 'ENOENT') return readFile(join(seed, 'resume.json'))
    throw error
  })
  const payload = JSON.parse(utf8.decode(bytes), (_key, value: unknown) => {
    if (typeof value === 'number' && (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value)))) {
      throw new RangeError('Resume requires lossless JSON')
    }
    return value
  })
  for (const lane of ['experiences', 'thoughts']) {
    if (!Array.isArray(payload?.[lane])) throw new TypeError('Invalid resume lanes')
    for (const entry of payload[lane]) {
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)
        || (entry.endDate != null && typeof entry.endDate !== 'string')) throw new TypeError('Invalid resume entry')
      if (!entry.endDate) {
        if (typeof entry.startDate !== 'string') throw new TypeError('Invalid resume date')
        entry.endDate = entry.startDate
      }
    }
  }
  payload.portrait = `data:image/jpeg;base64,${(await readFile(join(seed, 'portrait.jpg'))).toString('base64')}`
  return payload
}

async function listLatex(root: string) {
  return Promise.all(Object.entries(versions).map(async ([id, title]) => {
    const folder = join(root, id)
    const files = await readdir(folder).catch(error => {
      if (isAbsent(error)) return []
      throw error
    })
    const pages = files.flatMap(file => {
      const match = archivePage.exec(file)
      if (!match) return []
      const page = Number(match[1])
      if (!Number.isSafeInteger(page)) throw new RangeError('Archive page needs lossless JSON')
      return [page]
    }).sort((a, b) => a - b)
    const template = await stat(join(folder, 'template.tex')).catch(error => {
      if (isAbsent(error)) return null
      throw error
    })
    return { id, title, pages, sourceName: template?.isFile() ? 'template.tex' : null }
  }))
}

function privateHeaders(response: ServerResponse) {
  return { ...nativeHeader, 'Cache-Control': 'private, no-store',
    Vary: ['Authorization', response.getHeader('Vary')].filter(Boolean).join(', ') }
}

function notFound(response: ServerResponse, sendJson: SendJson) {
  sendJson(response, 404, { detail: 'Not Found' }, nativeHeader)
  return true
}

async function streamImage(filename: string, type: string, request: IncomingMessage, response: ServerResponse,
  headers: OutgoingHttpHeaders, sendJson: SendJson) {
  const handle = await open(filename, 'r').catch(error => {
    if (isAbsent(error)) return null
    throw error
  })
  if (!handle) return notFound(response, sendJson)
  try {
    const range = request.headers.range
    if (range) {
      // Keep Python's exact response for multipart, suffix and failed range validation.
      const file = await handle.stat({ bigint: true })
      if (!file.isFile()) return notFound(response, sendJson)
      const match = /^bytes=([0-9]+)-([0-9]*)$/.exec(range)
      if (!match) return false
      const start = BigInt(match[1]!)
      if (start >= file.size || (match[2] && BigInt(match[2]) < start)) return false
    }
    const result = await streamMedia(request, response, handle, type, headers)
    return result === 'sent' || (result === 'missing' && notFound(response, sendJson))
  } finally {
    await handle.close()
  }
}

/** Read authorized snapshots. Python owns edits, image verification and the live account decision. */
export function createAuthorResumeReader(config: ResumeReaderConfig, pythonPort: number, runtimeHeaders: OutgoingHttpHeaders) {
  if (![config.document, config.seed, config.latex, config.images].every(path => typeof path === 'string' && isAbsolute(path))) {
    throw new Error('The author resume files must use absolute paths')
  }
  const authorize = createFeatureAccessCheck(`${route}/access`, pythonPort, { denyBadRequest: true })
  return async (request: IncomingMessage, response: ServerResponse, path: string, sendJson: SendJson) => {
    const decision = await authorize(request)
    if (response.destroyed) return true
    if (!decision.allowed) {
      sendJson(response, decision.status, decision.body, {
        ...nativeHeader, ...(decision.challenge ? { 'WWW-Authenticate': decision.challenge } : {}),
      })
      return true
    }

    const headers = privateHeaders(response)
    if (path === route || path === latexRoute) {
      const payload = path === route ? await readResume(config) : await listLatex(config.latex)
      if (!response.destroyed) sendJson(response, 200, payload, headers)
      return true
    }
    const image = imagePath.exec(path)
    if (image) return streamImage(join(config.images, image[1]!), `image/${image[2]}`, request, response,
      { ...runtimeHeaders, ...headers, 'X-Content-Type-Options': 'nosniff' }, sendJson)

    const page = pagePath.exec(path)
    if (page) {
      const sizes = new URL(request.url ?? '', 'http://127.0.0.1').searchParams.getAll('size')
      const size = sizes.at(-1) ?? 'original'
      if ((size !== 'original' && size !== 'preview') || !Number.isSafeInteger(Number(page[2]))) return false
      if (!Object.hasOwn(versions, page[1]!)) return notFound(response, sendJson)
      const preview = size === 'preview'
      const filename = join(config.latex, page[1]!, `page-${page[2]}.${preview ? 'preview.webp' : 'png'}`)
      return streamImage(filename, preview ? 'image/webp' : 'image/png', request, response, { ...runtimeHeaders, ...headers }, sendJson)
    }
    const source = sourcePath.exec(path)
    if (!source) return false
    if (!Object.hasOwn(versions, source[1]!)) return notFound(response, sendJson)
    const filename = join(config.latex, source[1]!, 'template.tex')
    const file = await stat(filename).catch(error => {
      if (isAbsent(error)) return null
      throw error
    })
    if (!file?.isFile()) return notFound(response, sendJson)
    const text = utf8.decode(await readFile(filename)).replace(/\r\n?/g, '\n')
    if (!response.destroyed) {
      response.writeHead(200, { ...runtimeHeaders, ...headers, 'X-Content-Type-Options': 'nosniff',
        'Content-Type': 'text/plain; charset=utf-8', 'Content-Length': Buffer.byteLength(text) })
      response.end(text)
    }
    return true
  }
}
