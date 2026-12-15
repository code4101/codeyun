import React from 'react'
import { createRoot } from 'react-dom/client'
import LingnetMarkdownContent from '@/components/rich-text/LingnetMarkdownContent'

/** Browser-test fixture: renders markdown through the real fence plugin registry. */
export function mountMermaidEditor(container: HTMLElement, text: string, live = false) {
  const root = createRoot(container)
  root.render(<LingnetMarkdownContent text={text} live={live} />)
  return () => root.unmount()
}
