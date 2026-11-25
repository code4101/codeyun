import React, { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { jumpToPrompt, readPromptReply, readTranscriptNavigation, type PromptMark, type TranscriptNavigation } from '@lingnet/chat/transcriptNavigation'
import './lingnetTranscriptNavigation.css'

function observe(scroller: HTMLElement, update: () => void) {
  let frame = 0
  const schedule = () => {
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; update() })
  }
  const mutation = new MutationObserver(schedule)
  mutation.observe(scroller, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['data-at', 'data-ts'] })
  const resize = new ResizeObserver(schedule)
  resize.observe(scroller)
  scroller.addEventListener('load', schedule, true)
  window.addEventListener('scroll', schedule, { capture: true, passive: true })
  window.addEventListener('resize', schedule)
  schedule()
  return () => {
    cancelAnimationFrame(frame)
    mutation.disconnect(); resize.disconnect()
    scroller.removeEventListener('load', schedule, true)
    window.removeEventListener('scroll', schedule, true)
    window.removeEventListener('resize', schedule)
  }
}

export default function LingnetTranscriptNavigation({ scroller, signal }: { scroller?: HTMLElement; signal: AbortSignal }) {
  const [navigation, setNavigation] = useState<TranscriptNavigation>()
  const [preview, setPreview] = useState<{ el: HTMLElement; reply: string }>()
  const [tickPreview, setTickPreview] = useState<number>()
  const previewTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const tickTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const drag = useRef<{ id: number; y: number; top: number } | undefined>(undefined)
  const dragged = useRef(false)
  const keys = useRef(new WeakMap<HTMLElement, number>())
  const nextKey = useRef(0)

  useLayoutEffect(() => {
    setNavigation(undefined); setPreview(undefined); setTickPreview(undefined)
    if (!scroller || signal.aborted) return
    const dispose = observe(scroller, () => { if (!signal.aborted) setNavigation(readTranscriptNavigation(scroller)) })
    signal.addEventListener('abort', dispose, { once: true })
    return () => {
      dispose(); signal.removeEventListener('abort', dispose)
      clearTimeout(previewTimer.current); clearTimeout(tickTimer.current)
      drag.current = undefined; dragged.current = false
    }
  }, [scroller, signal])

  function show(mark: PromptMark, timed = false) {
    if (!scroller) return
    clearTimeout(previewTimer.current)
    setPreview({ el: mark.el, reply: readPromptReply(scroller, mark.el) })
    if (timed) previewTimer.current = setTimeout(() => setPreview(undefined), 1500)
  }

  function showTick(ts: number, timed = false) {
    clearTimeout(tickTimer.current)
    setTickPreview(ts)
    if (timed) tickTimer.current = setTimeout(() => setTickPreview(undefined), 1500)
  }

  const dragEvents = {
    onPointerDown(event: React.PointerEvent<HTMLButtonElement>) {
      if (event.button !== 0 || !scroller) return
      drag.current = { id: event.pointerId, y: event.clientY, top: scroller.scrollTop }
      dragged.current = false
      event.currentTarget.setPointerCapture(event.pointerId)
    },
    onPointerMove(event: React.PointerEvent<HTMLButtonElement>) {
      const origin = drag.current
      if (!origin || origin.id !== event.pointerId || !scroller) return
      const delta = event.clientY - origin.y
      if (Math.abs(delta) > 3) dragged.current = true
      if (dragged.current) {
        setPreview(undefined); setTickPreview(undefined)
        scroller.scrollTop = origin.top + delta * scroller.scrollHeight / Math.max(1, scroller.clientHeight)
      }
    },
    onPointerCancel() { drag.current = undefined; dragged.current = false },
  }

  function key(el: HTMLElement) {
    if (!keys.current.has(el)) keys.current.set(el, ++nextKey.current)
    return keys.current.get(el)!
  }

  if (!scroller || navigation?.scroller !== scroller || signal.aborted) return null
  const { marks, ticks, sticky, box, current } = navigation
  const hovered = preview && marks.find(mark => mark.el === preview.el)
  return <>
    {sticky && <div className="lingnet-sticky-prompt"><button type="button" style={sticky.inset} title="跳到这条提问"
      onClick={() => jumpToPrompt(scroller, sticky.el, false)}><span aria-hidden="true">❯</span><span>{sticky.text}</span></button></div>}
    {(marks.length > 1 || ticks.length > 0) && createPortal(<nav className="lingnet-prompt-rail" aria-label="提问概览"
      style={box} onPointerLeave={event => { if (event.pointerType === 'mouse') setPreview(undefined) }}>
      {ticks.map(tick => <button type="button" key={tick.ts} className="lingnet-rail-tick" data-day={tick.day}
        data-hot={tickPreview === tick.ts} style={{ top: tick.y }} aria-label={tick.label} {...dragEvents}
        onPointerEnter={event => { if (event.pointerType === 'mouse') showTick(tick.ts) }}
        onPointerLeave={event => { if (event.pointerType === 'mouse') setTickPreview(undefined) }}
        onFocus={() => showTick(tick.ts)} onBlur={() => setTickPreview(undefined)}
        onPointerUp={event => {
          drag.current = undefined
          if (!dragged.current && event.pointerType !== 'mouse') showTick(tick.ts, true)
        }}><i aria-hidden="true" />{tickPreview === tick.ts && <span>{tick.label}</span>}</button>)}
      {marks.map((mark, index) => {
        const height = Math.max(8, mark.height)
        return <button key={key(mark.el)} type="button" className="lingnet-rail-mark"
          data-hot={hovered?.el === mark.el} aria-current={index === current ? 'true' : undefined}
          style={{ top: mark.top + (mark.height - height) / 2, height }} aria-label={mark.prompt || '跳到这条提问'}
          {...dragEvents} onPointerEnter={event => { if (event.pointerType === 'mouse') show(mark) }}
          onFocus={() => show(mark)} onBlur={() => setPreview(undefined)} onPointerUp={event => {
            drag.current = undefined
            if (!dragged.current && event.pointerType !== 'mouse') show(mark, true)
          }} onClick={event => {
            if (dragged.current && event.detail) { dragged.current = false; return }
            jumpToPrompt(scroller, mark.el, true)
          }}><i style={{ height: mark.height }} aria-hidden="true" /></button>
      })}
      {hovered && <div className="lingnet-rail-preview" role="tooltip" style={{ top: hovered.top + hovered.height / 2 }}>
        <div className="lingnet-rail-question">{hovered.stamp && <time>{hovered.stamp}</time>}{hovered.prompt}</div>
        {preview?.reply && <div className="lingnet-rail-reply">{preview.reply}</div>}
      </div>}
    </nav>, document.body)}
  </>
}
