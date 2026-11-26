import React, { useLayoutEffect, useRef, type ReactNode, type RefObject } from 'react'
import { createPortal } from 'react-dom'

/** Place a filter popup relative to its trigger, including inside a scrolling workbench. */
export function FreebillFilterPopup({ anchor, close, align = 'left', className, children }: {
  anchor: RefObject<HTMLElement | null>
  close: () => void
  align?: 'left' | 'center'
  className: string
  children: ReactNode
}) {
  const popup = useRef<HTMLDivElement>(null)
  const onClose = useRef(close)
  onClose.current = close

  useLayoutEffect(() => {
    const trigger = anchor.current
    const panel = popup.current
    if (!trigger || !panel) return
    function reposition() {
      if (!trigger || !panel) return
      const rect = trigger.getBoundingClientRect()
      const viewportWidth = document.documentElement.clientWidth
      const viewportHeight = document.documentElement.clientHeight
      if (rect.bottom <= 0 || rect.top >= viewportHeight) {
        onClose.current()
        return
      }
      panel.style.setProperty('--filter-anchor-width', `${rect.width}px`)
      const panelWidth = panel.offsetWidth
      const panelHeight = panel.offsetHeight
      const left = align === 'center' ? rect.left + (rect.width - panelWidth) / 2 : rect.left
      const below = rect.bottom + 12
      const above = rect.top - panelHeight - 12
      const top = below + panelHeight <= viewportHeight - 4 ? below : Math.max(4, above)
      panel.style.left = `${Math.max(4, Math.min(left, viewportWidth - panelWidth - 4))}px`
      panel.style.top = `${top}px`
    }

    function dismissOutside(event: Event) {
      if (!(event.target instanceof Node) || trigger?.contains(event.target) || panel?.contains(event.target)) return
      onClose.current()
    }

    reposition()
    const observer = new ResizeObserver(reposition)
    observer.observe(trigger)
    observer.observe(panel)
    document.addEventListener('pointerdown', dismissOutside, true)
    document.addEventListener('focusin', dismissOutside, true)
    window.addEventListener('resize', reposition)
    window.addEventListener('scroll', reposition, true)
    return () => {
      observer.disconnect()
      document.removeEventListener('pointerdown', dismissOutside, true)
      document.removeEventListener('focusin', dismissOutside, true)
      window.removeEventListener('resize', reposition)
      window.removeEventListener('scroll', reposition, true)
    }
  }, [anchor, align])

  return createPortal(<div ref={popup} className={`freebill-filter-popup ${className}`}>{children}</div>, document.body)
}
