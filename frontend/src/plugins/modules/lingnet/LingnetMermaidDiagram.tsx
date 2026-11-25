import React, { useEffect, useId, useState } from 'react'
import DOMPurify from 'dompurify'
import mermaid from 'mermaid'
import { normalizeMermaidSource } from '@lingnet/chat/mermaidSource'

export default function LingnetMermaidDiagram({ source }: { source: string }) {
  const id = useId().replace(/[^a-zA-Z0-9_-]/g, '')
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  const [showSource, setShowSource] = useState(false)
  const [zoom, setZoom] = useState(100)

  useEffect(() => {
    let live = true
    let objectUrl = ''
    setUrl('')
    setError('')
    mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', suppressErrorRendering: true, htmlLabels: false })
    const sourceId = `lingnet-diagram-${id}-${crypto.randomUUID()}`
    void mermaid.render(sourceId, normalizeMermaidSource(source)).then(result => {
      if (!live) return
      const svg = DOMPurify.sanitize(result.svg, { USE_PROFILES: { svg: true, svgFilters: true }, ADD_TAGS: ['style'] })
      objectUrl = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }))
      setUrl(objectUrl)
    }).catch(reason => { if (live) setError(reason instanceof Error ? reason.message : String(reason)) })
    return () => { live = false; if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [id, source])

  function download() {
    Object.assign(document.createElement('a'), { href: url, download: 'mermaid.svg' }).click()
  }

  if (!url) return <>
    <p role="status" title={error || undefined}>{error ? '图表暂时无法渲染，已保留源码' : '正在加载图表…'}</p>
    <pre><code>{source}</code></pre>
  </>
  return <div className="lingnet-note-diagram">
    <div className="lingnet-note-actions">
      <button type="button" onClick={() => setShowSource(value => !value)}>{showSource ? '显示图表' : '显示源码'}</button>
      <button type="button" disabled={showSource || zoom <= 50} onClick={() => setZoom(value => value - 25)}>缩小图表</button>
      <button type="button" disabled={showSource || zoom >= 200} onClick={() => setZoom(value => value + 25)}>放大图表</button>
      <button type="button" onClick={download}>下载 SVG</button>
    </div>
    {showSource ? <pre><code>{source}</code></pre> : <div className="lingnet-note-diagram-scroll">
      <img src={url} alt="Mermaid 图表" style={{ width: `${zoom}%`, maxWidth: 'none' }} />
    </div>}
  </div>
}
