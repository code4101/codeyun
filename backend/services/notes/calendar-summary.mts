import type { JsonBodyProjection } from '../web/forward-python.mts'

export const calendarSummaryPath = '/api/notes/query-program/calendar-summary'
const compactFields = new Set(['source_kind', '__completion_progress_expr', '__anchor_rgb'])

type SummaryNote = Record<string, unknown> & { id: string | number; custom_fields: unknown[][] }

function summaryNote(value: unknown): SummaryNote {
  const note = value as SummaryNote | null
  if (!note || (typeof note.id !== 'string' && !Number.isSafeInteger(note.id))
    || !Array.isArray(note.custom_fields) || !note.custom_fields.every(Array.isArray)) {
    throw new Error('Invalid calendar summary note')
  }
  return note
}

/** Project only already-authorized representatives from the Python SQL scan. */
export const calendarSummaryProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.calendar-summary-snapshot+json',
  nativeHeader: 'X-CodeYun-Calendar-Summary',
  maxBytes: 512 * 1024,
  loopbackOnly: true,
  transform(body) {
    const { buckets, total_nodes, compact, include_flat_nodes } = body as Record<string, unknown>
    if (!Array.isArray(buckets) || !Number.isSafeInteger(total_nodes)
      || typeof compact !== 'boolean' || typeof include_flat_nodes !== 'boolean') {
      throw new Error('Invalid calendar summary snapshot')
    }
    const flat = new Map<SummaryNote['id'], SummaryNote>()
    const result = buckets.map(bucket => {
      if (typeof bucket?.key !== 'string' || !Number.isSafeInteger(bucket.total_nodes) || !Array.isArray(bucket.nodes)) {
        throw new Error('Invalid calendar summary bucket')
      }
      const nodes = bucket.nodes.map((value: unknown) => {
        const note = summaryNote(value)
        const projected = compact ? { ...note, custom_fields: note.custom_fields.filter(
          ([key]) => typeof key === 'string' && compactFields.has(key),
        ) } : note
        if (include_flat_nodes) flat.set(note.id, projected)
        return projected
      })
      return { key: bucket.key, total_nodes: bucket.total_nodes, nodes }
    })
    return { buckets: result, nodes: [...flat.values()], total_nodes }
  },
}
