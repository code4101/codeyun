import { useEffect, useRef, useState, type PointerEvent } from 'react'

const storageKey = 'volcano-princess:audio:list-pane-height'
const minimum = 190

function readHeight() {
  try {
    const saved = Number(localStorage.getItem(storageKey))
    return saved > 0 && Number.isFinite(saved) ? saved : null
  } catch { return null }
}

export function useAudioListHeight() {
  const [viewport, setViewport] = useState(window.innerHeight)
  const [manual, setManual] = useState(readHeight)
  const [resizing, setResizing] = useState(false)
  const drag = useRef<{ pointer: number; y: number; height: number; value: number } | null>(null)
  const maximum = Math.max(minimum, viewport - 390)
  const clamp = (height: number) => Math.round(Math.max(minimum, Math.min(maximum, height)))
  const height = clamp(manual ?? viewport * .42)

  useEffect(() => {
    const update = () => setViewport(window.innerHeight)
    window.addEventListener('resize', update)
    return () => window.removeEventListener('resize', update)
  }, [])

  function store(value: number) {
    setManual(value)
    try { localStorage.setItem(storageKey, String(value)) } catch { /* Keep the current height for this view. */ }
  }

  function begin(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || drag.current) return
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { pointer: event.pointerId, y: event.clientY, height, value: height }
    setResizing(true)
  }

  function move(event: PointerEvent<HTMLDivElement>) {
    const start = drag.current
    if (start?.pointer !== event.pointerId) return
    start.value = clamp(start.height + event.clientY - start.y)
    setManual(start.value)
  }

  function end(event: PointerEvent<HTMLDivElement>) {
    const start = drag.current
    if (start?.pointer !== event.pointerId) return
    drag.current = null
    setResizing(false)
    store(start.value)
  }

  return { height, resizing, separator: {
    'aria-valuemin': minimum, 'aria-valuemax': maximum, 'aria-valuenow': height,
    onPointerDown: begin, onPointerMove: move, onLostPointerCapture: end,
    onKeyDown: (event: React.KeyboardEvent<HTMLDivElement>) => {
      if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
      event.preventDefault()
      store(clamp(height + (event.key === 'ArrowDown' ? 16 : -16)))
    },
  } }
}
