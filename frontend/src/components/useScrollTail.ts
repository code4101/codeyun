import { useLayoutEffect, useRef } from 'react'

/** Reserve 20% of the viewport after the natural content, only when that axis overflows. */
export function useScrollTail(axis: 'x' | 'y', property = '--scroll-tail') {
  const frame = useRef<HTMLDivElement>(null)
  const body = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const viewport = frame.current, content = body.current
    if (!viewport || !content) return
    const measure = () => {
      const extent = axis === 'x' ? viewport.clientWidth : viewport.clientHeight
      const natural = axis === 'x' ? content.scrollWidth : content.scrollHeight
      const tail = natural > extent + 1 ? `${extent * .2}px` : '0px'
      if (viewport.style.getPropertyValue(property) !== tail) viewport.style.setProperty(property, tail)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(viewport)
    observer.observe(content)
    measure()
    return () => observer.disconnect()
  }, [axis, property])
  return { frame, body }
}
