import React, { useEffect, useId, useRef, useState } from 'react'
import DOMPurify from 'dompurify'
import mermaid from 'mermaid'
import { normalizeMermaidSource } from '@/lib/lingnet/chat/mermaidSource'
import { copyTextToClipboard } from '@/utils/codeyunLinks'
import './LingnetMermaidDiagram.css'

type Mode = 'diagram' | 'code'
type View = { scale: number; x: number; y: number }

const initialView: View = { scale: 1, x: 0, y: 0 }
const minScale = .1
const maxScale = 10
const zoomStep = .2

function clamp(value: number) {
  return Math.min(maxScale, Math.max(minScale, value))
}

export default function LingnetMermaidDiagram({ source }: { source: string }) {
  const id = useId().replace(/[^a-zA-Z0-9_-]/g, '')
  const [markup, setMarkup] = useState('')
  const [error, setError] = useState('')
  const [mode, setMode] = useState<Mode>('diagram')
  const [view, setView] = useState(initialView)
  const [dragging, setDragging] = useState(false)
  const [copied, setCopied] = useState(false)
  const stage = useRef<HTMLDivElement>(null)
  const drag = useRef<{ id: number; x: number; y: number; view: View } | null>(null)
  const copyTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  useEffect(() => {
    let live = true
    setMarkup('')
    setError('')
    setView(initialView)
    mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', suppressErrorRendering: true, htmlLabels: false })
    const sourceId = `lingnet-diagram-${id}-${crypto.randomUUID()}`
    void mermaid.render(sourceId, normalizeMermaidSource(source)).then(result => {
      if (!live) return
      setMarkup(DOMPurify.sanitize(result.svg, { USE_PROFILES: { svg: true, svgFilters: true }, ADD_TAGS: ['style'] }))
    }).catch(reason => { if (live) setError(reason instanceof Error ? reason.message : String(reason)) })
    return () => { live = false }
  }, [id, source])

  useEffect(() => () => clearTimeout(copyTimer.current), [])

  useEffect(() => {
    const node = stage.current
    if (!node || mode !== 'diagram' || !markup) return
    // 滚轮围绕指针缩放；监听器必须非被动，才能阻止整页跟着滚动。
    const wheel = (event: WheelEvent) => {
      event.preventDefault()
      const rect = node.getBoundingClientRect()
      const x = event.clientX - rect.left - rect.width / 2
      const y = event.clientY - rect.top - rect.height / 2
      setView(current => {
        const scale = clamp(current.scale * (event.deltaY < 0 ? 1.08 : 1 / 1.08))
        if (scale === current.scale) return current
        const ratio = scale / current.scale
        return { scale, x: x - (x - current.x) * ratio, y: y - (y - current.y) * ratio }
      })
    }
    node.addEventListener('wheel', wheel, { passive: false })
    return () => node.removeEventListener('wheel', wheel)
  }, [markup, mode])

  function zoomBy(step: number) {
    setView(current => {
      const scale = clamp(current.scale + step)
      if (scale === current.scale) return current
      const ratio = scale / current.scale
      return { scale, x: current.x * ratio, y: current.y * ratio }
    })
  }

  function pointerDown(event: React.PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || !event.isPrimary) return
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, view }
    setDragging(true)
  }

  function pointerMove(event: React.PointerEvent<HTMLDivElement>) {
    const start = drag.current
    if (start?.id !== event.pointerId) return
    setView({ ...start.view, x: start.view.x + event.clientX - start.x, y: start.view.y + event.clientY - start.y })
  }

  function pointerUp(event: React.PointerEvent<HTMLDivElement>) {
    if (drag.current?.id !== event.pointerId) return
    drag.current = null
    setDragging(false)
  }

  function download() {
    const url = URL.createObjectURL(new Blob([markup], { type: 'image/svg+xml' }))
    Object.assign(document.createElement('a'), { href: url, download: 'mermaid.svg' }).click()
    URL.revokeObjectURL(url)
  }

  async function copy() {
    try {
      await copyTextToClipboard(source)
      setCopied(true)
      clearTimeout(copyTimer.current)
      copyTimer.current = setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }

  if (!markup) return <>
    <p role="status" title={error || undefined}>{error ? '图表暂时无法渲染，已保留源码' : '正在加载图表…'}</p>
    <pre><code>{source}</code></pre>
  </>

  return <div className="lingnet-mermaid">
    <div className="lingnet-mermaid-toolbar">
      <div className="lingnet-mermaid-tabs" role="group" aria-label="图表显示方式">
        <button type="button" aria-pressed={mode === 'diagram'} onClick={() => setMode('diagram')}>
          <DiagramIcon />预览
        </button>
        <button type="button" aria-pressed={mode === 'code'} onClick={() => setMode('code')}>
          <CodeIcon />代码
        </button>
      </div>
      <div className="lingnet-mermaid-actions">
        {mode === 'diagram' ? <>
          <button type="button" aria-label="缩小" title="缩小" disabled={view.scale <= minScale}
            onClick={() => zoomBy(-zoomStep)}><ZoomIcon /></button>
          <button type="button" aria-label="放大" title="放大" disabled={view.scale >= maxScale}
            onClick={() => zoomBy(zoomStep)}><ZoomIcon plus /></button>
          <button type="button" aria-label="重置" title="重置" onClick={() => setView(initialView)}><ResetIcon /></button>
          <button type="button" aria-label="下载 SVG" title="下载 SVG" onClick={download}><DownloadIcon /></button>
        </> : <button type="button" aria-label="复制源码" title="复制源码" onClick={() => void copy()}>
          {copied ? <CheckIcon /> : <CopyIcon />}
        </button>}
        <span className="lingnet-mermaid-status" role="status">{copied ? '已复制' : ''}</span>
      </div>
    </div>
    {mode === 'diagram'
      ? <div ref={stage} className="lingnet-mermaid-stage" data-dragging={dragging || undefined}
        onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp} onPointerCancel={pointerUp}>
        <div className="lingnet-mermaid-zoom" role="img" aria-label="Mermaid 图表"
          style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.scale})` }}
          dangerouslySetInnerHTML={{ __html: markup }} />
      </div>
      : <pre className="lingnet-mermaid-source"><code>{source}</code></pre>}
  </div>
}

function Icon({ children }: { children: React.ReactNode }) {
  return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{children}</svg>
}

function DiagramIcon() {
  return <Icon><path d="m12 3 9 4.5-9 4.5-9-4.5L12 3Z" /><path d="m3 12 9 4.5 9-4.5" /><path d="m3 16.5 9 4.5 9-4.5" /></Icon>
}

function CodeIcon() {
  return <Icon><path d="m8 7-5 5 5 5" /><path d="m16 7 5 5-5 5" /></Icon>
}

function ZoomIcon({ plus }: { plus?: boolean }) {
  return <Icon><circle cx="10.5" cy="10.5" r="7" /><path d={`m16 16 4.5 4.5M7.5 10.5h6${plus ? 'M10.5 7.5v6' : ''}`} /></Icon>
}

function ResetIcon() {
  return <Icon><path d="M21 12a9 9 0 1 1-2.64-6.36" /><path d="M21 3v6h-6" /></Icon>
}

function DownloadIcon() {
  return <Icon><path d="M12 3v12" /><path d="m7 10 5 5 5-5" /><path d="M4 19h16" /></Icon>
}

function CopyIcon() {
  return <Icon><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V6a2 2 0 0 1 2-2h9" /></Icon>
}

function CheckIcon() {
  return <Icon><path d="m4 12 5 5L20 6" /></Icon>
}
