import React, { lazy, memo, Suspense, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { copyTextToClipboard } from '@/utils/codeyunLinks'
import { renderMarkdownBlocks, type MarkdownBlock, type MarkdownCode, type MarkdownResource, type MarkdownResourcePolicy, type MarkdownWidget } from './lingnetMarkdown'
import '@/lib/lingnet/chat/markdown.css'
import 'katex/dist/katex.min.css'
import './lingnetMarkdownContent.css'

const Diagram = lazy(() => import('./LingnetMermaidDiagram'))

function CodeBlock({ source, language }: MarkdownCode) {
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

function sameWidget(left: MarkdownWidget, right: MarkdownWidget | undefined) {
  if (!right) return false
  if (left.kind === 'code') return right.kind === 'code' && left.source === right.source && left.language === right.language
  if (right.kind === 'code' || left.kind !== right.kind || left.url !== right.url || left.title !== right.title) return false
  return left.kind !== 'image' || right.kind === 'image' && left.alt === right.alt
}

type ResourceRenderer = (resource: MarkdownResource, insideLink: boolean) => React.ReactNode

const Part = memo(function Part({ block, namespace, live, resource }: {
  block: MarkdownBlock; namespace: string; live: boolean; resource?: ResourceRenderer
}) {
  const root = useRef<HTMLDivElement>(null)
  const [mounts, setMounts] = useState<Map<string, HTMLElement>>()
  const markup = useMemo(() => ({ __html: block.html }), [block.html])
  useLayoutEffect(() => {
    if (!block.widgets.length) { setMounts(undefined); return }
    const slots = root.current?.querySelectorAll<HTMLElement>('[data-lingnet-widget]') ?? []
    setMounts(new Map(Array.from(slots, slot => [slot.dataset.lingnetWidget!, slot])))
  }, [block.html, block.widgets.length])

  return <>
    <div ref={root} className="lingnet-markdown-part" dangerouslySetInnerHTML={markup} />
    {block.widgets.map((widget, index) => {
      const mount = mounts?.get(`${namespace}-${index}`)
      if (!mount) return null
      const node = widget.kind !== 'code' ? resource?.(widget, !!mount.closest('a')) : widget.language.toLowerCase() === 'mermaid'
        ? live ? <pre><code>{widget.source}</code></pre> : <Suspense fallback={<pre><code>{widget.source}</code></pre>}>
          <Diagram source={widget.source} />
        </Suspense>
        : <CodeBlock {...widget} />
      return createPortal(node, mount, String(index))
    })}
  </>
}, (previous, next) => previous.namespace === next.namespace && previous.live === next.live
  && previous.resource === next.resource
  && previous.block.html === next.block.html && previous.block.widgets.length === next.block.widgets.length
    && previous.block.widgets.every((widget, index) => sameWidget(widget, next.block.widgets[index])))

/** Separate rendered blocks retain DOM identity, selections and loaded attachments during streamed appends. */
export default function LingnetMarkdownContent({ text, localFiles = false, live = false, resourcePolicy }: {
  text: string; localFiles?: boolean; live?: boolean; resourcePolicy?: MarkdownResourcePolicy & { render: ResourceRenderer }
}) {
  const namespace = `lingnet-${useId().replace(/[^\w-]/g, '')}`
  const blocks = useMemo(() => renderMarkdownBlocks(text, localFiles, namespace, resourcePolicy), [text, localFiles, namespace, resourcePolicy])
  return <div className="x-md-renderer lingnet-markdown lingnet-react-markdown" data-live={live}>
    {blocks.map((block, index) => <Part key={index} block={block} namespace={namespace} resource={resourcePolicy?.render}
      live={live && index === blocks.length - 1} />)}
  </div>
}
