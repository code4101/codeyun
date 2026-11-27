import type { FanxiuFacetIndex } from '@/api/fanxiu/catalogCommon'

export type FacetFilterMap = Record<string, string>
export type FacetCountOption = { value: string; count: number }

function getFacetCandidateIds(index: FanxiuFacetIndex | null, filters: FacetFilterMap, excludedRow: string) {
  if (!index) return null
  let candidate: Set<string> | null = null
  for (const [rowKey, value] of Object.entries(filters)) {
    if (!value || rowKey === excludedRow) continue
    const ids = index.rows?.[rowKey]?.[value] ?? []
    const idSet = new Set(ids.map(String))
    if (candidate === null) {
      candidate = idSet
      continue
    }
    candidate = new Set([...candidate].filter(id => idSet.has(id)))
  }
  return candidate ?? new Set((index.object_ids ?? []).map(String))
}

function getFacetOptionCount(index: FanxiuFacetIndex | null, rowKey: string, value: string, filters: FacetFilterMap, fallback: number) {
  const candidate = getFacetCandidateIds(index, filters, rowKey)
  if (!candidate) return fallback
  const optionIds = index?.rows?.[rowKey]?.[value] ?? []
  let count = 0
  for (const id of optionIds) {
    if (candidate.has(String(id))) count += 1
  }
  return count
}

export function withDynamicFacetCounts<T extends FacetCountOption>(
  options: T[],
  index: FanxiuFacetIndex | null,
  rowKey: string,
  filters: FacetFilterMap,
) {
  return options.map(option => ({
    ...option,
    count: getFacetOptionCount(index, rowKey, option.value, filters, option.count),
  }))
}
