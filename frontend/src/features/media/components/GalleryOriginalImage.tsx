import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { copyImageToClipboard } from '@/utils/imageClipboard'
import styles from './galleryOriginalImage.module.css'

const initial = { scale: 1, rotation: 0, x: 0, y: 0 }
type ToolIcon = 'minus' | 'plus' | 'fit' | 'actual' | 'left' | 'right' | 'copy'
type Tool = { label: string; icon: ToolIcon; run: () => void; disabled?: boolean }

export function GalleryOriginalImage({ url, name, close }: { url: string; name: string; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const canvas = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number } | null>(null)
  const [transform, setTransform] = useState(initial)
  const [actualSize, setActualSize] = useState(false)
  const [copying, setCopying] = useState(false)
  const [notice, setNotice] = useState<{ text: string; error?: boolean }>()

  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    canvas.current?.focus({ preventScroll: true })
    return () => element?.close()
  }, [])

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(undefined), notice.error ? 8000 : 3500)
    return () => window.clearTimeout(timer)
  }, [notice])

  function zoom(direction: -1 | 1) {
    setTransform(value => ({ ...value, scale: Math.min(7, Math.max(.2, value.scale * (direction > 0 ? 1.2 : 1 / 1.2))) }))
  }

  function rotate(direction: -1 | 1) {
    setTransform(value => ({ ...value, rotation: value.rotation + direction * 90 }))
  }

  function toggleSize() {
    setActualSize(value => !value)
    setTransform(initial)
  }

  async function copy() {
    if (copying) return
    setCopying(true)
    try {
      await copyImageToClipboard(url)
      setNotice({ text: '已复制图片，可直接粘贴' })
    } catch (error) {
      setNotice({ text: error instanceof Error ? error.message : '复制图片失败', error: true })
    } finally {
      setCopying(false)
    }
  }

  const tools: Tool[] = [
    { label: '缩小', icon: 'minus', run: () => zoom(-1) },
    { label: '放大', icon: 'plus', run: () => zoom(1) },
    { label: actualSize ? '适应窗口' : '原始尺寸', icon: actualSize ? 'fit' : 'actual', run: toggleSize },
    { label: '向左旋转', icon: 'left', run: () => rotate(-1) },
    { label: '向右旋转', icon: 'right', run: () => rotate(1) },
    { label: copying ? '正在复制图片' : '复制图片', icon: 'copy', run: () => void copy(), disabled: copying },
  ]

  return <dialog ref={dialog} className={styles.dialog} data-gallery-original-dialog aria-label={`原图 · ${name}`}
    onCancel={event => { event.preventDefault(); event.stopPropagation(); close() }}
    onKeyDown={event => {
      if (event.defaultPrevented) return
      if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
        event.preventDefault()
        zoom(event.key === 'ArrowUp' ? 1 : -1)
      } else if (event.key === ' ' && !(event.target instanceof HTMLButtonElement)) {
        event.preventDefault()
        toggleSize()
      }
    }}>
    <div ref={canvas} className={styles.canvas} tabIndex={-1}
      onClick={event => { if (event.target === event.currentTarget) close() }}
      onWheel={event => { const delta = event.deltaY || event.deltaX; if (delta) zoom(delta < 0 ? 1 : -1) }}>
      <img src={url} alt={name} draggable={false} className={actualSize ? styles.actual : ''}
        style={{ transform: `translate(${transform.x}px, ${transform.y}px) rotate(${transform.rotation}deg) scale(${transform.scale})` }}
        onPointerDown={event => {
          if (event.button !== 0) return
          event.currentTarget.setPointerCapture(event.pointerId)
          drag.current = { x: event.clientX - transform.x, y: event.clientY - transform.y }
        }} onPointerMove={event => {
          const origin = drag.current
          if (origin) {
            const x = event.clientX - origin.x
            const y = event.clientY - origin.y
            setTransform(value => ({ ...value, x, y }))
          }
        }} onLostPointerCapture={() => { drag.current = null }} />
    </div>
    <button type="button" className={styles.close} aria-label="关闭原图" onClick={close}>
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 5 14 14m0-14L5 19" /></svg>
    </button>
    {notice && <div className={styles.notice} role={notice.error ? 'alert' : 'status'} data-error={notice.error || undefined}>
      {notice.text}
    </div>}
    <div className={styles.tools} role="group" aria-label="原图工具">
      {tools.map(tool => <button type="button" key={tool.icon} onClick={tool.run} aria-label={tool.label} title={tool.label} disabled={tool.disabled}>
        <ViewerIcon icon={tool.icon} />
      </button>)}
    </div>
  </dialog>
}

function ViewerIcon({ icon }: { icon: ToolIcon }) {
  if (icon === 'copy') return <svg viewBox="0 0 24 24" aria-hidden="true">
    <rect x="8" y="8" width="12" height="12" rx="2" />
    <path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2" />
  </svg>
  return <svg viewBox="0 0 24 24" aria-hidden="true">
    {icon === 'minus' || icon === 'plus' ? <>
      <circle cx="10.5" cy="10.5" r="7.5" /><path d="m16 16 5 5m-14-10.5h7" />
      {icon === 'plus' && <path d="M10.5 7v7" />}
    </> : icon === 'fit' || icon === 'actual' ? <path d={icon === 'fit'
      ? 'M4 9h5V4m11 5h-5V4M4 15h5v5m11-5h-5v5'
      : 'M4 9V4h5m11 5V4h-5M4 15v5h5m11-5v5h-5'} />
      : <path transform={icon === 'right' ? 'translate(24 0) scale(-1 1)' : undefined}
        d="M4 10a8 8 0 1 1 .8 6M4 5v5h5" />}
  </svg>
}
