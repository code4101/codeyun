import type { ComponentType } from 'react'
import type { TCodeBlockElement } from 'platejs'
import type { PlateElementProps } from 'platejs/react'

/** A Markdown editor code-block renderer keyed by fence language.
 *
 * The descriptor stays startup-cheap; the actual component loads on first use
 * so diagram engines stay out of the Plate startup chunks.
 */
export interface CodeBlockPlugin {
  id: string
  title: string
  languages: readonly string[]
  priority?: number
  load: () => Promise<{ default: ComponentType<PlateElementProps<TCodeBlockElement>> }>
}

export function normalizeCodeBlockLanguage(language?: string): string {
  return (language ?? '').trim().toLowerCase()
}

/** Pure selection rule so plugin discovery and ordering stay testable outside Vite. */
export function pickCodeBlockPlugin(plugins: readonly CodeBlockPlugin[], language?: string): CodeBlockPlugin | undefined {
  const normalized = normalizeCodeBlockLanguage(language)
  if (!normalized) return undefined
  return plugins
    .filter(plugin => plugin.languages.some(item => normalizeCodeBlockLanguage(item) === normalized))
    .sort((left, right) => (right.priority ?? 0) - (left.priority ?? 0) || left.id.localeCompare(right.id))[0]
}

export const markdownCodeBlockPlugins: readonly CodeBlockPlugin[] = [
  {
    id: 'mermaid',
    title: 'Mermaid',
    languages: ['mermaid'],
    priority: 100,
    load: () => import('./plateMermaidBlock'),
  },
]

const resolved = new Map<string, CodeBlockPlugin | undefined>()

export function resolveCodeBlockPlugin(language?: string): CodeBlockPlugin | undefined {
  const key = normalizeCodeBlockLanguage(language)
  if (!resolved.has(key)) resolved.set(key, pickCodeBlockPlugin(markdownCodeBlockPlugins, key))
  return resolved.get(key)
}
