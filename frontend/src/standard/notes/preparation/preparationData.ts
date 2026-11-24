import { loadSnapshot, type PreparationPacket, type PreparationSnapshot } from '@/api/notesPreparation'

export const decisionLabels: Record<string, string> = {
  pending: '待查看', interested: '有意尝试', deferred: '以后再说', dismissed: '不考虑',
}
export const confidenceLabels: Record<PreparationPacket['confidence'], string> = {
  explicit: '明确意图', inferred: '概念推断', uncertain: '意图待确认',
}
export const formatTimestamp = (seconds: number) => new Date(seconds * 1000).toLocaleString('zh-CN')

export async function prepareDownload(packet: PreparationPacket, signal: AbortSignal) {
  const evidenceBySnapshot = new Map<string, Set<string>>()
  for (const revision of [packet, ...packet.history]) {
    const ids = evidenceBySnapshot.get(revision.snapshot_id) ?? new Set<string>()
    for (const id of revision.evidence_ids) ids.add(id)
    evidenceBySnapshot.set(revision.snapshot_id, ids)
  }

  const snapshots: Record<string, PreparationSnapshot> = Object.create(null)
  for (const [snapshotId, evidenceIds] of evidenceBySnapshot) {
    signal.throwIfAborted()
    snapshots[snapshotId] = await loadSnapshot(snapshotId, [...evidenceIds], signal)
  }

  const json = JSON.stringify({ packet, evidence_snapshots: snapshots }, null, 2)
  return new Blob([json], { type: 'application/json' })
}

export function downloadFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  try {
    link.click()
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}
