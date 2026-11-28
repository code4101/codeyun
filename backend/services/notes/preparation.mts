import type { JsonBodyProjection } from '../web/forward-python.mts'

export const preparationOverviewPath = '/api/notes-preparation'
export const preparationEvidencePath = /^\/api\/notes-preparation\/snapshots\/[^/]+$/

type Fingerprints = Record<string, string | null>
type Packet = {
  snapshot_id: string
  evidence_ids: string[]
  created_at: number
} & Record<string, unknown>
type OverviewInputs = {
  snapshot: unknown
  packets: Packet[]
  runs: unknown[]
  latest_hashes: Fingerprints
  snapshot_hashes: Record<string, Fingerprints>
}
type EvidenceInputs = {
  snapshot: { sources: ({ id: string } & Record<string, unknown>)[] } & Record<string, unknown>
  evidence_ids: string[]
}

const defaults = {
  nativeHeader: 'X-CodeYun-Preparation-View',
  loopbackOnly: true,
  preserveCacheControl: true,
  maxBytes: 8 * 1024 * 1024,
}

function fingerprint(hashes: Fingerprints, id: string): string | null {
  return Object.hasOwn(hashes, id) ? hashes[id] : null
}

export const preparationOverviewProjection: JsonBodyProjection = {
  ...defaults,
  mediaType: 'application/vnd.codeyun.preparation-overview-snapshot+json',
  transform(input) {
    const { snapshot, packets, runs, latest_hashes, snapshot_hashes } = input as OverviewInputs
    const overviewPackets = packets.map(packet => {
      const hashes = snapshot_hashes[packet.snapshot_id]
      return { ...packet, stale: packet.evidence_ids.some(id => fingerprint(latest_hashes, id) !== fingerprint(hashes, id)) }
    }).sort((left, right) => right.created_at - left.created_at)
    return { snapshot, packets: overviewPackets, runs }
  },
}

export const preparationEvidenceProjection: JsonBodyProjection = {
  ...defaults,
  mediaType: 'application/vnd.codeyun.preparation-evidence-snapshot+json',
  transform(input) {
    const { snapshot, evidence_ids } = input as EvidenceInputs
    const selected = new Set(evidence_ids)
    return { ...snapshot, sources: snapshot.sources.filter(source => selected.has(source.id)) }
  },
}
