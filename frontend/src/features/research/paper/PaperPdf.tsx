import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import * as pdfjs from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { errorMessage, http } from '@/api/httpErrors'
import './paperPdf.css'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

interface Block { b: [number, number, number, number]; en: string; zh: string | null }
interface Translation { pages: Array<{ blocks: Block[] }> }
interface Page { width: number; height: number; blocks: Block[] }
interface LoadedPdf { document: pdfjs.PDFDocumentProxy; url: string; pages: Page[]; translated: boolean }
interface Props { paper: string; title: string; src?: string }

export default function PaperPdf(props: Props) {
  return <PdfDocument key={JSON.stringify([props.paper, props.src])} {...props} />
}

function PdfDocument({ paper, title, src }: Props) {
  const [loaded, setLoaded] = useState<LoadedPdf>()
  const [error, setError] = useState('')
  const [columnWidth, setColumnWidth] = useState(0)
  const firstColumn = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const request = new AbortController()
    const base = `/paper-research/papers/${encodeURIComponent(paper)}`
    const options = { timeout: 30_000, signal: request.signal }
    let task: pdfjs.PDFDocumentLoadingTask | undefined
    let objectUrl: string | undefined
    async function load() {
      const [file, translation] = await Promise.all([
        http.get<Blob>(src || `${base}/pdf`, { ...options, responseType: 'blob' }).then(response => response.data),
        src ? null : http.get<Translation>(`${base}/zh`, options).then(response => response.data).catch(() => null),
      ])
      const bytes = new Uint8Array(await file.arrayBuffer())
      request.signal.throwIfAborted()
      task = pdfjs.getDocument({ data: bytes })
      const document = await task.promise
      const pages = await Promise.all(Array.from({ length: document.numPages }, async (_, index) => {
        const page = await document.getPage(index + 1)
        const { width, height } = page.getViewport({ scale: 1 })
        return { width, height, blocks: (translation?.pages?.[index]?.blocks ?? []).filter(block => block.zh !== '') }
      }))
      request.signal.throwIfAborted()
      objectUrl = URL.createObjectURL(new Blob([file], { type: 'application/pdf' }))
      setLoaded({ document, pages, url: objectUrl, translated: Boolean(translation) })
    }
    void load().catch(reason => { if (!request.signal.aborted) setError(errorMessage(reason)) })
    return () => {
      request.abort()
      if (task) void task.destroy().catch(() => {})
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [paper, src])

  useLayoutEffect(() => {
    const column = firstColumn.current
    if (!column || !loaded) return
    const update = () => setColumnWidth(column.clientWidth)
    const observer = new ResizeObserver(update)
    observer.observe(column)
    update()
    return () => observer.disconnect()
  }, [loaded])

  if (error) return <p role="alert">论文加载失败：{error}</p>
  if (!loaded) return <p role="status">论文加载中…</p>
  const scale = columnWidth && loaded.pages[0] ? columnWidth / loaded.pages[0].width : 1
  return <section className="paper-pdf" data-solo={Boolean(src)} aria-label={title || '论文 PDF'}>
    <header className="paper-pdf-head">
      {!src && <><span>原文</span><span>中文{loaded.translated ? '' : '（还没翻译）'}</span></>}
      <a href={loaded.url} target="_blank" rel="noopener">原版 PDF</a>
    </header>
    {loaded.pages.map((page, index) => <PdfPage key={index} page={page} index={index} scale={scale}
      document={loaded.document} firstColumn={index === 0 ? firstColumn : undefined} showTranslation={!src} />)}
  </section>
}

function PdfPage({ document, page, index, scale, firstColumn, showTranslation }: {
  document: pdfjs.PDFDocumentProxy; page: Page; index: number; scale: number
  firstColumn?: React.Ref<HTMLDivElement>; showTranslation: boolean
}) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const text = useRef<HTMLDivElement>(null)
  const [visible, setVisible] = useState(false)
  const [hover, setHover] = useState<number>()
  const [tops, setTops] = useState<number[]>([])
  const [height, setHeight] = useState(0)
  const [error, setError] = useState('')

  useEffect(() => {
    const element = canvas.current
    if (!element) return
    if (typeof IntersectionObserver === 'undefined') { setVisible(true); return }
    const observer = new IntersectionObserver(([entry]) => setVisible(Boolean(entry?.isIntersecting)),
      { rootMargin: '600px 0px' })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const element = canvas.current
    if (!element || !visible) return
    let cancelled = false
    let rendering: pdfjs.RenderTask | undefined
    void document.getPage(index + 1).then(async pdfPage => {
      if (cancelled) return
      const viewport = pdfPage.getViewport({ scale: scale * (window.devicePixelRatio || 1) })
      element.width = Math.ceil(viewport.width)
      element.height = Math.ceil(viewport.height)
      rendering = pdfPage.render({ canvas: element, viewport })
      await rendering.promise
      if (!cancelled) setError('')
    }).catch(error => { if (!cancelled) setError(errorMessage(error)) })
    return () => { cancelled = true; rendering?.cancel() }
  }, [document, index, scale, visible])

  useLayoutEffect(() => {
    const column = text.current
    if (!column || !page.blocks.length) return
    const segments = Array.from(column.querySelectorAll<HTMLElement>('.paper-pdf-segment'))
    function measure() {
      let bottom = 0
      const latest = page.blocks.map((block, index) => {
        const top = Math.max(block.b[1] * scale, bottom ? bottom + 6 : 0)
        bottom = top + (segments[index]?.offsetHeight ?? 0)
        return top
      })
      setTops(latest)
      setHeight(bottom)
    }
    const observer = new ResizeObserver(measure)
    for (const segment of segments) observer.observe(segment)
    measure()
    return () => observer.disconnect()
  }, [page, scale])

  const focus = (block: number) => ({ onMouseEnter: () => setHover(block), onMouseLeave: () => setHover(undefined) })
  return <div className="paper-pdf-row" data-n={index} style={{ '--translated-height': `${height}px` } as React.CSSProperties}>
    <div ref={firstColumn} className="paper-pdf-page" style={{ height: page.height * scale }}>
      <canvas ref={canvas} aria-label={`第 ${index + 1} 页`} />
      {error && <p className="paper-pdf-page-error" role="alert">此页加载失败：{error}</p>}
      {page.blocks.map(({ b: [left, top, right, bottom] }, block) =>
        <div key={block} className="paper-pdf-hit" data-current={hover === block}
          style={{ left: left * scale - 2, top: top * scale - 2,
            width: (right - left) * scale + 4, height: (bottom - top) * scale + 4 }} {...focus(block)} />)}
      <span className="paper-pdf-page-no">{index + 1}</span>
    </div>
    {showTranslation && <div className="paper-pdf-zh" ref={text}>
      {page.blocks.map((block, position) => <p key={position} className="paper-pdf-segment"
        style={{ top: tops[position] ?? block.b[1] * scale }} data-raw={block.zh == null}
        data-current={hover === position} {...focus(position)}>{block.zh ?? block.en}</p>)}
    </div>}
  </div>
}
