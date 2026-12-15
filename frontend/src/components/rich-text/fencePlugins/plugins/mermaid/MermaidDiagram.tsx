import React, { useCallback, useEffect, useRef, useState } from 'react'
import { normalizeMermaidSource } from '@/lib/lingnet/chat/mermaidSource'
import { copyTextToClipboard } from '@/utils/codeyunLinks'
import MermaidCanvas from '../../../mermaid/MermaidCanvas'
import { downloadMermaidSvg } from '../../../mermaid/downloadMermaidSvg'
import type { FencePluginProps } from '../../types'
import './MermaidDiagram.css'

type Mode = 'diagram' | 'code'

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

  function download() {
    downloadMermaidSvg(stage.current)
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
      <MermaidCanvas
        code={code}
        onCodeChange={handleCodeChange}
        onRenderError={setRenderError}
        onReady={() => setEngineReady(true)}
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
