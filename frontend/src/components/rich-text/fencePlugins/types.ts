import type { ComponentType } from 'react'

/** Props every fenced-code renderer plugin receives from LingnetMarkdownContent. */
export interface FencePluginProps {
  /** Raw fenced block content without the opening/closing fences. */
  source: string
  language: string
  /** True while the containing markdown is still streaming and not yet safe to render richly. */
  live?: boolean
  /** Present when the host owns the document and can persist visual edits. */
  onSourceChange?: (source: string) => void
}

/**
 * A renderer plugin for one or more markdown fence languages.
 *
 * Keep the descriptor itself startup-cheap: the actual React component is
 * loaded on demand through `load`, so heavy engines (Mermaid, Visimer, ...)
 * stay in their own lazy chunks.
 */
export interface FencePlugin {
  id: string
  title: string
  languages: readonly string[]
  /** Higher priority wins when several plugins support the same language. */
  priority?: number
  load: () => Promise<{ default: ComponentType<FencePluginProps> }>
}
