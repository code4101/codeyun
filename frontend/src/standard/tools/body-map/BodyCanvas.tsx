import React, { useEffect, useImperativeHandle, useRef, useState, type PointerEvent, type Ref } from 'react'
import { MaleBody } from './MaleBody'
import { views, type BodyMark, type BodyView } from './bodyMap'
import { downloadBodyImage } from './download'
import './bodyCanvas.css'

export interface BodyCanvasControls { focusMark(mark: BodyMark): void }
type Point = Pick<BodyMark, 'view' | 'x' | 'y'>
type Camera = { view: BodyView; zoom: number; center: { x: number; y: number } }
type Drag = { id: number; x: number; y: number; cx: number; cy: number; scale: number; moved: boolean; pan: boolean }

const bodyPreset = { zoom: 1, center: { x: 200, y: 400 } }
const headPreset = { zoom: 3.7, center: { x: 200, y: 85 } }
const clampZoom = (value: number) => Math.max(1, Math.min(7, value))

export function BodyCanvas({ ref, marks, selectedId, add, select, message }: {
  ref: Ref<BodyCanvasControls>; marks: BodyMark[]; selectedId: string
  add: (point: Point) => void; select: (id: string) => void; message: (text: string) => void
}) {
  const svg = useRef<SVGSVGElement>(null)
  const drag = useRef<Drag | null>(null)
  const [camera, setCamera] = useState<Camera>({ view: 'front', ...bodyPreset })
  const [mode, setMode] = useState<'mark' | 'pan'>('pan')
  const { view, center, zoom } = camera
  const width = 500 / zoom, height = 820 / zoom
  const left = center.x - width / 2, top = center.y - height / 2
  const viewLabel = views.find(item => item.id === view)?.label

  function point(event: { clientX: number; clientY: number }) {
    const matrix = svg.current?.getScreenCTM()
    return matrix ? new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse()) : null
  }

  useEffect(() => {
    const element = svg.current
    if (!element) return
    const wheel = (event: WheelEvent) => {
      event.preventDefault()
      const cursor = point(event)
      if (!cursor) return
      setCamera(previous => {
        const zoom = clampZoom(previous.zoom * (event.deltaY < 0 ? 1.12 : 1 / 1.12))
        const ratio = previous.zoom / zoom
        return { ...previous, zoom, center: { x: cursor.x - (cursor.x - previous.center.x) * ratio,
          y: cursor.y - (cursor.y - previous.center.y) * ratio } }
      })
    }
    element.addEventListener('wheel', wheel, { passive: false })
    return () => element.removeEventListener('wheel', wheel)
  }, [])

  useImperativeHandle(ref, () => ({ focusMark(mark) {
    setCamera({ view: mark.view, ...(mark.y < 150 || mark.view === 'top' ? headPreset : bodyPreset) })
  } }), [])

  function pointerDown(event: PointerEvent<SVGSVGElement>) {
    if (!event.isPrimary || event.button !== 0) return
    const matrix = event.currentTarget.getScreenCTM()
    if (!matrix?.a) return
    drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, cx: center.x, cy: center.y,
      scale: matrix.a, moved: false, pan: mode === 'pan' }
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function pointerMove(event: PointerEvent<SVGSVGElement>) {
    const start = drag.current
    if (start?.id !== event.pointerId) return
    const dx = event.clientX - start.x, dy = event.clientY - start.y
    if (Math.hypot(dx, dy) > 5) start.moved = true
    if (start.pan) setCamera(previous => ({ ...previous, center: { x: start.cx - dx / start.scale, y: start.cy - dy / start.scale } }))
  }

  function pointerUp(event: PointerEvent<SVGSVGElement>) {
    const start = drag.current
    if (start?.id !== event.pointerId) return
    drag.current = null
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId)
    if (start.moved || start.pan) return
    const cursor = point(event)
    if (!cursor || cursor.x < 50 || cursor.x > 350 || cursor.y < 15 || cursor.y > (view === 'top' ? 150 : 790)) {
      message('请在人体附近标注。')
      return
    }
    add({ view, x: Math.round(cursor.x * 10) / 10, y: Math.round(cursor.y * 10) / 10 })
  }

  function download() {
    if (!svg.current) return
    const clone = svg.current.cloneNode(true) as SVGSVGElement
    clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg')
    clone.setAttribute('width', '1000')
    clone.setAttribute('height', '1640')
    const title = document.createElementNS('http://www.w3.org/2000/svg', 'text')
    title.setAttribute('x', String(center.x))
    title.setAttribute('y', String(top + 16 / zoom))
    title.setAttribute('font-size', String(12 / zoom))
    title.setAttribute('text-anchor', 'middle')
    title.setAttribute('fill', '#374151')
    title.textContent = `男性体表 · ${viewLabel} · 左右按本人`
    clone.appendChild(title)
    downloadBodyImage(new Blob([new XMLSerializer().serializeToString(clone)], { type: 'image/svg+xml;charset=utf-8' }), `身体标注-${view}.svg`)
    message('已下载当前视角。')
  }

  return <section className="viewer" aria-label="人体标注画布">
    <nav className="view-tabs" aria-label="观察方向">{views.map(item => <button type="button" key={item.id}
      aria-pressed={view === item.id} className={view === item.id ? 'active' : ''}
      onClick={() => setCamera(previous => ({ ...previous, view: item.id, ...(item.id === 'top' || previous.view === 'top' ? headPreset : {}) }))}>
      {item.label}</button>)}</nav>
    <div className="toolbar">
      <button type="button" className="head-button" onClick={() => setCamera({ view, ...headPreset })}>放大头部</button>
      <button type="button" disabled={view === 'top'} onClick={() => setCamera({ view, ...bodyPreset })}>全身</button>
      <span className="toolbar-divider" />
      <button type="button" aria-label="缩小" onClick={() => setCamera({ ...camera, zoom: clampZoom(zoom / 1.3) })}>−</button>
      <span className="zoom-label">{zoom.toFixed(1)}×</span>
      <button type="button" aria-label="放大" onClick={() => setCamera({ ...camera, zoom: clampZoom(zoom * 1.3) })}>＋</button>
      <span className="toolbar-divider" />
      <button type="button" aria-pressed={mode === 'mark'} className={mode === 'mark' ? 'active' : ''} onClick={() => setMode('mark')}>点选标注</button>
      <button type="button" aria-pressed={mode === 'pan'} className={mode === 'pan' ? 'active' : ''} onClick={() => setMode('pan')}>拖动查看</button>
    </div>
    <div className="canvas-wrap">
      <div className="orientation">
        <span>{view === 'front' ? '本人右侧' : view === 'back' || view === 'top' ? '本人左侧' : '面部朝向 ←'}</span>
        <span>{view === 'front' ? '本人左侧' : view === 'back' || view === 'top' ? '本人右侧' : viewLabel}</span>
      </div>
      <svg ref={svg} className={`body-canvas${mode === 'pan' ? ' panning' : ''}`} viewBox={`${left} ${top} ${width} ${height}`}
        aria-label="男性人体位置标注图" onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp}
        onPointerCancel={() => { drag.current = null }} onLostPointerCapture={() => { drag.current = null }}>
        <rect x={left} y={top} width={width} height={height} fill="#f7f8f5" />
        <MaleBody view={view} />
        {marks.map((mark, index) => mark.view === view && <g key={mark.id} role="button" tabIndex={0}
          aria-label={`标注 ${index + 1}：${mark.region}`} aria-pressed={selectedId === mark.id} style={{ cursor: 'pointer' }}
          onPointerDown={event => event.stopPropagation()} onPointerUp={event => { event.stopPropagation(); select(mark.id) }}
          onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(mark.id) } }}>
          <circle cx={mark.x} cy={mark.y} r={mark.radius} fill="#e07151" fillOpacity={.26}
            stroke={selectedId === mark.id ? '#983d28' : '#cf6848'} strokeWidth={selectedId === mark.id ? 2 : 1} />
          <circle cx={mark.x} cy={mark.y} r={7 / Math.sqrt(zoom)} fill="#b74830" />
          <text x={mark.x} y={mark.y} textAnchor="middle" dominantBaseline="central" fill="white" fontFamily="Arial, sans-serif"
            fontSize={9 / Math.sqrt(zoom)} pointerEvents="none">{index + 1}</text>
        </g>)}
      </svg>
      <div className="canvas-hint">{view === 'top' ? '头顶视角：上方为额头，下方为后脑'
        : mode === 'mark' ? '点击添加位置 · 滚轮缩放 · 支持多个标注' : '拖动画面查看 · 切回「点选标注」添加位置'}</div>
    </div>
    <footer className="viewer-footer"><span>左右均按本人。体表示意仅用于描述位置。</span>
      <button type="button" onClick={download}>下载当前图</button></footer>
  </section>
}
