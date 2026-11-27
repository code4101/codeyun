import React, { useCallback, useLayoutEffect, useRef } from 'react'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import './liveAnnotationViewport.css'

type Size = { width: string; height: string }

export interface LiveAnnotationSurface {
  target: HTMLDivElement
  size: Size
  content: Size & { transform: string; transformOrigin: string }
  panReady: boolean
  panning: boolean
  control: boolean
  source: string
  placeholder: string
  error: string
  bind(viewport: HTMLDivElement | null, wrap: HTMLDivElement | null, canvas: HTMLCanvasElement | null): void
  bindImage(image: HTMLImageElement | null): void
  layout(): void
  wheel(event: WheelEvent): void
  mouseDown(event: MouseEvent): void
  contextMenu(event: MouseEvent): void
  pointerDown(event: PointerEvent): void
  pointerMove(event: PointerEvent): void
  pointerUp(event: PointerEvent): void
  pointerCancel(event: PointerEvent): void
  pointerLeave(event: PointerEvent): void
  load(): void
  fail(): void
}

export default function LiveAnnotationViewport({ surface }: { surface: LiveAnnotationSurface }) {
  const viewportRef = useRef<HTMLDivElement>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const imageRef = useRef<HTMLImageElement | null>(null)
  const { bind, bindImage, layout, wheel, mouseDown, size, content, panReady, panning, source, placeholder, error } = surface
  const attachImage = useCallback((image: HTMLImageElement | null) => {
    if (!image) imageRef.current?.removeAttribute('src')
    imageRef.current = image
    bindImage(image)
  }, [bindImage])

  useLayoutEffect(() => {
    const viewport = viewportRef.current
    const wrap = wrapRef.current
    const canvas = canvasRef.current
    if (!viewport || !wrap || !canvas) return
    bind(viewport, wrap, canvas)
    const removeContextSurface = registerContextMenuSurface(canvas)
    viewport.addEventListener('wheel', wheel, { passive: false })
    viewport.addEventListener('mousedown', mouseDown, true)
    const observer = new ResizeObserver(layout)
    observer.observe(wrap)
    return () => {
      observer.disconnect()
      removeContextSurface()
      viewport.removeEventListener('wheel', wheel)
      viewport.removeEventListener('mousedown', mouseDown, true)
      bind(null, null, null)
    }
  }, [bind, layout, wheel, mouseDown])

  useLayoutEffect(() => { layout() }, [layout, size.width, size.height])

  return <div ref={viewportRef} style={size}
    className={`live-viewport${panning ? ' is-panning' : panReady ? ' is-pan-ready' : ''}`}>
    <div className="live-stage-workspace" style={size}>
      <div ref={wrapRef} className={`image-wrap${surface.control ? ' is-control-enabled' : ''}`} style={content}>
        {source ? <img ref={attachImage} className="stream-image" src={source} style={size} alt="凡修云手机窗口"
          draggable={false} onLoad={surface.load} onError={surface.fail} />
          : <div className="paused-placeholder">{placeholder}</div>}
        <canvas ref={canvasRef} className="overlay-canvas" onContextMenu={event => {
          event.preventDefault()
          surface.contextMenu(event.nativeEvent)
        }} onPointerDown={event => surface.pointerDown(event.nativeEvent)}
        onPointerMove={event => surface.pointerMove(event.nativeEvent)}
        onPointerUp={event => surface.pointerUp(event.nativeEvent)}
        onPointerCancel={event => surface.pointerCancel(event.nativeEvent)}
        onLostPointerCapture={event => surface.pointerCancel(event.nativeEvent)}
        onPointerLeave={event => surface.pointerLeave(event.nativeEvent)} />
        {error && <div className="stream-error">{error}</div>}
      </div>
    </div>
  </div>
}
