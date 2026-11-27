import { open } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isAbsolute, join } from 'node:path'

export const paperDiscoveryPath = '/api/paper-research/discovery'
const paperFeature = 'paper-research.papers'
const maxIndexBytes = 8 * 1024 * 1024
const maxMembershipBytes = 2 * 1024 * 1024
const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })

type JsonObject = Record<string, unknown>
type SendJson = (response: ServerResponse, status: number, body: unknown, headers: OutgoingHttpHeaders) => void

function object(value: unknown): JsonObject | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? value as JsonObject : null
}

async function readJson(path: string, limit: number, missing?: JsonObject): Promise<unknown> {
  const file = await open(path, 'r').catch((error: NodeJS.ErrnoException) => {
    if (missing && error.code === 'ENOENT') return null
    throw error
  })
  if (!file) return missing
  try {
    const stat = await file.stat()
    if (!stat.isFile() || stat.size > limit) return null
    const bytes = await file.readFile()
    if (bytes.length > limit) return null
    return JSON.parse(decoder.decode(bytes), (_key, value: unknown) => {
      if (typeof value === 'number' && (!Number.isFinite(value)
        || (Number.isInteger(value) && !Number.isSafeInteger(value)))) {
        throw new Error('Paper discovery index requires Python number precision')
      }
      return value
    })
  } finally {
    await file.close()
  }
}

/** Project the two atomic files written by Python after a fresh policy decision. */
export function createPaperDiscoveryReader(root: string, pythonPort: number) {
  if (!isAbsolute(root)) throw new Error('Invalid paper discovery data directory')
  const access = new URL(`http://127.0.0.1:${pythonPort}/api/access/context`)
  return async (request: IncomingMessage, response: ServerResponse, send: SendJson) => {
    const target = request.url ?? ''
    const query = target.indexOf('?')
    const group = query < 0 ? 'all' : new URLSearchParams(target.slice(query + 1)).getAll('group').at(-1) ?? 'all'
    const authorization = request.headers.authorization
    if (!authorization || (group !== 'all' && group !== 'mine' && group !== 'references')) return false

    // The context and the Python route use the same feature policy and token resolver.
    // Let the original route render errors and visitor responses.
    const decision = await fetch(access, { headers: { Authorization: authorization },
      redirect: 'error', signal: AbortSignal.timeout(2_000) })
    if (decision.status !== 200) {
      await decision.body?.cancel().catch(() => {})
      return false
    }
    const context = object(await decision.json())
    const subject = object(context?.subject)
    const id = subject?.user_id
    if (subject?.kind !== 'user' || subject.is_authenticated !== true
      || typeof id !== 'number' || !Number.isSafeInteger(id) || id <= 0
      || !Array.isArray(context?.effective_keys) || !context.effective_keys.includes(paperFeature)) return false
    if (response.destroyed) return true

    const [index, overrides] = await Promise.all([
      readJson(join(root, 'discovery-index.json'), maxIndexBytes).then(object),
      readJson(join(root, 'reading-lists', `${id}.json`), maxMembershipBytes, {}).then(object),
    ])
    if (!Array.isArray(index?.items) || !overrides) return false
    const counts = { mine: 0, references: 0 }
    const items = []
    for (const value of index.items) {
      const row = object(value)
      if (!row || typeof row.id !== 'string' || typeof row.mine !== 'boolean') return false
      const mine = Object.hasOwn(overrides, row.id) ? overrides[row.id] : row.mine
      if (typeof mine !== 'boolean') return false
      const kind = mine ? 'mine' : 'references'
      counts[kind]++
      if (group === 'all' || group === kind) items.push({ ...row, mine })
    }
    if (!response.destroyed) send(response, 200, { items, counts }, {
      'Cache-Control': 'private, no-store',
      Vary: [response.getHeader('Vary'), 'Authorization'].filter(Boolean).join(', '),
      'X-CodeYun-Paper-Discovery': 'typescript',
    })
    return true
  }
}
