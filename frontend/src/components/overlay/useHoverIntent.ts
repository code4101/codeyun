import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from 'react'

export interface HoverIntentOptions {
  openDelay?: number
  closeDelay?: number
  overlayRef?: RefObject<Element | null>
}

/**
 * Shared hover lifecycle for tooltips, hover cards and menu flyouts.
 *
 * Leaving a trigger schedules closing instead of closing immediately. Entering
 * the trigger or overlay cancels that timer, so the pointer can cross the gap
 * and stay inside the overlay. Keyboard opening and closing bypass the delay.
 * Pass `overlayRef` for text-only overlays that keep click-through: pointer
 * movement over the overlay rectangle keeps it open without intercepting input.
 */
export function useHoverIntent({ openDelay = 120, closeDelay = 220, overlayRef }: HoverIntentOptions = {}) {
  const [open, setOpen] = useState(false)
  const timer = useRef<number | undefined>(undefined)

  const cancel = useCallback(() => {
    window.clearTimeout(timer.current)
    timer.current = undefined
  }, [])

  const openNow = useCallback(() => {
    cancel()
    setOpen(true)
  }, [cancel])

  const closeNow = useCallback(() => {
    cancel()
    setOpen(false)
  }, [cancel])

  const openSoon = useCallback(() => {
    cancel()
    if (openDelay <= 0) {
      setOpen(true)
      return
    }
    timer.current = window.setTimeout(() => {
      timer.current = undefined
      setOpen(true)
    }, openDelay)
  }, [cancel, openDelay])

  const closeSoon = useCallback(() => {
    cancel()
    timer.current = window.setTimeout(() => {
      timer.current = undefined
      setOpen(false)
    }, Math.max(0, closeDelay))
  }, [cancel, closeDelay])

  useEffect(() => cancel, [cancel])

  useEffect(() => {
    if (!open || !overlayRef) return
    let inside = false
    const move = (event: PointerEvent) => {
      const overlay = overlayRef.current
      if (!overlay) return
      const rect = overlay.getBoundingClientRect()
      const nextInside = event.clientX >= rect.left && event.clientX <= rect.right
        && event.clientY >= rect.top && event.clientY <= rect.bottom
      if (nextInside) {
        inside = true
        cancel()
      } else if (inside) {
        inside = false
        closeSoon()
      }
    }
    window.addEventListener('pointermove', move, { passive: true })
    return () => window.removeEventListener('pointermove', move)
  }, [cancel, closeSoon, open, overlayRef])

  const triggerHandlers = useMemo(() => ({
    onPointerEnter(event: ReactPointerEvent<Element>) {
      if (event.pointerType !== 'touch') openSoon()
    },
    onPointerLeave(event: ReactPointerEvent<Element>) {
      if (event.pointerType !== 'touch') closeSoon()
    },
  }), [closeSoon, openSoon])

  const overlayHandlers = useMemo(() => ({
    onPointerEnter(event: ReactPointerEvent<Element>) {
      if (event.pointerType !== 'touch') cancel()
    },
    onPointerLeave(event: ReactPointerEvent<Element>) {
      if (event.pointerType !== 'touch') closeSoon()
    },
  }), [cancel, closeSoon])

  return { open, setOpen, openNow, openSoon, closeSoon, closeNow, cancel, triggerHandlers, overlayHandlers }
}
