import React, { useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { errorMessage } from '@/api/httpErrors'
import type { LibraryAnnotation } from '@/api/libraryAnnotations'
import { BookshelfDialog } from '../library/BookshelfDialog'
import type { PdfTextSurface } from './PdfRenderedPage'
import { createPdfTextAnnotationController, EMPTY_ANNOTATION_VIEW, type AnnotationView } from './pdfTextAnnotationController'
import './pdfTextAnnotations.css'

type Dialog = { kind: 'create'; quote: NonNullable<AnnotationView['selection']> }
  | { kind: 'edit' | 'delete'; annotation: LibraryAnnotation }

export function PdfTextAnnotationLayer(props: Omit<PdfTextSurface, 'viewport'> & { viewport: PdfTextSurface['viewport'] | null; ownerId?: number }) {
  const { pdfId, pageNumber, sourceRevision, ownerId, textContent, viewport, imageAligned, preferOcr, onTextReady } = props
  const root = useRef<HTMLDivElement>(null)
  const toolbar = useRef<HTMLDivElement>(null)
  const controller = useRef<ReturnType<typeof createPdfTextAnnotationController> | null>(null)
  const ready = useRef(onTextReady)
  const lastTextRoot = useRef<HTMLElement | null>(null)
  const [view, setView] = useState(EMPTY_ANNOTATION_VIEW)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState(false)
  const submitBusy = useRef(false)
  const [error, setError] = useState('')
  const formId = useId()
  const selected = Boolean(onTextReady)
  const overlayHost = root.current?.closest('.reader-immersion-root') ?? document.body

  useLayoutEffect(() => { ready.current = onTextReady }, [onTextReady])
  useLayoutEffect(() => {
    const current = createPdfTextAnnotationController(root.current!, () => toolbar.current,
      { pdfId, pageNumber, sourceRevision }, ownerId, setView, textRoot => {
        lastTextRoot.current = textRoot
        ready.current?.(textRoot)
      })
    controller.current = current
    return () => { controller.current = null; current.dispose() }
  }, [pdfId, pageNumber, sourceRevision, ownerId])
  useLayoutEffect(() => {
    controller.current?.configure(viewport ? { pdfId, pageNumber, sourceRevision, textContent, viewport, imageAligned, preferOcr } : null)
  }, [pdfId, pageNumber, sourceRevision, ownerId, textContent, viewport, imageAligned, preferOcr])
  useLayoutEffect(() => { if (selected && lastTextRoot.current) ready.current?.(lastTextRoot.current) }, [selected])
  useLayoutEffect(() => { controller.current?.position() }, [view.selection, view.rects, dialog])

  function open(next: Dialog) {
    if (submitBusy.current) return
    setDialog(next)
    setComment(next.kind === 'edit' ? next.annotation.comment_text : '')
    setError('')
  }

  async function submit(action: Dialog, value: string) {
    const current = controller.current
    if (!current || submitBusy.current) return
    submitBusy.current = true
    setBusy(true)
    setError('')
    try {
      if (action.kind === 'create') await current.create(action.quote, value)
      else if (action.kind === 'edit') await current.update(action.annotation, value)
      else await current.remove(action.annotation)
      if (controller.current === current) setDialog(null)
    } catch (reason) {
      if (controller.current === current) setError(errorMessage(reason))
    } finally {
      submitBusy.current = false
      if (controller.current === current) setBusy(false)
    }
  }

  return <>
    <div ref={root} className="pdf-text-annotation-layer textLayer" hidden={!viewport} data-context-menu-native=""
      onDragStart={event => event.preventDefault()} onKeyUp={() => controller.current?.showSelection()}
      onClick={event => {
        const current = controller.current
        const annotation = current?.annotationAt(event.target)
        if (annotation && current?.canEditSelection()) open({ kind: 'edit', annotation })
      }} onContextMenu={event => {
        const current = controller.current
        const annotation = current?.annotationAt(event.target)
        if (annotation) {
          event.preventDefault()
          open({ kind: 'delete', annotation })
        } else if (current?.showSelection()) event.preventDefault()
      }} />
    {view.rects.length > 0 && <svg className="pdf-selection-paint" aria-hidden="true">
      {view.rects.map(({ x, y, width, height }, index) => <rect key={index} x={x} y={y} width={width} height={height} />)}
    </svg>}
    {view.status !== 'idle' && <div className="pdf-ocr-status">
      {view.status === 'loading' ? <span>文字层加载中…</span>
        : <button type="button" onClick={() => controller.current?.retry()}>文字层加载失败，重试</button>}
    </div>}
    {error && !dialog && <div className="pdf-annotation-error" role="alert">{error}</div>}
    {view.selection && !dialog && createPortal(<div ref={toolbar} className="pdf-selection-toolbar"
      role="toolbar" aria-label="PDF 文本批注" onPointerDown={event => event.preventDefault()}
      onMouseDown={event => event.preventDefault()}>
      <button type="button" disabled={busy} onClick={() => { if (view.selection) void submit({ kind: 'create', quote: view.selection }, '') }}>高亮</button>
      <button type="button" disabled={busy} onClick={() => { if (view.selection) open({ kind: 'create', quote: view.selection }) }}>批注</button>
    </div>, overlayHost)}
    {dialog && createPortal(<BookshelfDialog title={dialog.kind === 'delete' ? '删除批注' : dialog.kind === 'edit' ? '编辑批注' : '添加批注'}
      width={420} busy={busy} error={error} onClose={() => setDialog(null)} actions={<>
        <button type="button" disabled={busy} onClick={() => setDialog(null)}>取消</button>
        <button type="submit" form={formId} disabled={busy} className="primary">{dialog.kind === 'delete' ? '删除' : '保存'}</button>
      </>}>
      <form id={formId} className="bookshelf-dialog-form" onSubmit={event => { event.preventDefault(); void submit(dialog, comment) }}>
        {dialog.kind === 'delete' ? <p>{dialog.annotation.comment_text ? '删除这条高亮和批注？' : '删除这处高亮？'}</p>
          : <label>{dialog.kind === 'edit' ? '批注内容（留空则保留为纯高亮）' : '写下批注'}
            <textarea value={comment} rows={4} onChange={event => setComment(event.currentTarget.value)} />
          </label>}
      </form>
    </BookshelfDialog>, overlayHost)}
  </>
}
