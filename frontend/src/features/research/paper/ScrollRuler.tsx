import React, { useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import { findPaperScroller } from './paperNavigation'
import './scrollRuler.css'

interface Mark { id: string; top: number; height: number }
interface Section { id: string; name: string }
type Position = { box: CSSProperties; sections: Array<Section & { top: number }>; highlights: Mark[] }

function measure(root: HTMLElement, scroller: HTMLElement, sections: Section[]): Position | null {
  const total = scroller.scrollHeight
  if (total <= scroller.clientHeight) return null
  const rect = scroller.getBoundingClientRect()
  const border = parseFloat(getComputedStyle(scroller).borderRightWidth) || 0
  const gutter = scroller.offsetWidth - scroller.clientWidth - scroller.clientLeft - border
  const width = gutter > 0 ? gutter : 10
  const y = (node: Element) => (node.getBoundingClientRect().top - rect.top + scroller.scrollTop) / total
  const marks = new Map<string, [number, number]>()
  for (const mark of root.querySelectorAll<HTMLElement>('mark[data-hl]')) {
    const id = mark.dataset.hl!
    const top = y(mark), end = top + mark.getBoundingClientRect().height / total
    const prior = marks.get(id)
    marks.set(id, prior ? [Math.min(top, prior[0]), Math.max(end, prior[1])] : [top, end])
  }
  return {
    box: { left: rect.right - width - border, top: rect.top + scroller.clientTop, height: scroller.clientHeight, width },
    sections: sections.flatMap(section => {
      const node = root.querySelector(`[id="${CSS.escape(section.id)}"]`)
      return node ? [{ ...section, top: y(node) }] : []
    }),
    highlights: [...marks].map(([id, [top, end]]) => ({ id, top, height: end - top })),
  }
}

export default function ScrollRuler({ root, sections, version }: { root: HTMLElement | null; sections: Section[]; version: number }) {
  const [position, setPosition] = useState<Position | null>(null)
  const ruler = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const scroller = findPaperScroller(root)
    if (!root || !scroller) { setPosition(null); return }
    let frame = 0
    const read = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => setPosition(measure(root, scroller, sections)))
    }
    const observer = new ResizeObserver(read)
    observer.observe(root)
    observer.observe(scroller)
    window.addEventListener('resize', read)
    read()
    return () => { observer.disconnect(); cancelAnimationFrame(frame); window.removeEventListener('resize', read) }
  }, [root, sections, version])

  const shown = Boolean(position)
  useLayoutEffect(() => {
    const node = ruler.current
    const scroller = findPaperScroller(root)
    if (!node || !scroller) return
    // The portal is outside the reading surface. Cancel the native action and forward wheel input exactly once.
    function wheel(event: WheelEvent) {
      event.preventDefault()
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? scroller!.clientHeight : 1
      scroller!.scrollBy({ top: event.deltaY * unit, left: event.deltaX * unit })
    }
    node.addEventListener('wheel', wheel, { passive: false })
    return () => node.removeEventListener('wheel', wheel)
  }, [root, shown])

  function go(id: string, highlight: boolean) {
    const selector = highlight ? `mark[data-hl="${CSS.escape(id)}"]` : `[id="${CSS.escape(id)}"]`
    root?.querySelector(selector)?.scrollIntoView({ block: highlight ? 'center' : 'start' })
  }
  if (!position) return null
  return createPortal(<div className="paper-scroll-ruler" ref={ruler} style={position.box} aria-label="正文滚动条概览">
    {position.highlights.map(mark => <button type="button" key={mark.id} className="hl" aria-label="跳到高亮"
      style={{ top: `${mark.top * 100}%`, height: `max(3px, ${mark.height * 100}%)` }} onClick={() => go(mark.id, true)} />)}
    {position.sections.map(section => <button type="button" key={section.id} className="sec" title={section.name}
      aria-label={`跳到${section.name}`} style={{ top: `${section.top * 100}%` }} onClick={() => go(section.id, false)} />)}
  </div>, document.body)
}
