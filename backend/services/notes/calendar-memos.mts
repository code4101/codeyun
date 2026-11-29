import type { JsonBodyProjection } from '../web/forward-python.mts'
import { DatabaseSync } from 'node:sqlite'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { stripPythonWhitespace } from '../web/python-text.mts'

export const calendarMemosPath = '/api/notes/calendar/year-month-memos'

function normalizeEntries(data: unknown, validKey: RegExp, limit: number): Record<string, string> {
  if (!Array.isArray(data)) throw new Error('Invalid calendar memo entries')
  const entries = new Map<string, string>()
  for (const pair of data) {
    if (!Array.isArray(pair) || pair.length !== 2 || typeof pair[0] !== 'string'
      || (pair[1] !== null && typeof pair[1] !== 'string')) throw new Error('Invalid calendar memo entry')
    const key = stripPythonWhitespace(pair[0])
    if (!validKey.test(key) || !pair[1]) continue
    const text = stripPythonWhitespace(pair[1])
    if (text) entries.set(key, Array.from(text).slice(0, limit).join(''))
  }
  return Object.fromEntries([...entries.keys()].sort().map(key => [key, entries.get(key)!]))
}

export function createCalendarMemoReader(path: string, pythonPort: number) {
  return async (request: IncomingMessage, response: ServerResponse,
    sendJson: (response: ServerResponse, status: number, body: unknown, headers: OutgoingHttpHeaders) => void,
  ): Promise<boolean> => {
    const authorization = request.headers.authorization
    if (request.headers.origin || !authorization || !/^Bearer +\S/i.test(authorization)) return false
    const identity = await fetch(`http://127.0.0.1:${pythonPort}/api/auth/me`, {
      headers: { Authorization: authorization }, redirect: 'error', signal: AbortSignal.timeout(2500),
    })
    if (!identity.ok) {
      await identity.body?.cancel()
      return false
    }
    const { id, username } = await identity.json()
    if (!Number.isSafeInteger(id) || id < 1 || typeof username !== 'string') return false
    const db = new DatabaseSync(path, { readOnly: true })
    try {
      // Let the regular adapter queue on contention instead of blocking Node's event loop.
      const row = db.prepare(`
        SELECT appsetting.value, appsetting.updated_at
        FROM user LEFT JOIN appsetting ON appsetting.key = ?
        WHERE user.id = ? AND user.username = ? AND user.is_active = 1
          AND (appsetting.value IS NULL OR length(CAST(appsetting.value AS BLOB)) <= ?)
      `).get(`note.calendar.year_month_memos.user.${id}`, id, username, calendarMemosProjection.maxBytes)
      if (!row) return false
      let value: unknown = row && typeof row.value === 'string' ? JSON.parse(row.value) : null
      if (typeof value === 'string') {
        try { value = JSON.parse(value) } catch { value = null }
      }
      const entries = (section: string) => {
        const record = (source: unknown): source is Record<string, unknown> =>
          source !== null && typeof source === 'object' && !Array.isArray(source)
        if (!record(value)) return []
        const fields = value[section]
        return Object.entries(record(fields) ? fields : value)
      }
      const memoEntries = entries('memos')
      const titleEntries = entries('year_titles')
      // Numeric property order matters for old aliases like "2026 " and "2026".
      if ([...memoEntries, ...titleEntries].some(([key, text]) =>
        /[^\x00-\x7f]/.test(key) || (text !== null && typeof text !== 'string'))) return false
      const hasAliasCollision = (pairs: [string, unknown][]) =>
        new Set(pairs.map(([key]) => stripPythonWhitespace(key))).size !== pairs.length
      if (hasAliasCollision(memoEntries) || hasAliasCollision(titleEntries)) return false
      const result = calendarMemosProjection.transform({
        memo_entries: memoEntries, title_entries: titleEntries, updated_at: row?.updated_at ?? null,
      })
      if (!response.destroyed) {
        sendJson(response, 200, result, {
          'X-CodeYun-Calendar-Memos': 'typescript', 'X-CodeYun-Calendar-Memos-Storage': 'sqlite',
          'Cache-Control': 'private, no-store', Vary: 'Accept',
        })
      }
      return true
    } finally {
      db.close()
    }
  }
}

/** The database adapter supplies only this request's authorized account snapshot. */
export const calendarMemosProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.calendar-memos-snapshot+json',
  nativeHeader: 'X-CodeYun-Calendar-Memos',
  maxBytes: 512 * 1024,
  loopbackOnly: true,
  transform(body) {
    const { memo_entries, title_entries, updated_at } = body as Record<string, unknown>
    if (updated_at !== null && (typeof updated_at !== 'number' || !Number.isFinite(updated_at))) {
      throw new Error('Invalid calendar memo update time')
    }
    return {
      memos: normalizeEntries(memo_entries, /^[0-9]{4}-[0-9]{2}$/, 200),
      year_titles: normalizeEntries(title_entries, /^[0-9]{4}$/, 80),
      updated_at,
    }
  },
}
