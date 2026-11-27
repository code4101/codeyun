import React, { useLayoutEffect, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import './lingnetContextMenu.css'

interface ContextMenuTarget {
  x: number
  y: number
  origin: HTMLElement | null
}

export function LingnetContextMenu({ target, label, close, portal, className, allowTab, children }: {
  target: ContextMenuTarget
  label: string
  close(): void
  portal?: HTMLElement | null
  className?: string
  allowTab?: boolean
  children(invoke: (action?: () => void) => void): ReactNode
}) {
  const surface = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = surface.current
    if (!element) return
    const measure = () => {
      const x = Math.max(4, Math.min(target.x, window.innerWidth - element.offsetWidth - 4))
      const y = Math.max(4, Math.min(target.y, window.innerHeight - element.offsetHeight - 4))
      element.style.left = `${x}px`
      element.style.top = `${y}px`
    }
    measure()
    element.focus({ preventScroll: true })
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    const outside = (event: Event) => {
      if (!(event.target instanceof Node) || !element.contains(event.target)) close()
    }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('scroll', outside, true)
    window.addEventListener('resize', close)
    window.addEventListener('blur', close)
    return () => {
      observer.disconnect()
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('scroll', outside, true)
      window.removeEventListener('resize', close)
      window.removeEventListener('blur', close)
    }
  }, [close, target])

  function invoke(action?: () => void) {
    close()
    if (target.origin?.isConnected) target.origin.focus({ preventScroll: true })
    action?.()
  }

  return createPortal(<div ref={surface} className={`lingnet-context-menu ${className ?? ''}`} tabIndex={-1}
    onContextMenu={event => { event.preventDefault(); event.stopPropagation() }}
    onKeyDown={event => {
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        invoke()
        return
      }
      if (event.key === 'Tab') { if (!allowTab) close(); return }
      if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
      event.preventDefault()
      const menu = event.currentTarget.querySelector('[role=menu]')
      const buttons = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')]
        .filter(button => button.closest('[role=menu]') === menu)
      if (!buttons.length) return
      const current = buttons.indexOf(document.activeElement as HTMLButtonElement)
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
        : current < 0 ? (event.key === 'ArrowUp' ? buttons.length - 1 : 0)
          : (current + buttons.length + (event.key === 'ArrowUp' ? -1 : 1)) % buttons.length
      buttons[next]?.focus({ preventScroll: true })
    }}>
    <ul role="menu" aria-label={label}>{children(invoke)}</ul>
  </div>, portal ?? document.body)
}
