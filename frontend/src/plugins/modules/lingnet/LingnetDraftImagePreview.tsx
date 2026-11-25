import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import './lingnetDraftImagePreview.css'

interface Preview { images: string[]; first: number; alt: string }

export default function LingnetDraftImagePreview({ src, images, alt, active, signal }: {
  src: string; images?: string[]; alt: string; active: boolean; signal: AbortSignal
}) {
  const [preview, setPreview] = useState<Preview>()
  useEffect(() => { if (!active) setPreview(undefined) }, [active])
  return <>
    <button type="button" className="draft-image-preview lingnet-draft-preview" aria-label="查看原图" title="查看原图"
      disabled={!src} onClick={event => {
        event.stopPropagation()
        if (!active || !src || signal.aborted) return
        const available = images?.filter(Boolean) ?? []
        if (!available.includes(src)) available.push(src)
        setPreview({ images: available, first: available.indexOf(src), alt })
      }}>{src && <img src={src} alt={alt} />}</button>
    {active && preview && !signal.aborted && <DraftGallery {...preview} close={() => setPreview(undefined)} />}
  </>
}

function DraftGallery({ images, first, alt, close }: Preview & { close: () => void }) {
  const [index, setIndex] = useState(first)
  const [zoom, setZoom] = useState(1)
  const [angle, setAngle] = useState(0)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const modal = useRef<HTMLDialogElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const drag = useRef<{ id: number; x: number; y: number; offset: typeof pan } | undefined>(undefined)
  const moved = useRef(false)

  function scale(amount: number) {
    setZoom(value => Math.min(5, Math.max(.2, Math.round((value + amount) * 10) / 10)))
  }

  useLayoutEffect(() => {
    const dialog = modal.current, imageStage = stage.current
    if (!dialog || !imageStage) return
    dialog.showModal()
    const wheel = (event: WheelEvent) => {
      event.preventDefault()
      scale(-Math.sign(event.deltaY) * .2)
    }
    imageStage.addEventListener('wheel', wheel, { passive: false })
    return () => { imageStage.removeEventListener('wheel', wheel); dialog.close() }
  }, [])

  function reset() { setZoom(1); setAngle(0); setPan({ x: 0, y: 0 }) }
  function move(delta: number) {
    if (images.length < 2) return
    setIndex(value => (value + delta + images.length) % images.length)
    reset()
  }

  return <dialog ref={modal} className="lingnet-draft-gallery" aria-label="草稿原图"
    onCancel={event => { event.preventDefault(); close() }} onKeyDown={event => {
      switch (event.key) {
        case 'ArrowLeft': event.preventDefault(); move(-1); break
        case 'ArrowRight': event.preventDefault(); move(1); break
        case '+': case '=': event.preventDefault(); scale(.2); break
        case '-': event.preventDefault(); scale(-.2); break
        case '0': event.preventDefault(); reset(); break
      }
    }}>
    <header><span aria-live="polite">{index + 1} / {images.length}</span><button type="button" aria-label="关闭原图" onClick={close}>×</button></header>
    <div className="lingnet-draft-stage" ref={stage} data-pannable={zoom > 1} onClick={event => {
      if (event.target === event.currentTarget && !moved.current) close()
    }} onPointerDown={event => {
      moved.current = false
      if (event.button !== 0 || zoom <= 1) return
      drag.current = { id: event.pointerId, x: event.clientX, y: event.clientY, offset: pan }
      event.currentTarget.setPointerCapture(event.pointerId)
    }} onPointerMove={event => {
      const start = drag.current
      if (start?.id !== event.pointerId) return
      const x = event.clientX - start.x, y = event.clientY - start.y
      if (Math.abs(x) + Math.abs(y) > 3) moved.current = true
      if (moved.current) setPan({ x: start.offset.x + x, y: start.offset.y + y })
    }} onPointerUp={() => { drag.current = undefined }} onPointerCancel={() => { drag.current = undefined }}>
      <img src={images[index]} alt={index === first ? alt : `图片 ${index + 1}`} draggable={false}
        style={{ transform: `translate(${pan.x}px, ${pan.y}px) rotate(${angle}deg) scale(${zoom})` }} />
    </div>
    <footer>
      {images.length > 1 && <><button type="button" aria-label="上一张" onClick={() => move(-1)}>‹</button>
        <button type="button" aria-label="下一张" onClick={() => move(1)}>›</button></>}
      <button type="button" aria-label="缩小" onClick={() => scale(-.2)}>−</button>
      <button type="button" aria-label="放大" onClick={() => scale(.2)}>＋</button>
      <button type="button" aria-label="复位缩放与旋转" onClick={reset}>{Math.round(zoom * 100)}%</button>
      <button type="button" aria-label="逆时针旋转" onClick={() => setAngle(value => value - 90)}>↶</button>
      <button type="button" aria-label="顺时针旋转" onClick={() => setAngle(value => value + 90)}>↷</button>
    </footer>
  </dialog>
}
