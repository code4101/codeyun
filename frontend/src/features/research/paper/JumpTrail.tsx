import React, { useLayoutEffect, useState, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import type { Hop } from './paperNavigation'
import './jumpTrail.css'

interface Mark { top: number; label: string; destination?: boolean }
interface Position { rail: CSSProperties; button: CSSProperties; marks: Mark[] }

function measure(scroller: HTMLElement, trail: Hop[]): Position | null {
  const rect = scroller.getBoundingClientRect(), track = scroller.clientHeight
  if (!rect.width || !track) return null
  const scale = track / Math.max(scroller.scrollHeight, 1)
  const y = (el: Element) => (el.getBoundingClientRect().top - rect.top + scroller.scrollTop) * scale
  const marks: Mark[] = trail.map((hop, index) => ({
    top: hop.el.isConnected ? y(hop.el) : hop.scroll * scale,
    label: `第 ${index + 1} 步出发：${hop.from} → ${hop.to}`,
  }))
  const last = trail[trail.length - 1]!
  const destination = scroller.querySelector(`[id="${CSS.escape(last.target)}"]`)
  if (destination) marks.push({ top: y(destination), label: `现在：${last.to}`, destination: true })
  return {
    rail: { top: rect.top + scroller.clientTop, left: rect.left + scroller.clientLeft + scroller.clientWidth - 8, height: track },
    button: { top: rect.top + track - 52, left: rect.left + scroller.clientWidth - 24 },
    marks,
  }
}

export default function JumpTrail({ scroller, trail, onBack }: {
  scroller?: HTMLElement | null; trail: Hop[]; onBack: (index: number) => void
}) {
  const [position, setPosition] = useState<Position | null>(null)
  const [hover, setHover] = useState(-1)
  useLayoutEffect(() => {
    if (!scroller || !trail.length) { setPosition(null); return }
    let frame = 0
    const read = () => {
      if (frame) return
      frame = requestAnimationFrame(() => { frame = 0; setPosition(measure(scroller, trail)) })
    }
    const observer = new ResizeObserver(read)
    observer.observe(scroller)
    const article = scroller.querySelector('.paper')
    if (article) observer.observe(article)
    scroller.addEventListener('scroll', read, { passive: true })
    window.addEventListener('resize', read)
    read()
    return () => {
      observer.disconnect()
      cancelAnimationFrame(frame)
      scroller.removeEventListener('scroll', read)
      window.removeEventListener('resize', read)
    }
  }, [scroller, trail])

  if (!trail.length || !position) return null
  const mark = position.marks[hover]
  return createPortal(<>
    <div className="jt-rail" style={position.rail} onMouseLeave={() => setHover(-1)}>
      {position.marks.map((step, index) => <button key={index} type="button"
        className={`mark${step.destination ? ' dest' : ''}${hover === index ? ' hot' : ''}`}
        style={{ top: step.top - 5 }} aria-label={step.label} aria-disabled={step.destination} onMouseEnter={() => setHover(index)}
        onClick={() => { if (!step.destination) { setHover(-1); onBack(index) } }}><i /></button>)}
      {mark && <div className="peek" style={{ top: mark.top }}>{mark.label}
        {!mark.destination && <span className="hint">点一下回到这里</span>}</div>}
    </div>
    <button type="button" className="jt-back" style={position.button}
      title={`回到跳转前的位置（${trail[trail.length - 1]!.from}）`} onClick={() => { setHover(-1); onBack(trail.length - 1) }}>
      ↩ 返回{trail.length > 1 && <span className="n">{trail.length}</span>}
    </button>
  </>, document.body)
}
