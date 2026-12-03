import React, { useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import type { PageViewport, RenderTask } from 'pdfjs-dist'
import type { TextContent } from 'pdfjs-dist/types/src/display/api'
import type { PdfReaderDocument } from './pdfSegmentDocument'
import { detectPageCrop, FULL_PAGE, type PageCrop } from './pdfPageCrop'
import { getPagePreview } from './pdfPagePreview'
import { PdfTextAnnotationLayer } from './PdfTextAnnotationLayer'
import './pdfViewports.css'

export interface Dimensions { width: number; height: number }
export interface PdfTextSurface {
  pdfId: number
  pageNumber: number
  sourceRevision: string
  textContent: TextContent
  viewport: PageViewport | Pick<PageViewport, 'width' | 'height' | 'rotation'>
  imageAligned?: boolean
  preferOcr?: boolean
  onTextReady?: (root: HTMLElement | null) => void
}
type TextReady = PdfTextSurface['onTextReady']
type RasterViewport = Pick<PageViewport, 'width' | 'height' | 'rotation'>
type DisplayViewport = Pick<PageViewport, 'width' | 'height' | 'rotation' | 'scale'>

interface PageProps extends Dimensions {
  pdfId: number
  page: number
  revision: string
  zoom: string
  frameWidth?: number
  frameHeight?: number
  ownerId?: number
  onTextReady?: TextReady
}

const EMPTY_TEXT: TextContent = { items: [], styles: {}, lang: null }
const POINT_SCALE = 96 / 72

export function pdfPageScale(size: Dimensions, available: Dimensions, zoom: string) {
  return /^\d+$/.test(zoom) ? Math.max(.25, Math.min(4, Number(zoom) / 100)) * POINT_SCALE
    : Math.max(1 / 3, Math.min(available.width / size.width, zoom === 'page-fit' ? available.height / size.height : Infinity, 16 / 3))
}

function PdfRasterPreview({ pdfId, page, revision, width, height, zoom, frameWidth, frameHeight, onViewport, onReady }: PageProps & {
  onViewport: (value: RasterViewport | null) => void
  onReady?: () => void
}) {
  const [retry, setRetry] = useState(0)
  const [image, setImage] = useState('')
  const [natural, setNatural] = useState<Dimensions | null>(null)
  const [error, setError] = useState(false)
  useLayoutEffect(() => {
    const abort = new AbortController()
    let url = ''
    setImage('')
    setNatural(null)
    setError(false)
    void getPagePreview(pdfId, page, revision, abort.signal).then(blob => {
      if (!abort.signal.aborted) setImage(url = URL.createObjectURL(blob))
    }).catch(() => { if (!abort.signal.aborted) setError(true) })
    return () => {
      abort.abort()
      if (url) URL.revokeObjectURL(url)
    }
  }, [pdfId, page, revision, retry])

  const viewport = useMemo(() => {
    if (!natural?.width || !natural.height) return null
    const scale = Math.min(width / natural.width, zoom === 'page-fit' ? height / natural.height : Infinity)
    return { width: natural.width * scale, height: natural.height * scale, rotation: 0 }
  }, [natural, width, height, zoom])
  useLayoutEffect(() => { onViewport(viewport) }, [onViewport, viewport])
  useLayoutEffect(() => () => onViewport(null), [onViewport])
  return <div className="pdf-raster-preview" style={viewport ? { width: viewport.width, height: viewport.height }
    : { width: frameWidth ?? width, minHeight: Math.min(frameHeight ?? height, 300) }}>
    {image && <img src={image} alt={`第 ${page} 页`} onError={() => setError(true)} onLoad={event => {
      const loaded = event.currentTarget
      setNatural({ width: loaded.naturalWidth, height: loaded.naturalHeight })
      onReady?.()
    }} />}
    {error ? <span className="preview-status" role="alert">第 {page} 页加载失败 <button type="button" onClick={() => setRetry(count => count + 1)}>重试</button></span>
      : !viewport && <span className="preview-status" role="status">第 {page} 页加载中…</span>}
  </div>
}

export function PdfCropFrame({ enabled, revision, onCrop, children }: {
  enabled: boolean; revision?: unknown; onCrop?: (crop: PageCrop) => void; children: ReactNode
}) {
  const layer = useRef<HTMLDivElement>(null)
  const measure = useRef<() => void>(() => {})
  const callback = useRef(onCrop)
  const [result, setResult] = useState<{ crop: PageCrop; size: Dimensions } | null>(null)
  useLayoutEffect(() => { callback.current = onCrop }, [onCrop])
  useLayoutEffect(() => {
    const element = layer.current
    if (!enabled || !element) {
      setResult(null)
      callback.current?.(FULL_PAGE)
      return
    }
    let frame = 0
    const read = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const source = element.querySelector<HTMLCanvasElement | HTMLImageElement>('canvas:not([hidden]), img')
        let crop = FULL_PAGE
        if (source) {
          const width = source instanceof HTMLCanvasElement ? source.width : source.naturalWidth
          const height = source instanceof HTMLCanvasElement ? source.height : source.naturalHeight
          if (width && height) {
            const scale = Math.min(1, 800 / width, 1100 / height)
            const sample = document.createElement('canvas')
            sample.width = Math.max(1, Math.round(width * scale))
            sample.height = Math.max(1, Math.round(height * scale))
            try {
              const context = sample.getContext('2d', { willReadFrequently: true })!
              context.drawImage(source, 0, 0, sample.width, sample.height)
              crop = detectPageCrop(context.getImageData(0, 0, sample.width, sample.height).data, sample.width, sample.height)
            } catch { /* An unreadable image keeps its full page. */ }
          }
          setResult({ crop, size: { width: source.clientWidth, height: source.clientHeight } })
        } else setResult(null)
        callback.current?.(crop)
      })
    }
    measure.current = read
    const observer = new ResizeObserver(read)
    observer.observe(element)
    read()
    return () => {
      observer.disconnect()
      cancelAnimationFrame(frame)
      measure.current = () => {}
    }
  }, [enabled, revision])

  let outer: CSSProperties | undefined
  let inner: CSSProperties | undefined
  if (enabled && result?.size.width) {
    const { size, crop } = result
    outer = { width: size.width * (1 - crop.left - crop.right), height: size.height * (1 - crop.top - crop.bottom), overflow: 'hidden' }
    inner = { ...size, transform: `translate(${-size.width * crop.left}px, ${-size.height * crop.top}px)` }
  }
  return <div className={`pdf-page-crop${enabled ? ' is-cropped' : ''}`} style={outer}>
    <div ref={layer} className="pdf-page-crop-layer" style={inner} onLoadCapture={() => measure.current()}>{children}</div>
  </div>
}

