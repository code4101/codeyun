export interface QuotaSnapshotEntry<T> {
  value?: T
  error: string
}

export const quotaProviderKeys = ['codex', 'openai', 'origin', 'opencode', 'deepseek', 'hahamodel'] as const
export type QuotaProviderKey = (typeof quotaProviderKeys)[number]

export function changedQuotaProviders<K extends string>(
  keys: readonly K[],
  known: Partial<Record<K, string>>,
  next: Record<K, string>,
): K[] {
  return keys.filter(key => known[key] !== next[key])
}

export function nextQuotaSnapshot<T>(
  previous: QuotaSnapshotEntry<T> | undefined,
  value: T | undefined,
  error: string,
): QuotaSnapshotEntry<T> | undefined {
  if (previous?.error === error && sameQuotaValue(previous.value, value)) return undefined
  return { value, error }
}

function sameQuotaValue(left: unknown, right: unknown) {
  if (Object.is(left, right)) return true
  if (left === undefined || right === undefined) return false
  try {
    return JSON.stringify(left) === JSON.stringify(right)
  } catch {
    return false
  }
}
