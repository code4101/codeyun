import React, { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { mountHorizontalToolbar } from '@/components/horizontalToolbar'
import './pdfReaderControls.css'

export const PDF_ZOOM_STEPS = [25, 50, 75, 100, 125, 150, 175, 200, 250, 300, 400] as const
export type PdfReadingView = 'pdf' | 'ocr' | 'structured'

const views = [
  { id: 'pdf', label: '原始 PDF' },
  { id: 'ocr', label: 'OCR 文本' },
  { id: 'structured', label: '结构化阅读' },
] as const

const glyphs = {
  previous: 'm15 5-7 7 7 7',
  next: 'm9 5 7 7-7 7',
  random: 'M3 6h3c4 0 6 12 10 12h5m-4-4 4 4-4 4M3 18h3c4 0 6-12 10-12h5m-4-4 4 4-4 4',
  refresh: 'M20 10a8 8 0 1 0-1.7 7.3M20 4v6h-6',
  share: 'M12 15V3m-4 4 4-4 4 4M5 12v8h14v-8',
  shrink: 'M21 21l-5-5m-5-7H5m13 1a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z',
  enlarge: 'M21 21l-5-5m-6-6H6m2-2v4m10-2a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z',
}

export interface PdfToolbarState {
  view: PdfReadingView
  page: number
  pageCount: number
  pageMax: number
  zoom: string
  canNavigate: boolean
  canGoPrevious: boolean
  canGoNext: boolean
  canGoRandom: boolean
  canZoom: boolean
  canZoomOut: boolean
  canZoomIn: boolean
  canRefresh: boolean
  refreshing: boolean
  canShare: boolean
}

export interface PdfToolbarActions {
  setView: (view: PdfReadingView) => void
  goToPage: (page: number) => void
  previous: () => void
  next: () => void
  random: () => void
  setZoom: (zoom: string) => void
  zoomOut: () => void
  zoomIn: () => void
  refresh: () => void
  share: () => void
}

function ToolButton({ icon, label, text, disabled, onClick }: {
  icon: keyof typeof glyphs; label: string; text?: boolean; disabled?: boolean; onClick: () => void
}) {
  return <button type="button" className="pdf-toolbar-action" aria-label={label} title={text ? undefined : label}
    disabled={disabled} onClick={onClick}>
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.6"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={glyphs[icon]} /></svg>
    {text && label}
  </button>
}

export function PdfReaderToolbar({ state, actions }: { state: PdfToolbarState; actions: PdfToolbarActions }) {
  const toolbar = useRef<HTMLDivElement>(null)
  const tabs = useRef<HTMLDivElement>(null)
  const [expanded, setExpanded] = useState(false)
  const [draft, setDraft] = useState<string | null>(null)
  const pageControls = state.view !== 'structured'
  useEffect(() => { if (toolbar.current) return mountHorizontalToolbar(toolbar.current) }, [])

  function submitPage() {
    if (draft !== null && draft.trim() && Number.isFinite(Number(draft))) {
      actions.goToPage(Math.max(1, Math.min(state.pageMax, Math.round(Number(draft)))))
    }
    setDraft(null)
  }

  function changeTab(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const interval = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!interval && event.key !== 'Home' && event.key !== 'End') return
    event.preventDefault()
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? views.length - 1
      : (index + interval + views.length) % views.length
    actions.setView(views[next]!.id)
    tabs.current?.querySelectorAll('button')[next]?.focus()
  }

  return <div ref={toolbar} className={`horizontal-toolbar pdf-content-toolbar${expanded ? ' details-open' : ''}`}
    role="toolbar" aria-label="阅读工具">
    <div ref={tabs} className="reader-view-tabs" role="tablist" aria-label="阅读方式">
      {views.map(({ id, label }, index) => <button key={id} type="button" role="tab" aria-selected={state.view === id}
        tabIndex={state.view === id ? 0 : -1} onKeyDown={event => changeTab(event, index)} onClick={() => actions.setView(id)}>
        {label}
      </button>)}
    </div>
    {pageControls && <>
      <ToolButton icon="previous" label="上一页" disabled={!state.canGoPrevious} onClick={actions.previous} />
      <input className="page-number-input" aria-label="跳转页码" type="number" min={1} max={state.pageMax} step={1}
        value={draft ?? state.page} disabled={!state.canNavigate} onChange={event => setDraft(event.currentTarget.value)}
        onBlur={submitPage} onKeyDown={event => {
          if (event.key === 'Enter' && !event.nativeEvent.isComposing) { event.preventDefault(); submitPage() }
          if (event.key === 'Escape') { event.preventDefault(); setDraft(null) }
        }} />
      <span className="page-total">/ {state.pageCount || '--'}</span>
      <ToolButton icon="next" label="下一页" disabled={!state.canGoNext} onClick={actions.next} />
    </>}
    <button type="button" className="pdf-tools-toggle" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? '收起工具' : '更多工具'}
    </button>
    <div className="pdf-extra-tools">
      {pageControls && <>
        <ToolButton icon="random" label="随机页" text disabled={!state.canGoRandom} onClick={actions.random} />
        <div className="zoom-controls" role="group" aria-label="页面缩放">
          <ToolButton icon="shrink" label="缩小" disabled={!state.canZoomOut} onClick={actions.zoomOut} />
          <select className="zoom-select" aria-label="缩放比例" value={state.zoom} disabled={!state.canZoom}
            onChange={event => actions.setZoom(event.currentTarget.value)}>
            <option value="page-width">适合宽度</option>
            <option value="page-fit">适合页面</option>
            {PDF_ZOOM_STEPS.map(value => <option key={value} value={value}>{value}%</option>)}
            {/^\d+$/.test(state.zoom) && !PDF_ZOOM_STEPS.some(value => String(value) === state.zoom)
              && <option value={state.zoom}>{state.zoom}%</option>}
          </select>
          <ToolButton icon="enlarge" label="放大" disabled={!state.canZoomIn} onClick={actions.zoomIn} />
        </div>
      </>}
      <ToolButton icon="refresh" label={state.refreshing ? '正在刷新' : '刷新'}
        disabled={!state.canRefresh || state.refreshing} onClick={actions.refresh} />
      {state.canShare && <ToolButton icon="share" label="分享" text onClick={actions.share} />}
    </div>
  </div>
}
