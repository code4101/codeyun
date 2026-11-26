import { useLayoutEffect, type RefObject } from 'react'

/** Leave a background target at the end of a panel only when its content overflows. */
export function useReaderOverflowTail(view: RefObject<HTMLElement | null>, content: RefObject<HTMLElement | null>) {
  useLayoutEffect(() => {
    const scroller = view.current
    const inner = content.current
    if (!scroller || !inner) return
    const measure = () => scroller.toggleAttribute('data-overflow', scroller.clientHeight > 0 && inner.offsetHeight > scroller.clientHeight)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(scroller)
    observer.observe(inner)
    return () => observer.disconnect()
  }, [view, content])
}
