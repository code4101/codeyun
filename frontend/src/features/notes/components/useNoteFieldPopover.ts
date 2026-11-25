import { useId, useLayoutEffect, useRef, useState } from 'react'

/** Browser top layer keeps editor menus visible in dock panes and nested dialogs. */
export function useNoteFieldPopover(disabled: boolean | undefined) {
  const id = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)

  function close({ restoreFocus = true } = {}) {
    if (!panel.current?.matches(':popover-open')) return
    panel.current.hidePopover()
    if (restoreFocus) trigger.current?.focus({ preventScroll: true })
  }

  useLayoutEffect(() => { if (disabled) close({ restoreFocus: false }) }, [disabled])
  useLayoutEffect(() => {
    const button = trigger.current
    const menu = panel.current
    if (!open || !button || !menu) return
    function position() {
      if (!button || !menu) return
      const bounds = button.getBoundingClientRect()
      if (!button.getClientRects().length || bounds.bottom < 0 || bounds.top > innerHeight) {
        close({ restoreFocus: false })
        return
      }
      const below = innerHeight - bounds.bottom - 8
      const above = bounds.top - 8
      const height = content.current?.offsetHeight ?? 0
      const upward = below < height && above > below
      menu.style.left = `${Math.max(8, Math.min(bounds.left, innerWidth - menu.offsetWidth - 8))}px`
      menu.style.maxHeight = `${Math.max(0, upward ? above : below)}px`
      menu.style.top = `${upward ? bounds.top - menu.offsetHeight - 4 : bounds.bottom + 4}px`
      menu.style.setProperty('--note-field-scroll-tail', height > menu.clientHeight + 1 ? `${menu.clientHeight * .2}px` : '0px')
    }
    position()
    const observer = new ResizeObserver(position)
    if (content.current) observer.observe(content.current)
    window.addEventListener('resize', position)
    window.addEventListener('scroll', position, true)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', position)
      window.removeEventListener('scroll', position, true)
    }
  }, [open])
  return { id, trigger, panel, content, open, setOpen, close }
}
