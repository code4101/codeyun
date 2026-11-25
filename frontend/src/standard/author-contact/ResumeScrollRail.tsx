import React, { useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'

const initialRail = { height: 0, viewport: 0, maximum: 0, position: 0, date: '' }

export function ResumeScrollRail() {
  const anchor = useRef<HTMLDivElement>(null)
  const track = useRef<HTMLDivElement>(null)
  const pane = useRef<HTMLElement | null>(null)
  const pointer = useRef<{ id: number; grip: number } | null>(null)
  const [rail, setRail] = useState(initialRail)
  const [dragging, setDragging] = useState(false)
  const { height, viewport, maximum, position, date } = rail
  const progress = maximum ? position / maximum : 0
  const thumbHeight = Math.min(height, Math.max(30, height * viewport / Math.max(1, viewport + maximum)))
  const thumbTop = progress * (height - thumbHeight)

  useLayoutEffect(() => {
    const element = anchor.current
    const container = element?.closest<HTMLElement>('.pane-body')
    const page = element?.closest<HTMLElement>('.author-page')
    const sheet = element?.closest<HTMLElement>('.resume-sheet')
    if (!element || !container || !page || !sheet) return
    pane.current = container

    function measure() {
      if (!element || !container) return
      const top = element.getBoundingClientRect().top
      const bottom = container.getBoundingClientRect().top + container.clientHeight
      const maximum = Math.max(0, container.scrollHeight - container.clientHeight)
      let date = ''
      if (pointer.current) {
        const labels = Array.from(container.querySelectorAll<HTMLElement>('.timeline-item .axis-date'))
        let best = -Infinity
        date = labels[0]?.textContent ?? ''
        for (const label of labels) {
          const y = label.getBoundingClientRect().top
          if (y > best && y <= top + 8) { best = y; date = label.textContent ?? '' }
        }
      }
      setRail({ height: Math.max(0, bottom - top - 14), viewport: container.clientHeight, maximum,
        position: Math.max(0, Math.min(maximum, container.scrollTop)), date })
    }

    function resize() {
      if (!container || !page || !sheet) return
      // Measure the resume itself, before any scroll tail is included.
      const baseHeight = sheet.offsetHeight + Number.parseFloat(getComputedStyle(page).paddingBottom)
      page.style.setProperty('--resume-scroll-tail', baseHeight > container.clientHeight ? `${container.clientHeight * .2}px` : '0px')
      measure()
    }
    const observer = new ResizeObserver(resize)
    observer.observe(container)
    observer.observe(sheet)
    container.addEventListener('scroll', measure, { passive: true })
    resize()
    return () => {
      observer.disconnect()
      container.removeEventListener('scroll', measure)
      pane.current = null
    }
  }, [])

  function seek(clientY: number, grip: number) {
    const travel = height - thumbHeight
    if (!pane.current || !track.current || travel <= 0) return
    const relative = clientY - track.current.getBoundingClientRect().top - grip * thumbHeight
    pane.current.scrollTop = Math.max(0, Math.min(1, relative / travel)) * maximum
  }

  function startDrag(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || pointer.current) return
    event.preventDefault()
    const target = event.currentTarget
    const offset = event.clientY - target.getBoundingClientRect().top - thumbTop
    const grip = offset >= 0 && offset <= thumbHeight ? offset / thumbHeight : .5
    pointer.current = { id: event.pointerId, grip }
    setDragging(true)
    target.blur()
    target.setPointerCapture(event.pointerId)
    seek(event.clientY, grip)
  }

  function endDrag(event: PointerEvent<HTMLDivElement>) {
    if (pointer.current?.id !== event.pointerId) return
    pointer.current = null
    setDragging(false)
  }

  function scrollByKey(event: KeyboardEvent<HTMLDivElement>) {
    const targets: Record<string, number> = { ArrowUp: position - 40, ArrowDown: position + 40,
      PageUp: position - viewport, PageDown: position + viewport, Home: 0, End: maximum }
    const target = targets[event.key]
    if (!pane.current || typeof target !== 'number') return
    event.preventDefault()
    pane.current.scrollTop = target
  }

  return <div ref={anchor} className={`resume-scroll-rail${maximum > 0 && height > 46 ? ' resume-scroll-rail-ready' : ''}`}>
    {maximum > 0 && height > 46 && <div ref={track} className={`rail-track${dragging ? ' dragging' : ''}`} style={{ height }}
      role="scrollbar" tabIndex={0} aria-label="简历阅读位置" aria-controls="resume-timeline" aria-orientation="vertical"
      aria-valuenow={Math.round(progress * 100)} aria-valuemin={0} aria-valuemax={100}
      onPointerDown={startDrag} onPointerMove={event => { if (pointer.current?.id === event.pointerId) seek(event.clientY, pointer.current.grip) }}
      onPointerUp={endDrag} onPointerCancel={endDrag} onLostPointerCapture={endDrag} onKeyDown={scrollByKey}>
      <span className="rail-thumb" aria-hidden="true" style={{ top: thumbTop, height: thumbHeight }} />
      {dragging && date && <span className="rail-date" aria-hidden="true" style={{ top: thumbTop }}>{date}</span>}
    </div>}
  </div>
}
