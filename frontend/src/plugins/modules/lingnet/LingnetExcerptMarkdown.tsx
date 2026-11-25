import React, { lazy, Suspense, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import DOMPurify from 'dompurify'
import { marked, Renderer } from 'marked'
import { fixCjkEmphasis } from '@lingnet/chat/cjkEmphasis'
import '@lingnet/chat/markdown.css'

const Diagram = lazy(() => import('./LingnetMermaidDiagram'))

export function LingnetExcerptMarkdown({ text }: { text: string }) {
  const root = useRef<HTMLDivElement>(null)
  const [mounts, setMounts] = useState<HTMLElement[]>([])
  const content = useMemo(() => {
    const diagrams: string[] = []
    const renderer = new Renderer()
    const nonce = crypto.randomUUID()
    renderer.code = function (token) {
      if (token.lang?.trim().toLowerCase() !== 'mermaid') return Renderer.prototype.code.call(this, token)
      diagrams.push(token.text)
      return `<div data-lingnet-diagram="${nonce}"></div>`
    }
    const html = DOMPurify.sanitize(marked.parse(fixCjkEmphasis(text), { renderer, async: false }))
    return { html, diagrams, nonce }
  }, [text])

  useLayoutEffect(() => {
    setMounts([...(root.current?.querySelectorAll<HTMLElement>(`[data-lingnet-diagram="${content.nonce}"]`) ?? [])])
  }, [content])

  return <>
    <div ref={root} className="x-md-renderer lingnet-markdown" dangerouslySetInnerHTML={{ __html: content.html }} />
    {mounts.map((target, index) => createPortal(
      <Suspense fallback={<pre><code>{content.diagrams[index]}</code></pre>}>
        <Diagram source={content.diagrams[index] ?? ''} />
      </Suspense>,
      target,
      `${content.nonce}-${index}`,
    ))}
  </>
}
