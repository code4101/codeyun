import { useEffect, useRef, useState } from 'react'
import type { PDFDocumentProxy, RenderTask } from 'pdfjs-dist'
import { openOfflinePdf } from './pdf'

export default function OfflinePdfPage({ source, section, zoom, visible }: {
  source: Blob; section: number; zoom: number; visible: boolean
}) {
  const viewport = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const rendering = useRef<RenderTask | undefined>(undefined)
  const [pdf, setPdf] = useState<PDFDocumentProxy>()
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading')
  const [width, setWidth] = useState(0)

  useEffect(() => {
    let active = true
    let opened: PDFDocumentProxy | undefined
    void openOfflinePdf(source).then(value => {
      if (active) { opened = value; setPdf(value) }
      else void value.destroy().catch(() => undefined)
    }, () => { if (active) setStatus('failed') })
    return () => {
      active = false
      rendering.current?.cancel()
      void opened?.destroy().catch(() => undefined)
    }
  }, [source])

  useEffect(() => {
    const element = viewport.current
    if (!visible || !element) return
    const measure = () => { if (element.clientWidth) setWidth(element.clientWidth) }
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    measure()
    return () => observer.disconnect()
  }, [visible])

  useEffect(() => {
    const element = canvas.current
    if (!pdf || !visible || !width || !element) return
    let active = true
    let task: RenderTask | undefined
    async function paint(document: PDFDocumentProxy, target: HTMLCanvasElement) {
      const previous = rendering.current
      previous?.cancel()
      await previous?.promise.catch(() => undefined)
      if (!active) return
      setStatus('loading')
      const page = await document.getPage(section + 1)
      if (!active) return
      const ratio = window.devicePixelRatio || 1
      const fitted = page.getViewport({ scale: Math.max(200, width - 32) / page.getViewport({ scale: 1 }).width * zoom })
      target.width = Math.ceil(fitted.width * ratio)
      target.height = Math.ceil(fitted.height * ratio)
      target.style.width = `${fitted.width}px`
      target.style.height = `${fitted.height}px`
      task = page.render({ canvas: target, viewport: fitted, transform: ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0] })
      rendering.current = task
      await task.promise
      if (active) setStatus('ready')
    }
    void paint(pdf, element).catch(error => {
      if (active && error?.name !== 'RenderingCancelledException') setStatus('failed')
    })
    return () => { active = false; task?.cancel() }
  }, [pdf, section, zoom, width, visible])

  return <div ref={viewport} className="pdf-viewport" hidden={!visible}>
    {status === 'loading' && <span role="status">正在渲染第 {section + 1} 页…</span>}
    {status === 'failed' && <p role="alert">PDF 页面渲染失败，请重新下载该书</p>}
    <canvas ref={canvas} aria-label={`PDF 第 ${section + 1} 页`} />
  </div>
}
