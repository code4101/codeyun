import React, { useLayoutEffect, useRef, type ReactNode } from 'react'
import './catalogScroll.css'

export function CatalogScroll({ label, children, footer }: { label: string; children: ReactNode; footer?: ReactNode }) {
  const frame = useRef<HTMLDivElement>(null)
  const track = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const viewport = frame.current
    const content = track.current?.firstElementChild
    if (!viewport || !content) return
    const measure = () => {
      const width = viewport.clientWidth
      const wantsSpace = content.getBoundingClientRect().width > width + 1
      viewport.style.setProperty('--catalog-trailing-width', wantsSpace ? `${width * .2}px` : '0px')
    }
    const observer = new ResizeObserver(measure)
    observer.observe(viewport)
    observer.observe(content)
    measure()
    return () => observer.disconnect()
  }, [])

  return <div ref={frame} role="region" tabIndex={0} aria-label={label} className="zaohua-catalog-scroll">
    <div ref={track} className="zaohua-catalog-track">{children}</div>
    {footer}
  </div>
}
