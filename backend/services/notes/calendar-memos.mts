import type { JsonBodyProjection } from '../web/forward-python.mts'

export const calendarMemosPath = '/api/notes/calendar/year-month-memos'

// Python's str.strip includes the information separators and NEL, and
// preserves a BOM. The archive uses Python code points for its length limits.
const whitespace = '[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]'
const edgeWhitespace = new RegExp('^' + whitespace + '+|' + whitespace + '+$', 'gu')

function normalizeEntries(data: unknown, validKey: RegExp, limit: number): Record<string, string> {
  if (!Array.isArray(data)) throw new Error('Invalid calendar memo entries')
  const entries = new Map<string, string>()
  for (const pair of data) {
    if (!Array.isArray(pair) || pair.length !== 2 || typeof pair[0] !== 'string'
      || (pair[1] !== null && typeof pair[1] !== 'string')) throw new Error('Invalid calendar memo entry')
    const key = pair[0].replace(edgeWhitespace, '')
    if (!validKey.test(key) || !pair[1]) continue
    const text = pair[1].replace(edgeWhitespace, '')
    if (text) entries.set(key, Array.from(text).slice(0, limit).join(''))
  }
  return Object.fromEntries([...entries.keys()].sort().map(key => [key, entries.get(key)!]))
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
