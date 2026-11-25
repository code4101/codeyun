import React, { useRef, useState } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { DEFAULT_GLOBAL_LOG_HEIGHT, GLOBAL_LOG_HEIGHT_STORAGE_KEY, MIN_GLOBAL_LOG_HEIGHT } from '@/features/runtime/globalLogHeight'

const clamp = (height: number) => Math.max(MIN_GLOBAL_LOG_HEIGHT, Math.round(height))

function initialHeight() {
  try {
    const height = Number(localStorage.getItem(GLOBAL_LOG_HEIGHT_STORAGE_KEY) || DEFAULT_GLOBAL_LOG_HEIGHT)
    if (Number.isFinite(height)) return clamp(height)
  } catch { /* optional preference */ }
  return DEFAULT_GLOBAL_LOG_HEIGHT
}

export function RuntimeLogPane({ lines, followBottom }: { lines: string[]; followBottom: boolean }) {
  const [height, setHeight] = useState(initialHeight)
  const drag = useRef<{ key: number; y: number; start: number } | null>(null)

  function finish(value: number) {
    const next = clamp(value)
    setHeight(next)
    try { localStorage.setItem(GLOBAL_LOG_HEIGHT_STORAGE_KEY, String(next)) } catch { /* optional preference */ }
  }

  return <section className="runtime-log-panel" style={{ height }}>
    <CatalogViewport label="运行日志" className="runtime-log-scroll" followBottom={followBottom}>
      {lines.length ? lines.map((line, index) => <div key={index} className="runtime-log-line">{line}</div>)
        : <p className="runtime-log-empty">暂无日志</p>}
    </CatalogViewport>
    <button type="button" className="runtime-log-resize" aria-label="调整日志高度" title="拖拽调整日志高度"
      onPointerDown={event => {
        if (event.button !== 0 || drag.current) return
        drag.current = { key: event.pointerId, y: event.clientY, start: height }
        event.currentTarget.setPointerCapture(event.pointerId)
      }} onPointerMove={event => {
        const start = drag.current
        if (start?.key === event.pointerId) setHeight(clamp(start.start + event.clientY - start.y))
      }} onPointerUp={event => {
        const start = drag.current
        if (start?.key !== event.pointerId) return
        drag.current = null
        finish(start.start + event.clientY - start.y)
      }} onLostPointerCapture={() => { drag.current = null }} onKeyDown={event => {
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
        event.preventDefault()
        finish(height + (event.key === 'ArrowUp' ? -20 : 20))
      }}><span aria-hidden="true" /></button>
  </section>
}
