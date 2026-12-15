import React, { useCallback, useEffect, useRef, useState } from 'react'
import mermaid from 'mermaid'
import { MermaidWysiwyg, type MermaidCanvasView, type MermaidWysiwygEditor } from '@visimer/react'
import { normalizeMermaidSource } from '@/lib/lingnet/chat/mermaidSource'
import { copyTextToClipboard } from '@/utils/codeyunLinks'
import type { FencePluginProps } from '../../types'
import './MermaidDiagram.css'

type Mode = 'diagram' | 'code'

// Visimer 在 Mermaid 原生 SVG 上叠加编辑层；htmlLabels 为 true 时标签才能就地 contenteditable。
// strict 安全级别由 Mermaid 自身清洗标签和 SVG。
const MERMAID_CONFIG: Record<string, unknown> = {
  startOnLoad: false,
  securityLevel: 'strict',
  suppressErrorRendering: true,
  htmlLabels: true,
  theme: 'default',
}

const ACCENT_COLOR = '#2168ad'

const ZOOM_LABELS: Record<string, string> = {
  'Zoom out': '缩小',
  'Zoom in': '放大',
  'Fit diagram': '适应画布',
}

export default function MermaidDiagram({ source, onSourceChange }: FencePluginProps) {
  const [code, setCode] = useState(() => normalizeMermaidSource(source))
  const [mode, setMode] = useState<Mode>('diagram')
  const [renderError, setRenderError] = useState('')
  const [engineReady, setEngineReady] = useState(false)
  const [edited, setEdited] = useState(false)
  const [copied, setCopied] = useState(false)
  const stage = useRef<HTMLDivElement>(null)
  const lastSource = useRef(source)
  const emitted = useRef<string | null>(null)
  const copyTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  useEffect(() => {
    if (source === lastSource.current) return
    lastSource.current = source
    if (source === emitted.current) return
    // An external rewrite (for example a parent saving or replacing the message) wins.
    emitted.current = null
    setCode(normalizeMermaidSource(source))
    setEdited(false)
  }, [source])

  useEffect(() => () => clearTimeout(copyTimer.current), [])

  const handleCodeChange = useCallback((next: string) => {
    emitted.current = next
    setCode(next)
    setEdited(true)
    onSourceChange?.(next)
  }, [onSourceChange])

  const handleReady = useCallback((_editor: MermaidWysiwygEditor, view: MermaidCanvasView) => {
    setEngineReady(true)
    view.container.querySelectorAll<HTMLButtonElement>('.mw-zoom-btn').forEach(button => {
      const label = ZOOM_LABELS[button.title]
      if (!label) return
      button.title = label
      button.setAttribute('aria-label', label)
    })
    view.on('render', ({ ok, error }) => {
      setRenderError(ok ? '' : (error || '图表暂时无法渲染，已保留源码'))
    })
  }, [])

  function download() {
    const svg = stage.current?.querySelector('svg')
    if (!svg) return
    // Visimer 给实时 SVG 加了平移缩放和交互命中层；导出前还原成干净的独立 SVG。
    const clone = svg.cloneNode(true) as SVGSVGElement
    clone.style.removeProperty('transform')
    clone.style.removeProperty('width')
    clone.style.removeProperty('height')
    clone.style.removeProperty('max-width')
    clone.querySelectorAll('[data-mw-hit-overlay]').forEach(element => element.remove())
    clone.querySelectorAll('[data-mw-entity]').forEach(element => element.removeAttribute('data-mw-entity'))
    clone.querySelectorAll('.mw-selected').forEach(element => element.classList.remove('mw-selected'))
    clone.querySelectorAll('[contenteditable]').forEach(element => element.removeAttribute('contenteditable'))
    const box = clone.viewBox?.baseVal
    if (box?.width && box?.height) {
      clone.setAttribute('width', String(box.width))
      clone.setAttribute('height', String(box.height))
    }
    const markup = new XMLSerializer().serializeToString(clone)
    const url = URL.createObjectURL(new Blob([markup], { type: 'image/svg+xml' }))
    Object.assign(document.createElement('a'), { href: url, download: 'mermaid.svg' }).click()
    URL.revokeObjectURL(url)
  }

  async function copy() {
    try {
      await copyTextToClipboard(code)
      setCopied(true)
      clearTimeout(copyTimer.current)
      copyTimer.current = setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }

  const hint = mode === 'diagram'
    ? (edited && !onSourceChange ? '已本地修改，可复制源码' : '双击文字直接编辑')
    : ''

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
      {hint && <span className="lingnet-mermaid-hint"
        title="双击节点或连线文字直接编辑；按住 Alt 从节点拖到另一节点可连线">{hint}</span>}
      <div className="lingnet-mermaid-actions">
        {mode === 'diagram' && <button type="button" aria-label="下载 SVG" title="下载 SVG" disabled={!engineReady}
          onClick={download}><DownloadIcon /></button>}
        <button type="button" aria-label="复制源码" title="复制源码" onClick={() => void copy()}>
          {copied ? <CheckIcon /> : <CopyIcon />}
        </button>
        <span className="lingnet-mermaid-status" role="status">{copied ? '已复制' : ''}</span>
      </div>
    </div>
    {renderError && <p className="lingnet-mermaid-error" role="status" title={renderError}>{renderError}</p>}
    <div ref={stage} className="lingnet-mermaid-stage" hidden={mode !== 'diagram'}>
      <MermaidWysiwyg
        className="lingnet-mermaid-visimer"
        code={code}
        onCodeChange={handleCodeChange}
        mermaid={mermaid}
        mermaidConfig={MERMAID_CONFIG}
        accentColor={ACCENT_COLOR}
        panZoom
        onReady={handleReady}
      />
    </div>
    {mode === 'code' && <pre className="lingnet-mermaid-source"><code>{code}</code></pre>}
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

function DownloadIcon() {
  return <Icon><path d="M12 3v12" /><path d="m7 10 5 5 5-5" /><path d="M4 19h16" /></Icon>
}

function CopyIcon() {
  return <Icon><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V6a2 2 0 0 1 2-2h9" /></Icon>
}

function CheckIcon() {
  return <Icon><path d="m4 12 5 5L20 6" /></Icon>
}
