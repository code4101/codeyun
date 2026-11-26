import { readFileSync } from 'node:fs'
import { readFile, stat } from 'node:fs/promises'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { join } from 'node:path'

export const openScoresPath = '/api/music-tools/open-scores'
const detailPrefix = openScoresPath + '/'
const projectionHeaders = { 'X-CodeYun-Open-Score': 'typescript' }
const detailFields = ['tempo_bpm', 'duration', 'ticks_per_beat', 'parts', 'cached_at', 'midi_size'] as const
const decoder = new TextDecoder('utf8', { fatal: true, ignoreBOM: true })

type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void
export type OpenScoreCacheConfig = { path: string; parserVersion: number }

interface OpenScoreRecord {
  id: string
  part_names: string[]
  part_roles: string[]
  [field: string]: unknown
}

/** Keep the parser's part names and roles out of the public catalog projection. */
export function readOpenScoreCatalog() {
  const source = new URL('../../core/freebill/open_score_catalog.json', import.meta.url)
  const records: OpenScoreRecord[] = JSON.parse(readFileSync(source, 'utf8'))
  return {
    works: records.map(({ part_names, part_roles: _part_roles, ...summary }) => ({
      ...summary, part_count: part_names.length,
    })),
  }
}

export function isOpenScoreDetail(path: string) {
  const id = path.slice(detailPrefix.length)
  return path.startsWith(detailPrefix) && id.length > 0 && !id.includes('/')
}

async function readProjection(root: string, id: string, parserVersion: number) {
  const midi = join(root, id + '.mid')
  const artifact = join(root, id + '.json')
  try {
    const [source, before] = await Promise.all([stat(midi, { bigint: true }), stat(artifact, { bigint: true })])
    if (!source.isFile() || !before.isFile() || before.mtimeNs < source.mtimeNs) return
    const bytes = await readFile(artifact)
    const [latestSource, after] = await Promise.all([stat(midi, { bigint: true }), stat(artifact, { bigint: true })])
    if (latestSource.mtimeNs !== source.mtimeNs || latestSource.ino !== source.ino || latestSource.size !== source.size
       || after.mtimeNs !== before.mtimeNs || after.ino !== before.ino || after.size !== before.size
       || after.size !== BigInt(bytes.length)) return
    const value = JSON.parse(decoder.decode(bytes), (key: string, entry: unknown, context?: { source: string }) => {
      if (!key.isWellFormed() || (typeof entry === 'string' && !entry.isWellFormed())) {
        throw new Error('MIDI projection requires Python Unicode handling')
      }
      if (typeof entry === 'number' && (!Number.isFinite(entry)
        || (!Number.isSafeInteger(entry) && /^-?\d+$/.test(context?.source ?? '')))) {
        throw new Error('MIDI projection number cannot be represented')
      }
      return entry
    }) as Record<string, unknown> | null
    if (value?.parser_version !== parserVersion || !Array.isArray(value.parts)
       || !detailFields.every(field => Object.hasOwn(value, field))) return
    return Object.fromEntries(detailFields.map(field => [field, value[field]]))
  } catch {
    // Python owns repair, refresh and the error contract for unavailable projections.
    return undefined
  }
}

/** Serve a warm projection. Return false when the original Python MIDI service should handle the request. */
export function createOpenScoreDetailHandler(config: OpenScoreCacheConfig, catalog: ReturnType<typeof readOpenScoreCatalog>) {
  const works = new Map(catalog.works.map(work => [work.id, work]))
  return async (request: IncomingMessage, response: ServerResponse, path: string, sendJson: SendJson) => {
    if (request.method !== 'GET') return false
    const work = works.get(path.slice(detailPrefix.length))
    if (!work) {
      sendJson(response, 404, { detail: 'Open score work not found' }, projectionHeaders)
      return true
    }
    const projection = await readProjection(config.path, work.id, config.parserVersion)
    if (response.destroyed) return true
    if (!projection) return false
    sendJson(response, 200, { ...work, ...projection }, projectionHeaders)
    return true
  }
}
