import type { FencePlugin } from './types'

export function normalizeFenceLanguage(language: string): string {
  return language.trim().toLowerCase()
}

/** Pure selection rule so plugin discovery and ordering stay testable outside Vite. */
export function pickFencePlugin(plugins: readonly FencePlugin[], language: string): FencePlugin | undefined {
  const normalized = normalizeFenceLanguage(language)
  if (!normalized) return undefined
  return plugins
    .filter(plugin => plugin.languages.some(item => normalizeFenceLanguage(item) === normalized))
    .sort((left, right) => (right.priority ?? 0) - (left.priority ?? 0) || left.id.localeCompare(right.id))[0]
}
