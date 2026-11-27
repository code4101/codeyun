import React, { useEffect, useLayoutEffect, useRef, useState, type PointerEvent } from 'react'
import { AnnotationDialog } from './AnnotationDialog'
import type { AnnotationImageCompare } from './annotationControls'
import { canvasPoint, imageSize, normalizedPoint, paintCompareCanvas, type ComparePoint, type CompareRect,
  type CompareView } from './imageCompareCanvas'
import './imageCompareDialog.css'

const sides = ['saved', 'live'] as const
const titles = { saved: '截图', live: '直播帧' }
type Side = typeof sides[number]
type Images = Record<Side, HTMLImageElement>
type Drag =
  | { mode: 'pan'; pointerId: number; start: ComparePoint; view: CompareView }
  | { mode: 'rect'; pointerId: number; rect: CompareRect }

async function decode(source: string) {
  const image = new Image()
  image.src = source
  try { await image.decode() } catch { throw new Error('图片加载失败') }
  return image
}

export default function ImageCompareDialog({ request, close }: { request: AnnotationImageCompare; close: () => void }) {
  const [result, setResult] = useState<{ images: Images } | { error: string } | null>(null)
  const images = result && 'images' in result ? result.images : undefined
  const error = result && 'error' in result ? result.error : null
  const canvases = useRef<Record<Side, HTMLCanvasElement | null>>({ saved: null, live: null })
  const canvasState = useRef<{
    view: CompareView; crosshair: ComparePoint | null; rects: CompareRect[]; drag: Drag | null; space: boolean
  }>({ view: { scale: 1, offsetX: 0, offsetY: 0 }, crosshair: null, rects: [], drag: null, space: false })

  useEffect(() => {
    const pending = new AbortController()
    void (async () => {
      try {
        const source = await request.load(pending.signal)
        if (pending.signal.aborted) return
        const [saved, live] = await Promise.all([decode(source.saved), decode(source.live)])
        if (!pending.signal.aborted) setResult({ images: { saved, live } })
      } catch (reason) {
        if (!pending.signal.aborted) setResult({ error: reason instanceof Error ? reason.message : '请求失败' })
      }
    })()
    return () => pending.abort()
  }, [request])

  function paint() {
    const { view, crosshair, rects, drag } = canvasState.current
    for (const side of sides) {
      const canvas = canvases.current[side]
      if (canvas) paintCompareCanvas(canvas, images?.[side], view, crosshair, rects, drag?.mode === 'rect' ? drag.rect : undefined)
    }
  }

  function reset() {
    const canvas = canvases.current.saved
    if (images && canvas) {
      const { width, height } = imageSize(images.saved)
      const scale = Math.min(canvas.width / width, canvas.height / height)
      const state = canvasState.current
      state.view = { scale, offsetX: (canvas.width - width * scale) / 2, offsetY: (canvas.height - height * scale) / 2 }
      state.crosshair = { x: 0.5, y: 0.5 }
    }
    paint()
  }

  useLayoutEffect(() => {
    reset()
    const active = sides.flatMap(side => canvases.current[side] ?? [])
    function wheel(event: WheelEvent) {
      const canvas = event.currentTarget
      if (!(canvas instanceof HTMLCanvasElement)) return
      event.preventDefault()
      const point = canvasPoint(canvas, event)
      const state = canvasState.current
      const view = state.view
      const scale = Math.max(0.08, Math.min(8, view.scale * (event.deltaY > 0 ? 0.9 : 1.1)))
      state.view = {
        scale,
        offsetX: point.x - ((point.x - view.offsetX) / view.scale) * scale,
        offsetY: point.y - ((point.y - view.offsetY) / view.scale) * scale,
      }
      paint()
    }
    for (const canvas of active) canvas.addEventListener('wheel', wheel, { passive: false })
    return () => { for (const canvas of active) canvas.removeEventListener('wheel', wheel) }
  }, [images, error])

  useEffect(() => {
    function holdSpace(event: KeyboardEvent) {
      if (event.code === 'Space' && !(event.target instanceof HTMLButtonElement)) {
        canvasState.current.space = true
        event.preventDefault()
      }
    }
    function releaseSpace(event?: KeyboardEvent) {
      if (!event || event.code === 'Space') canvasState.current.space = false
    }
    const blur = () => releaseSpace()
    window.addEventListener('keydown', holdSpace)
    window.addEventListener('keyup', releaseSpace)
    window.addEventListener('blur', blur)
    return () => {
      window.removeEventListener('keydown', holdSpace)
      window.removeEventListener('keyup', releaseSpace)
      window.removeEventListener('blur', blur)
    }
  }, [])

  function pointerDown(event: PointerEvent<HTMLCanvasElement>, side: Side) {
    const image = images?.[side]
    const state = canvasState.current
    if (!image || state.drag) return
    const canvas = event.currentTarget
    const point = normalizedPoint(canvasPoint(canvas, event), image, state.view)
    canvas.setPointerCapture(event.pointerId)
    event.preventDefault()
    state.crosshair = point
    if (event.shiftKey || event.button === 1 || state.space) {
      state.drag = { mode: 'pan', pointerId: event.pointerId, start: { x: event.clientX, y: event.clientY }, view: state.view }
    } else {
      const rect = { ...point, w: 0, h: 0 }
      state.rects.push(rect)
      state.drag = { mode: 'rect', pointerId: event.pointerId, rect }
    }
    paint()
  }

  function pointerMove(event: PointerEvent<HTMLCanvasElement>, side: Side) {
    const state = canvasState.current
    const drag = state.drag
    if (drag && drag.pointerId !== event.pointerId) return
    if (drag?.mode === 'pan') {
      state.view = {
        ...state.view,
        offsetX: drag.view.offsetX + event.clientX - drag.start.x,
        offsetY: drag.view.offsetY + event.clientY - drag.start.y,
      }
    } else {
      const image = images?.[side]
      if (!image) return
      const point = normalizedPoint(canvasPoint(event.currentTarget, event), image, state.view)
      state.crosshair = point
      if (drag?.mode === 'rect') {
        drag.rect.w = point.x - drag.rect.x
        drag.rect.h = point.y - drag.rect.y
      }
    }
    paint()
  }

  function pointerEnd(event: PointerEvent<HTMLCanvasElement>) {
    const state = canvasState.current
    const drag = state.drag
    if (drag?.pointerId !== event.pointerId) return
    if (drag.mode === 'rect') {
      const { width, height } = imageSize(images?.saved)
      if (event.type === 'pointercancel' || (Math.abs(drag.rect.w) * width < 3 && Math.abs(drag.rect.h) * height < 3)) {
        state.rects = state.rects.filter(rect => rect !== drag.rect)
      }
    }
    state.drag = null
    paint()
  }

  return <AnnotationDialog title="图片对比" width="min(96vw, 1320px)" close={close}>
    <div className="image-compare-dialog" aria-busy={!result}>
      {error ? <div role="alert" className="image-compare-error">{error}</div> : <>
        <div className="image-compare-toolbar">
          <span>{request.title}</span>
          <button type="button" className="el-button el-button--small" onClick={reset}>重置视图</button>
          <button type="button" className="el-button el-button--small"
            onClick={() => { canvasState.current.rects = []; paint() }}>清空矩形</button>
        </div>
        <div className="image-compare-grid">
          {sides.map(side => {
            const size = imageSize(images?.[side])
            return <div key={side} className="image-compare-pane">
              <div className="image-compare-pane-title">{titles[side]}</div>
              <canvas ref={element => { canvases.current[side] = element }} className="image-compare-canvas"
                aria-label={titles[side]} width={size.width} height={size.height}
                style={{ aspectRatio: `${size.width} / ${size.height}` }}
                onPointerDown={event => pointerDown(event, side)} onPointerMove={event => pointerMove(event, side)}
                onPointerUp={pointerEnd} onPointerCancel={pointerEnd} onLostPointerCapture={pointerEnd} />
            </div>
          })}
        </div>
      </>}
      {!result && <div className="el-loading-mask" aria-hidden="true">
        <div className="el-loading-spinner">
          <svg viewBox="0 0 50 50" className="circular">
            <circle className="path" cx="25" cy="25" r="20" fill="none" />
          </svg>
        </div>
      </div>}
    </div>
  </AnnotationDialog>
}
