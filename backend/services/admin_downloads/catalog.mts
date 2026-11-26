import { lstat, readFile, readdir } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isAbsolute, join } from 'node:path'
import { createFeatureAccessCheck } from '../web/feature-access.mts'

const catalogPath = '/api/admin-downloads/catalog'
const metadataPath = /^\/api\/admin-downloads\/([a-zA-Z0-9][a-zA-Z0-9_-]{0,99})\/metadata$/
const bundleName = /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}$/
const policyMediaType = 'application/vnd.codeyun.admin-download-access+json'
const privateHeaders = { 'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer' }
const handlerHeader = { 'X-CodeYun-Admin-Downloads': 'typescript' }
const nativeHeaders = { ...privateHeaders, ...handlerHeader }
const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })
type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void
type Manifest = Record<string, unknown>

export function isAdminDownloadRead(path: string, method?: string) {
  return method === 'GET' && (path === catalogPath || metadataPath.test(path))
}

function errorCode(error: unknown) {
  return error instanceof Error && 'code' in error ? error.code : undefined
}

async function readManifest(root: string, id: string): Promise<Manifest> {
  const directory = join(root, id)
  const path = join(directory, 'manifest.json')
  // Catalog publication is atomic. A layout other than the published directory
  // format is handled by the original service, including operator repairs.
  if (!(await lstat(directory)).isDirectory() || !(await lstat(path)).isFile()) throw new TypeError('Invalid download bundle layout')
  const value = JSON.parse(decoder.decode(await readFile(path)), (_key, value: unknown) => {
    if (typeof value === 'number' && (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value)))) {
      throw new RangeError('Download manifest requires lossless Python JSON')
    }
    return value
  })
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new TypeError('Invalid download manifest')
  return value
}

async function listSoftware(root: string) {
  const directories = await readdir(root, { withFileTypes: true }).catch(error => {
    if (errorCode(error) === 'ENOENT') return []
    throw error
  })
  const items: { value: Manifest; createdAt: string; id: string }[] = []
  for (const directory of directories) {
    if (!directory.isDirectory() || !bundleName.test(directory.name)) continue
    let value: Manifest
    try { value = await readManifest(root, directory.name) }
    catch (error) {
      if (error instanceof SyntaxError || ['ENOENT', 'ENOTDIR'].includes(String(errorCode(error)))) continue
      throw error
    }
    if (value.category !== 'software') continue
    const { id, created_at: createdAt = '' } = value
    if (typeof id !== 'string' || !bundleName.test(id) || typeof createdAt !== 'string' || /[^\x00-\x7f]/.test(createdAt)) {
      throw new TypeError('Invalid download manifest ordering keys')
    }
    items.push({ value, createdAt, id })
  }
  const descending = (a: string, b: string) => a === b ? 0 : a > b ? -1 : 1
  return { items: items.sort((a, b) => descending(a.createdAt, b.createdAt) || descending(a.id, b.id)).map(item => item.value) }
}

/** Python retains the account check and publishes the manifests. Node serves only their GET views. */
export function createAdminDownloadHandler(root: string, pythonPort: number) {
  if (!isAbsolute(root)) throw new Error('The admin downloads root must be absolute')
  const authorize = createFeatureAccessCheck(catalogPath, pythonPort, { accept: policyMediaType, cookie: true })
  return async (request: IncomingMessage, response: ServerResponse, path: string, sendJson: SendJson) => {
    const decision = await authorize(request)
    if (response.destroyed) return
    if (!decision.allowed) {
      sendJson(response, decision.status, decision.body, {
        ...handlerHeader, ...(decision.challenge ? { 'WWW-Authenticate': decision.challenge } : {}),
      })
      return
    }
    if (path === catalogPath) {
      const payload = await listSoftware(root)
      if (!response.destroyed) sendJson(response, 200, payload, nativeHeaders)
      return
    }
    const id = metadataPath.exec(path)?.[1]
    if (!id) throw new TypeError('Unrecognized admin download path')
    try {
      const payload = await readManifest(root, id)
      if (!response.destroyed) sendJson(response, 200, payload, nativeHeaders)
    } catch (error) {
      if (!(error instanceof SyntaxError) && errorCode(error) !== 'ENOENT') throw error
      if (!response.destroyed) sendJson(response, 404, { detail: '下载资源不存在' }, handlerHeader)
    }
  }
}
