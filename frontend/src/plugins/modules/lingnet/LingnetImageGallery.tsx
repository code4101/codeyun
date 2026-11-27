import React, { useLayoutEffect, useRef, useState } from 'react'
import './lingnetImageGallery.css'

interface GalleryProps {
  images: string[]
  first: number
  alt: string
  close(): void
  message?: {
    copying: boolean
    download(index: number): void
    copy(index: number): void
    menu(event: MouseEvent): void
  }
}

const initialPan = { x: 0, y: 0 }

export function LingnetImageGallery({ images, first, alt, close, message }: GalleryProps) {
  const [index, setIndex] = useState(first)
  const [zoom, setZoom] = useState(1)
  const [angle, setAngle] = useState(0)
  const [pan, setPan] = useState(initialPan)
  const [original, setOriginal] = useState(false)
  const modal = useRef<HTMLDialogElement>(null)
  const stage = useRef<HTMLDivElement>(null)
  const drag = useRef<{ id: number; x: number; y: number; offset: typeof pan } | undefined>(undefined)
  const moved = useRef(false)
  const backdrop = useRef(false)
  const messageView = !!message

  function scale(direction: number) {
    setZoom(value => {
      if (!messageView) return Math.min(5, Math.max(.2, Math.round((value + direction * .2) * 10) / 10))
      return Math.min(7, Math.max(.2, Number((value * 1.2 ** direction).toFixed(3))))
    })
  }

  useLayoutEffect(() => {
    const dialog = modal.current, imageStage = stage.current
    if (!dialog || !imageStage) return
    const previous = document.activeElement
    dialog.showModal()
    if (messageView) dialog.focus({ preventScroll: true })
    const wheelTarget: HTMLElement = messageView ? dialog : imageStage
    const wheel = (event: WheelEvent) => {
      event.preventDefault()
      const delta = event.deltaY || (messageView ? event.deltaX : 0)
      if (delta) scale(-Math.sign(delta))
    }
    wheelTarget.addEventListener('wheel', wheel, { passive: false })
    return () => {
      wheelTarget.removeEventListener('wheel', wheel)
      dialog.close()
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus({ preventScroll: true })
    }
  }, [messageView])

  function reset() { setZoom(1); setAngle(0); setPan(initialPan) }
  function move(delta: number) {
    if (images.length < 2) return
    setIndex(value => (value + delta + images.length) % images.length)
    reset()
  }
  function toggleOriginal() { setOriginal(value => !value); reset() }

  const arrows = <>
    <button type="button" className="gallery-prev" aria-label="上一张" onClick={() => move(-1)}>
      {messageView ? <GalleryIcon path="m15 4-8 8 8 8" /> : '‹'}
    </button>
    <button type="button" className="gallery-next" aria-label="下一张" onClick={() => move(1)}>
      {messageView ? <GalleryIcon path="m9 4 8 8-8 8" /> : '›'}
    </button>
  </>
  return <dialog ref={modal} className={messageView ? 'lingnet-message-gallery' : 'lingnet-draft-gallery'}
    aria-label={messageView ? '消息原图' : '草稿原图'} tabIndex={messageView ? -1 : undefined} data-original={original}
    onCancel={event => { event.preventDefault(); close() }} onKeyDown={event => {
      if (!messageView && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) return
      switch (event.key) {
        case 'ArrowLeft': event.preventDefault(); move(-1); break
        case 'ArrowRight': event.preventDefault(); move(1); break
        case 'ArrowUp':
        case '+': case '=': event.preventDefault(); scale(1); break
        case 'ArrowDown':
        case '-': event.preventDefault(); scale(-1); break
        case '0': event.preventDefault(); reset(); break
        case ' ':
          if (messageView && !(event.target instanceof HTMLButtonElement)) { event.preventDefault(); toggleOriginal() }
          break
      }
    }}>
    <header>
      {(!messageView || images.length > 1) && <span className="gallery-count" aria-live="polite">{index + 1} / {images.length}</span>}
      {message && <button type="button" className="gallery-download" aria-label="下载图片" title="下载图片"
        onClick={() => message.download(index)}>⤓</button>}
      <button type="button" className="gallery-close" aria-label="关闭原图" title="关闭原图" onClick={close}>
        {messageView ? <GalleryIcon path="m5 5 14 14M19 5 5 19" /> : '×'}
      </button>
    </header>
    <div className="lingnet-image-stage" ref={stage} data-pannable={messageView || zoom > 1} onClick={event => {
      if (backdrop.current && event.target === event.currentTarget && !moved.current) close()
    }} onPointerDown={event => {
      moved.current = false
      backdrop.current = event.target === event.currentTarget
      if (!event.isPrimary || event.button !== 0 || !(messageView ? event.target instanceof HTMLImageElement : zoom > 1)) return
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
        onContextMenu={message ? event => {
          event.preventDefault()
          event.stopPropagation()
          message.menu(event.nativeEvent)
        } : undefined}
        style={{ transform: `translate(${pan.x}px, ${pan.y}px) rotate(${angle}deg) scale(${zoom})` }} />
    </div>
    {messageView && images.length > 1 && arrows}
    <footer>
      {!messageView && images.length > 1 && arrows}
      <button type="button" aria-label="缩小" title="缩小" onClick={() => scale(-1)}>{messageView ? <ZoomIcon /> : '−'}</button>
      <button type="button" aria-label="放大" title="放大" onClick={() => scale(1)}>{messageView ? <ZoomIcon plus /> : '＋'}</button>
      {messageView ? <button type="button" aria-label={original ? '适应窗口' : '按原始大小查看'}
        title={original ? '适应窗口' : '按原始大小查看'} onClick={toggleOriginal}>
          <GalleryIcon path={original ? 'M5 5h14v14H5z' : 'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6'} />
        </button>
        : <button type="button" aria-label="复位缩放与旋转" onClick={reset}>{Math.round(zoom * 100)}%</button>}
      <button type="button" aria-label="逆时针旋转" title="逆时针旋转" onClick={() => setAngle(value => value - 90)}>
        {messageView ? <GalleryIcon path="M4 10V4m0 6h6M4 10a8 8 0 1 1 0 5" /> : '↶'}
      </button>
      <button type="button" aria-label="顺时针旋转" title="顺时针旋转" onClick={() => setAngle(value => value + 90)}>
        {messageView ? <GalleryIcon path="M20 10V4m0 6h-6m6 0a8 8 0 1 0 0 5" /> : '↷'}
      </button>
    </footer>
    {message && <button type="button" className="gallery-copy" disabled={message.copying} onClick={() => message.copy(index)}>
      {message.copying ? '正在复制…' : '复制图片'}
    </button>}
  </dialog>
}

function GalleryIcon({ path }: { path: string }) {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
    <path d={path} />
  </svg>
}

function ZoomIcon({ plus }: { plus?: boolean }) {
  return <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
    <circle cx="10.5" cy="10.5" r="8.5" /><path d={`m17 17 4 4M7 10.5h7${plus ? 'M10.5 7v7' : ''}`} />
  </svg>
}
