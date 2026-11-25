import React, { useLayoutEffect, useRef, type CSSProperties, type ReactNode } from 'react'
import './catalogViewport.css'

export function CatalogViewport({ label, className = '', style, children, followBottom = false }: {
  label: string; className?: string; style?: CSSProperties; children: ReactNode; followBottom?: boolean
}) {
  const frame = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const end = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const viewport = frame.current
    const body = content.current
    const spacer = end.current
    if (!viewport || !body || !spacer) return
    const measure = () => {
      const { clientWidth, clientHeight } = viewport
      spacer.style.width = body.scrollWidth > clientWidth + 1 ? `${body.scrollWidth + clientWidth * .2}px` : '0'
      spacer.style.height = body.scrollHeight > clientHeight + 1 ? `${clientHeight * .2}px` : '0'
      if (followBottom) viewport.scrollTop = viewport.scrollHeight
    }
    const observer = new ResizeObserver(measure)
    observer.observe(viewport)
    observer.observe(body)
    // Wide tables can grow without changing the block-size of their wrapper.
    if (body.firstElementChild) observer.observe(body.firstElementChild)
    measure()
    return () => observer.disconnect()
  }, [children, followBottom])

  return <div className={`catalog-viewport ${className}`} ref={frame} role="region" aria-label={label} tabIndex={0} style={style}>
    <div ref={content} className="catalog-viewport-content">{children}</div>
    <div ref={end} aria-hidden="true" />
  </div>
}
