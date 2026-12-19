import React, { useEffect, useRef } from 'react'
import mermaid from 'mermaid'
import { MermaidWysiwygEditor } from '@visimer/core'
import { MermaidCanvasView } from '@visimer/dom'
import { MERMAID_ACCENT_COLOR, MERMAID_CONFIG } from './mermaidConfig'
import './MermaidCanvas.css'

const ZOOM_LABELS: Record<string, string> = {
  'Zoom out': '缩小',
  'Zoom in': '放大',
  'Fit diagram': '适应画布',
}

export interface MermaidCanvasProps {
  code: string
  readOnly?: boolean
  className?: string
  onCodeChange?: (code: string) => void
  onRenderError?: (message: string) => void
  onReady?: () => void
}

/** Visimer canvas bound to a Mermaid source string.
 *
 * The surrounding surface owns chrome such as toolbars and tabs; this component
 * only bridges Mermaid code changes and render/error events to ordinary React.
 * `@visimer/dom` is used directly so hosts with their own React copy (the Plate
 * iframe) never load a second React instance through a wrapper package.
 */
export default function MermaidCanvas({ code, readOnly = false, className, onCodeChange, onRenderError, onReady }: MermaidCanvasProps): React.ReactElement {
  const host = useRef<HTMLDivElement>(null)
  const editor = useRef<MermaidWysiwygEditor | null>(null)
  const view = useRef<MermaidCanvasView | null>(null)
  const callbacks = useRef({ onCodeChange, onRenderError, onReady })
  callbacks.current = { onCodeChange, onRenderError, onReady }

  useEffect(() => {
    const container = host.current
    if (!container) return
    const currentEditor = new MermaidWysiwygEditor({ code })
    const currentView = new MermaidCanvasView({
      editor: currentEditor,
      container,
      mermaid,
      mermaidConfig: MERMAID_CONFIG,
      accentColor: MERMAID_ACCENT_COLOR,
      readOnly,
      panZoom: true,
    })
    editor.current = currentEditor
    view.current = currentView

    const localizeZoomControls = () => {
      container.querySelectorAll<HTMLButtonElement>('.mw-zoom-btn').forEach(button => {
        const label = ZOOM_LABELS[button.title]
        if (!label) return
        button.title = label
        button.setAttribute('aria-label', label)
      })
    }
    const offChange = currentEditor.on('change', ({ code: next, origin }) => {
      if (origin !== 'external') callbacks.current.onCodeChange?.(next)
    })
    const offRender = currentView.on('render', ({ ok, error }) => {
      localizeZoomControls()
      callbacks.current.onRenderError?.(ok ? '' : error || '图表暂时无法渲染，已保留源码')
    })
    localizeZoomControls()
    callbacks.current.onReady?.()
    return () => {
      offChange()
      offRender()
      currentView.destroy()
      editor.current = null
      view.current = null
    }
    // The editor instance is intentionally created once per mounted canvas; code
    // changes flow through the external-sync effect below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    const current = editor.current
    if (current && code !== current.code) current.setCode(code, 'external')
  }, [code])

  useEffect(() => {
    view.current?.setReadOnly(readOnly)
  }, [readOnly])

  return <div ref={host} className={className ? `codeyun-mermaid-canvas ${className}` : 'codeyun-mermaid-canvas'} />
}
