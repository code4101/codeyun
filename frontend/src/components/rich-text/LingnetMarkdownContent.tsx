import React, { lazy, memo, Suspense, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { copyTextToClipboard } from '@/utils/codeyunLinks'
import { renderMarkdownBlocks, type MarkdownBlock, type MarkdownWidget } from './lingnetMarkdown'
import '@lingnet/chat/markdown.css'
import 'katex/dist/katex.min.css'
import './lingnetMarkdownContent.css'

const Diagram = lazy(() => import('./LingnetMermaidDiagram'))

function CodeBlock({ source, language }: MarkdownWidget) {
  const [open, setOpen] = useState(true)
  const [status, setStatus] = useState('')
  async function copy() {
    try { await copyTextToClipboard(source); setStatus('已复制') }
    catch { setStatus('复制失败') }
  }
  return <div className="lingnet-code-block">
    <div className="lingnet-code-tools">
      <span>{language}</span>
      <button type="button" aria-expanded={open} onClick={() => setOpen(value => !value)}>{open ? '折叠代码' : '展开代码'}</button>
      <button type="button" aria-label="复制代码" onClick={() => void copy()}>{status || '复制代码'}</button>
      <span className="lingnet-code-status" role="status">{status}</span>
    </div>
    {open && <pre><code>{source}</code></pre>}
  </div>
}

const Part = memo(function Part({ block, namespace, live }: { block: MarkdownBlock; namespace: string; live: boolean }) {
  const root = useRef<HTMLDivElement>(null)
  const [mounts, setMounts] = useState<HTMLElement[]>()
  const markup = useMemo(() => ({ __html: block.html }), [block.html])
  useLayoutEffect(() => {
    if (!block.widgets.length) { setMounts(undefined); return }
    setMounts(Array.from(root.current?.querySelectorAll<HTMLElement>('[data-lingnet-widget]') ?? []))
  }, [block.html, block.widgets.length])

  return <>
    <div ref={root} className="lingnet-markdown-part" dangerouslySetInnerHTML={markup} />
    {block.widgets.map((widget, index) => {
      const mount = mounts?.[index]
      if (!mount || mount.dataset.lingnetWidget !== `${namespace}-${index}`) return null
      const node = widget.language.toLowerCase() === 'mermaid'
        ? live ? <pre><code>{widget.source}</code></pre> : <Suspense fallback={<pre><code>{widget.source}</code></pre>}>
          <Diagram source={widget.source} />
        </Suspense>
        : <CodeBlock {...widget} />
      return createPortal(node, mount, String(index))
    })}
  </>
}, (previous, next) => previous.namespace === next.namespace && previous.live === next.live
  && previous.block.html === next.block.html && previous.block.widgets.length === next.block.widgets.length
  && previous.block.widgets.every((widget, index) => widget.source === next.block.widgets[index]?.source
    && widget.language === next.block.widgets[index]?.language))

/** Separate rendered blocks retain DOM identity, selections and loaded attachments during streamed appends. */
export default function LingnetMarkdownContent({ text, localFiles = false, live = false }: {
  text: string; localFiles?: boolean; live?: boolean
}) {
  const namespace = `lingnet-${useId().replace(/[^\w-]/g, '')}`
  const blocks = useMemo(() => renderMarkdownBlocks(text, localFiles, namespace), [text, localFiles, namespace])
  return <div className="x-md-renderer lingnet-markdown lingnet-react-markdown" data-live={live}>
    {blocks.map((block, index) => <Part key={index} block={block} namespace={namespace}
      live={live && index === blocks.length - 1} />)}
  </div>
}
