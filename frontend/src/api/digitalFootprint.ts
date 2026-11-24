import api from '@/api'

export type Sensitivity = 'low' | 'medium' | 'high'
export type Confidence = 'known' | 'derived' | 'unknown'
export type AdapterStatus = 'todo' | 'running' | 'done' | 'skipped'

export interface FootprintReport {
  seedIdentifiers: Array<{
    id: string; kind: string; value: string; sensitivity: Sensitivity; uniqueness: 'strong' | 'weak'
  }>
  timelineNodes: Array<{
    id: string; stage: string; org: string; start: string; end: string; confidence: Confidence; basis: string
  }>
  collectionAdapters: Array<{
    id: string; name: string; dimension: string; tool: string; status: AdapterStatus; note: string
  }>
  findings: Array<{
    id: string; adapterId: string; field: string; value: string; sourceUrl?: string | null
    sensitivity: Sensitivity; collectedAt?: string | null
  }>
  derivedBirthYear: { from: number; to: number; basis: string }
}

export async function loadDigitalFootprint(signal: AbortSignal): Promise<FootprintReport> {
  const { data } = await api.get<FootprintReport>('/digital-footprint', { signal })
  return data
}
