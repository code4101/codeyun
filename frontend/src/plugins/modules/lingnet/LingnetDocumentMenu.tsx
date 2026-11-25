import React, { useLayoutEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import type { SessionDocumentKind } from '@lingnet/sessionDocumentsApi'

export interface DocumentMenuTarget { x: number; y: number; origin: HTMLElement; path?: string }

export function LingnetDocumentMenu({ target, close, add, remove }: {
  target: DocumentMenuTarget; close: () => void; add: (kind: SessionDocumentKind) => void; remove?: () => void
}) {
  const menu = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = menu.current
    if (!element) return
    element.style.left = `${Math.max(4, Math.min(target.x, window.innerWidth - element.offsetWidth - 4))}px`
    element.style.top = `${Math.max(4, Math.min(target.y, window.innerHeight - element.offsetHeight - 4))}px`
    element.querySelector('button')?.focus({ preventScroll: true })
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !element.contains(event.target)) close()
    }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [close, target])

  function invoke(action: () => void) {
    target.origin.focus({ preventScroll: true })
    action()
  }

  return createPortal(<div className="lingnet-document-menu" ref={menu} role="menu" aria-label="会话文件菜单"
    onContextMenu={event => event.preventDefault()} onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) close()
    }} onKeyDown={event => {
      if (event.key === 'Escape') { event.preventDefault(); invoke(close); return }
      if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
      event.preventDefault()
      const items = [...event.currentTarget.querySelectorAll('button')]
      const current = items.indexOf(event.target as HTMLButtonElement)
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
        : (current + items.length + (event.key === 'ArrowUp' ? -1 : 1)) % items.length
      items[next]?.focus({ preventScroll: true })
    }}>
    <button type="button" role="menuitem" onClick={() => invoke(() => add('directory'))}>添加目录</button>
    <button type="button" role="menuitem" onClick={() => invoke(() => add('file'))}>添加文件</button>
    {remove && <button type="button" role="menuitem" onClick={() => invoke(remove)}>从会话移除</button>}
  </div>, document.body)
}
