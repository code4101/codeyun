import React, { useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react'
import type { PdfReaderDocument } from './pdfSegmentDocument'
import { FULL_PAGE, type PageCrop } from './pdfPageCrop'
import { PdfRenderedPage, pdfPageScale, type Dimensions } from './PdfRenderedPage'
import { spreadStart } from '../library/readerSpread'

export interface PdfViewportProps {
  pdfId: number
  revision: string
  page: number
  ownerId?: number
  onTextReady: (root: HTMLElement | null) => void
}

export interface PdfRenderCallbacks {
  onScale: (percent: number) => void
  onLoadError: (reason: unknown) => void
}

const DEFAULT_PAGE = { width: 612, height: 792 }

function useAvailableSize(root: RefObject<HTMLDivElement | null>, columns: number, horizontal: number, vertical: number,
  initial: Dimensions, afterResize?: () => void, minimum = 240) {
  const [size, setSize] = useState(initial)
  const callback = useRef(afterResize)
  useLayoutEffect(() => { callback.current = afterResize }, [afterResize])
  useLayoutEffect(() => {
    const node = root.current!
    let before: Dimensions | undefined
    const read = () => {
      const next = {
        width: Math.max(minimum, (node.clientWidth - horizontal - 16 * (columns - 1)) / columns),
        height: Math.max(minimum, node.clientHeight - vertical),
      }
      if (next.width === before?.width && next.height === before.height) return
      before = next
      callback.current?.()
      setSize(next)
    }
    const observer = new ResizeObserver(read)
    observer.observe(node)
    read()
    return () => observer.disconnect()
  }, [root, columns, horizontal, vertical, minimum])
  return size
}

export interface ContinuousViewportProps extends PdfViewportProps, PdfRenderCallbacks {
  source: PdfReaderDocument | null
  start: number
  end: number
  zoom: string
  cropEnabled: boolean
  canPreview: boolean
  pageSize?: Dimensions
  scrollRequest?: { page: number } | null
  onPage: (page: number) => void
}

function sameCrop(a: PageCrop, b: PageCrop) {
  return a.left === b.left && a.right === b.right && a.top === b.top && a.bottom === b.bottom
}

export function PdfContinuousViewport(props: ContinuousViewportProps) {
  const { source, pdfId, revision, start, end, page, pageSize, zoom, cropEnabled, canPreview,
    ownerId, onTextReady, onScale, onLoadError, scrollRequest, onPage } = props
  const root = useRef<HTMLDivElement>(null)
  const [near, setNear] = useState(() => new Set<number>())
  const [crops, setCrops] = useState<Record<number, PageCrop>>({})
  const [sizes, setSizes] = useState<Record<number, Dimensions>>({})
  const pageNow = useRef(page)
  const needsResizePosition = useRef(false)
  const sizingAnchor = useRef<{ element: HTMLElement; top: number } | null>(null)
  const frame = useRef(0)
  const available = useAvailableSize(root, 1, 48, 24, { width: 700, height: 700 }, () => { needsResizePosition.current = true })
  const pages = useMemo(() => Array.from({ length: Math.max(0, end - start + 1) }, (_, i) => start + i), [start, end])

  function pageElement(number: number) {
    return root.current?.querySelector<HTMLElement>(`[data-page="${number}"]`)
  }

  function scrollTo(number: number) {
    const view = root.current
    const element = pageElement(number)
    if (view && element) view.scrollTop += element.getBoundingClientRect().top - view.getBoundingClientRect().top - 12
  }

  useLayoutEffect(() => { pageNow.current = page }, [page])
  useLayoutEffect(() => {
    setSizes({})
    setCrops({})
  }, [pdfId, revision])
  useLayoutEffect(() => {
    const view = root.current!
    setNear(new Set())
    const observer = new IntersectionObserver(entries => {
      setNear(previous => {
        const next = new Set(previous)
        for (const entry of entries) {
          const number = Number((entry.target as HTMLElement).dataset.page)
          if (entry.isIntersecting) next.add(number)
          else next.delete(number)
        }
        return next
      })
    }, { root: view, rootMargin: '800px 0px' })
    view.querySelectorAll('[data-page]').forEach(element => observer.observe(element))
    scrollTo(Math.max(start, Math.min(end, pageNow.current)))
    return () => {
      observer.disconnect()
      cancelAnimationFrame(frame.current)
    }
  }, [start, end, pdfId, revision])
  useLayoutEffect(() => { scrollTo(pageNow.current) }, [zoom, cropEnabled])
  useLayoutEffect(() => {
    if (needsResizePosition.current) {
      needsResizePosition.current = false
      scrollTo(pageNow.current)
    }
  }, [available])
  useLayoutEffect(() => { if (scrollRequest) scrollTo(scrollRequest.page) }, [scrollRequest])
  useLayoutEffect(() => {
    const anchor = sizingAnchor.current
    const view = root.current
    if (view && anchor?.element.isConnected) view.scrollTop += anchor.element.getBoundingClientRect().top - anchor.top
    sizingAnchor.current = null
  }, [sizes, crops])

  function rememberAnchor() {
    const element = pageElement(pageNow.current)
    if (!sizingAnchor.current && element) sizingAnchor.current = { element, top: element.getBoundingClientRect().top }
  }

  function handleScroll() {
    cancelAnimationFrame(frame.current)
    frame.current = requestAnimationFrame(() => {
      const view = root.current
      if (!view || !view.clientHeight) return
      const top = view.getBoundingClientRect().top + Math.min(100, view.clientHeight / 4)
      const current = Array.from(view.querySelectorAll<HTMLElement>('[data-page]'))
        .find(element => element.getBoundingClientRect().bottom > top)
      if (current) onPage(Number(current.dataset.page))
    })
  }

  return <div ref={root} className="pdf-continuous-scroll" onScroll={handleScroll}>
    {pages.map(number => {
      const size = sizes[number] ?? pageSize ?? DEFAULT_PAGE
      const scale = pdfPageScale(size, available, zoom)
      const crop = cropEnabled ? crops[number] ?? FULL_PAGE : FULL_PAGE
      const selected = number === page
      const textReady = selected ? onTextReady : undefined
      const setCrop = (next: PageCrop) => {
        if (sameCrop(crop, next)) return
        rememberAnchor()
        setCrops(previous => sameCrop(previous[number] ?? FULL_PAGE, next) ? previous : { ...previous, [number]: next })
      }
      const width = size.width * scale * (1 - crop.left - crop.right)
      const height = size.height * scale * (1 - crop.top - crop.bottom)
      return <section key={number} data-page={number} className="continuous-page" style={{ width, height }} aria-label={`第 ${number} 页`}>
        {near.has(number) && <PdfRenderedPage source={source} pdfId={pdfId} page={number} revision={revision} {...available}
          zoom={zoom} active={selected} canPreview={canPreview} cropEnabled={cropEnabled} ownerId={ownerId}
          onCrop={setCrop} onSize={next => {
            if (sizes[number]?.width === next.width && sizes[number]?.height === next.height) return
            rememberAnchor()
            setSizes(previous => ({ ...previous, [number]: next }))
          }} onTextReady={textReady} onScale={onScale} onLoadError={onLoadError} />}
      </section>
    })}
  </div>
}

interface FixedViewportProps extends PdfViewportProps, PdfRenderCallbacks {
  source: PdfReaderDocument | null
  canPreview: boolean
  cropEnabled: boolean
}

export function PdfSingleViewport({ source, pdfId, revision, page, canPreview, cropEnabled, ownerId,
  onTextReady, onScale, onLoadError, onRendering, onRendered, preferOcr }: FixedViewportProps & {
  onRendering: (busy: boolean) => void
  onRendered: (page: number) => void
  preferOcr: boolean
}) {
  const root = useRef<HTMLDivElement>(null)
  const size = useAvailableSize(root, 1, 56, 56, { width: 700, height: 800 }, undefined, 320)
  return <div ref={root} className="pdf-page-scroll">
    <div className="pdf-page-shell" aria-label={`第 ${page} 页`}>
      <PdfRenderedPage key={page} source={source} pdfId={pdfId} page={page} revision={revision} {...size} zoom="page-fit"
        active canPreview={canPreview} cropEnabled={cropEnabled} ownerId={ownerId} preferOcr={preferOcr}
        onTextReady={onTextReady} onScale={onScale} onLoadError={onLoadError} onRendered={onRendered} onRendering={onRendering} />
    </div>
  </div>
}

export function PdfFacingViewport({ source, pdfId, revision, page, total, canPreview, cropEnabled, ownerId,
  onTextReady, onScale, onLoadError }: FixedViewportProps & { total: number }) {
  const root = useRef<HTMLDivElement>(null)
  const size = useAvailableSize(root, 2, 40, 32, { width: 700, height: 800 })
  const first = spreadStart(page - 1, 2) + 1
  return <div ref={root} className="pdf-facing-pages" aria-label="双页阅读">
    {[first, first + 1].filter(number => number <= (source?.numPages ?? total)).map(number => <div key={number} className="facing-page" aria-label={`第 ${number} 页`}>
      <PdfRenderedPage source={source} pdfId={pdfId} page={number} revision={revision} {...size} zoom="page-fit"
        active={number === page} canPreview={canPreview} cropEnabled={cropEnabled} ownerId={ownerId}
        onTextReady={onTextReady} onScale={onScale} onLoadError={onLoadError} />
    </div>)}
  </div>
}

