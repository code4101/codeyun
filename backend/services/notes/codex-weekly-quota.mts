import { open } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isAbsolute } from 'node:path'
import { createFeatureAccessCheck } from '../web/feature-access.mts'

export const codexWeeklyQuotaPath = '/api/notes/codex-weekly-quota'
export const codexWeeklyQuotaAccessType = 'application/vnd.codeyun.codex-weekly-quota-access+json'
const maxHistoryBytes = 8 * 1024 * 1024
const isoDay = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/
const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })

async function readHistory(path: string) {
  const file = await open(path, 'r').catch((error: NodeJS.ErrnoException) => {
    if (error.code === 'ENOENT') return null
    throw error
  })
  if (!file) return []
  try {
    const stat = await file.stat()
    if (!stat.isFile() || stat.size > maxHistoryBytes) return null
    const payload: { version?: unknown; snapshots?: unknown } = JSON.parse(decoder.decode(await file.readFile()))
    if (payload?.version !== 2 || !Array.isArray(payload.snapshots)) return null
    const snapshots: Array<Record<string, unknown> & { date: string }> = []
    for (const row of payload.snapshots) {
      if (row === null || typeof row !== 'object' || Array.isArray(row)) continue
      if (row.date === undefined || row.date === null || row.date === '' || row.date === false || row.date === 0) continue
      if (typeof row.date !== 'string' || !isoDay.test(row.date) || row.date.length !== 10) return null
      // Unknown nested data or precision-sensitive legacy numbers stay with Python.
      if (Object.values(row).some(value => value !== null && typeof value !== 'string'
        && typeof value !== 'boolean' && !Number.isSafeInteger(value))) return null
      snapshots.push(row)
    }
    return snapshots.sort((a, b) => a.date < b.date ? -1 : Number(a.date > b.date))
  } finally {
    await file.close()
  }
}

type SendJson = (response: ServerResponse, status: number, body: unknown, headers: OutgoingHttpHeaders) => void

/** Read each atomic history generation only after Python approves this request. */
export function createCodexWeeklyQuotaReader(path: string, pythonPort: number) {
  if (!isAbsolute(path)) throw new Error('Invalid Codex weekly quota history path')
  const authorize = createFeatureAccessCheck(codexWeeklyQuotaPath, pythonPort, {
    accept: codexWeeklyQuotaAccessType, denyBadRequest: true,
  })
  return async (request: IncomingMessage, response: ServerResponse, send: SendJson) => {
    const decision = await authorize(request)
    if (response.destroyed) return true
    const headers: OutgoingHttpHeaders = {
      'Cache-Control': 'private, no-store',
      Vary: ['Authorization', response.getHeader('Vary')].filter(Boolean).join(', '),
    }
    if (!decision.allowed) {
      if (decision.challenge) headers['WWW-Authenticate'] = decision.challenge
      send(response, decision.status, decision.body, headers)
      return true
    }
    const snapshots = await readHistory(path)
    if (response.destroyed) return true
    if (snapshots === null) return false
    send(response, 200, { snapshots }, { ...headers, 'X-CodeYun-Codex-Weekly-Quota': 'typescript' })
    return true
  }
}
