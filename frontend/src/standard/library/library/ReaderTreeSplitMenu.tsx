import React, { useEffect, useLayoutEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { ReaderOutlineLevelOptions } from './ReaderOutlineLevelOptions'

export interface ReaderTreeMenuPosition {
  x: number
  y: number
  origin: HTMLElement
}

export interface ReaderTreeOutline {
  level: number
  themeClass: string
  onSelect: (level: number) => void
}

export function ReaderTreeSplitMenu({ position, outline, onClose }: {
  position: ReaderTreeMenuPosition
  outline: ReaderTreeOutline
  onClose: () => void
}) {
  const root = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const menu = root.current
    if (!menu) return
    const { width, height } = menu.getBoundingClientRect()
    menu.style.left = `${Math.max(4, Math.min(position.x, window.innerWidth - width - 4))}px`
    menu.style.top = `${Math.max(4, Math.min(position.y, window.innerHeight - height - 4))}px`
    menu.querySelector<HTMLButtonElement>('.outline-level-trigger')?.focus({ preventScroll: true })
  }, [position])

  useEffect(() => {
    function closeOutside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) onClose()
    }
    window.addEventListener('pointerdown', closeOutside)
    window.addEventListener('resize', onClose)
    return () => {
      window.removeEventListener('pointerdown', closeOutside)
      window.removeEventListener('resize', onClose)
    }
  }, [onClose])

  function closeWithFocus() {
    onClose()
    position.origin.focus({ preventScroll: true })
  }

  return createPortal(<div ref={root} className={`reader-split-menu library-reader-theme-dialog ${outline.themeClass}`}
    role="menu" aria-label="目录操作" onContextMenu={event => { event.preventDefault(); event.stopPropagation() }}
    onKeyDown={event => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      closeWithFocus()
    }}>
    <ReaderOutlineLevelOptions level={outline.level} onSelect={level => { closeWithFocus(); outline.onSelect(level) }} />
  </div>, document.body)
}