interface RenderedProps extends PageProps {
  source: PdfReaderDocument | null
  active: boolean
  canPreview: boolean
  cropEnabled: boolean
  onCrop?: (crop: PageCrop) => void
  onSize?: (size: Dimensions) => void
  onScale?: (percent: number) => void
  onLoadError?: (reason: unknown) => void
  onRendering?: (busy: boolean) => void
  onRendered?: (page: number) => void
  preferOcr?: boolean
}

export function PdfRenderedPage(props: RenderedProps) {
  const { source, pdfId, page, revision, width, height, zoom, canPreview, cropEnabled, ownerId } = props
  const [retry, setRetry] = useState(0)
  const [view, setView] = useState<DisplayViewport | null>(null)
  const [text, setText] = useState<TextContent | null>(null)
  const [previewViewport, setPreviewViewport] = useState<RasterViewport | null>(null)
  const [error, setError] = useState('')
  const canvas = useRef<HTMLCanvasElement>(null)
  const latest = useRef(props)
  const selection = useRef<HTMLElement | null>(null)
  const previousTask = useRef<RenderTask | undefined>(undefined)
  const preview = useRef<{ ready: boolean; release?: () => void }>({ ready: false })
  const sourceRef = useRef<PdfReaderDocument | null>(null)
  const documentKey = useRef('')

  useLayoutEffect(() => { latest.current = props }, [props])
  useLayoutEffect(() => { preview.current = { ready: false } }, [pdfId, page, revision])
  useLayoutEffect(() => {
    if (props.active) latest.current.onTextReady?.(selection.current)
  }, [props.active])
  useLayoutEffect(() => {
    if (props.active && view) latest.current.onScale?.(Math.round(view.scale / POINT_SCALE * 100))
  }, [props.active, view])

  useLayoutEffect(() => {
    const node = canvas.current!
    const abort = new AbortController()
    const { signal } = abort
    const prior = previousTask.current
    let task: RenderTask | undefined
    let release: (() => void) | undefined
    let timer: number | undefined
    let rendering = false
    const key = `${pdfId}:${page}:${revision}`
    // A width or zoom change only rescales the current bitmap until the
    // settled size renders. Clearing the canvas here is what caused the white
    // flash while dragging a dock divider.
    const preserve = Boolean(view) && sourceRef.current === source && documentKey.current === key
    sourceRef.current = source
    documentKey.current = key
    setError('')
    if (!preserve) {
      setView(null)
      setText(null)
    } else if (view) {
      const base = { width: view.width / view.scale, height: view.height / view.scale }
      const scale = pdfPageScale(base, { width, height }, zoom)
      node.style.width = `${base.width * scale}px`
      node.style.height = `${base.height * scale}px`
    }
    if (!source) { latest.current.onRendering?.(false); return }
    const pdfDocument = source
    const delay = preserve && view ? 120 : 0

    function stopRendering() {
      if (!rendering) return
      rendering = false
      latest.current.onRendering?.(false)
    }

    async function render() {
      timer = undefined
      if (signal.aborted) return
      rendering = true
      latest.current.onRendering?.(true)
      try {
        if (prior) await prior.promise.catch(() => undefined)
        if (signal.aborted) return
        // Give the lightweight preview first use of the public tunnel, with a bounded wait.
        if (canPreview && !preview.current.ready) await new Promise<void>(resolve => {
          const waiting = preview.current
          const finish = () => {
            window.clearTimeout(timer)
            signal.removeEventListener('abort', finish)
            if (waiting.release === finish) waiting.release = undefined
            resolve()
          }
          const timer = window.setTimeout(finish, 3000)
          waiting.release = finish
          signal.addEventListener('abort', finish, { once: true })
        })
        if (signal.aborted) return
        const pending = pdfDocument.getPage(page)
        release = () => pdfDocument.releasePage?.(page)
        const pdfPage = await pending
        if (signal.aborted) return
        const base = pdfPage.getViewport({ scale: 1 })
        latest.current.onSize?.({ width: base.width, height: base.height })
        const viewport = pdfPage.getViewport({ scale: pdfPageScale(base, { width, height }, zoom) })
        const pixelRatio = Math.min(devicePixelRatio || 1, 2)
        const renderCanvas = document.createElement('canvas')
        renderCanvas.width = Math.floor(viewport.width * pixelRatio)
        renderCanvas.height = Math.floor(viewport.height * pixelRatio)
        const renderContext = renderCanvas.getContext('2d')
        if (!renderContext) throw new Error('PDF canvas is unavailable')
        task = pdfPage.render({ canvas: renderCanvas, canvasContext: renderContext, viewport,
          transform: pixelRatio === 1 ? undefined : [pixelRatio, 0, 0, pixelRatio, 0, 0] })
        previousTask.current = task
        await task.promise
        if (signal.aborted) return
        // Swap the finished bitmap in one synchronous paint. The visible
        // canvas keeps the previous page scaled by CSS until this point.
        node.width = renderCanvas.width
        node.height = renderCanvas.height
        node.style.width = `${viewport.width}px`
        node.style.height = `${viewport.height}px`
        node.getContext('2d')?.drawImage(renderCanvas, 0, 0)
        setView(viewport)
        latest.current.onRendered?.(page)
        stopRendering()
        try {
          const content = await pdfPage.getTextContent()
          if (!signal.aborted) setText(content)
        } catch { /* A text extraction failure leaves the rendered page visible. */ }
      } catch (reason) {
        if (signal.aborted || (reason as Error | undefined)?.name === 'RenderingCancelledException') return
        const status = (reason as { status?: number } | undefined)?.status
        setError(status ? `页面加载失败（HTTP ${status}）` : '页面加载失败')
        stopRendering()
        latest.current.onLoadError?.(reason)
      }
    }
    if (delay) timer = window.setTimeout(() => { void render() }, delay)
    else void render()
    return () => {
      if (timer) window.clearTimeout(timer)
      abort.abort()
      task?.cancel()
      if (task) void task.promise.catch(() => undefined).then(() => release?.())
      else release?.()
      stopRendering()
    }
  }, [source, pdfId, page, revision, width, height, zoom, canPreview, retry])

  function textReady(root: HTMLElement | null) {
    selection.current = root
    if (latest.current.active) latest.current.onTextReady?.(root)
  }

  return <PdfCropFrame enabled={cropEnabled} revision={view} onCrop={props.onCrop}>
    {!view && canPreview && <PdfRasterPreview {...props} onViewport={setPreviewViewport} onReady={() => {
      preview.current.ready = true
      preview.current.release?.()
    }} />}
    <canvas ref={canvas} hidden={!view} className="continuous-canvas" />
    <PdfTextAnnotationLayer key={JSON.stringify([pdfId, page, revision, ownerId])}
      pdfId={pdfId} pageNumber={page} sourceRevision={revision} textContent={text ?? EMPTY_TEXT}
      viewport={view ? text && view : previewViewport} imageAligned={!view} preferOcr={props.preferOcr}
      ownerId={ownerId} onTextReady={textReady} />
    {error ? <div className="page-status" role="alert">{error} <button type="button" onClick={() => setRetry(count => count + 1)}>重试</button></div>
      : !view && !canPreview && <div className="page-status" role="status">第 {page} 页加载中…</div>}
  </PdfCropFrame>
}
