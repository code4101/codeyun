import { useCallback, useEffect, useState, type PointerEvent } from 'react'
import { measureMenuEntryWidth } from '../measureMenuEntryWidth'

const widthKey = 'layout.mainAsideWidthPx'
const expandedMin = 200
const collapsedWidth = 64
const isCompact = () => window.innerWidth <= 900
const maxWidth = () => Math.min(420, Math.max(expandedMin, Math.floor(window.innerWidth * .72)))
const clampWidth = (width: number) => Math.min(maxWidth(), Math.max(expandedMin, Math.round(width)))

function readManualWidth() {
  try {
    const raw = localStorage.getItem(widthKey)
    return raw && Number.isFinite(Number(raw)) ? clampWidth(Number(raw)) : null
  } catch {
    return null
  }
}

export function useSidebarSizing() {
  const [compact, setCompact] = useState(isCompact)
  const [collapseOverride, setCollapseOverride] = useState<boolean | null>(null)
  const [manualWidth, setManualWidth] = useState(readManualWidth)
  const [autoWidth, setAutoWidth] = useState(expandedMin)
  const [resizing, setResizing] = useState(false)
  const [aside, setAside] = useState<HTMLElement | null>(null)
  const collapsed = collapseOverride ?? compact

  useEffect(() => {
    const onResize = () => {
      const next = isCompact()
      if (compact !== next) {
        setCompact(next)
        if (next) setCollapseOverride(previous => previous === false ? null : previous)
      }
      setManualWidth(width => width === null ? null : clampWidth(width))
    }
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [compact])

  const measure = useCallback(() => {
    if (!aside || aside.hidden || collapsed || manualWidth !== null) return
    const left = aside.getBoundingClientRect().left
    let content = 0
    for (const row of aside.querySelectorAll<HTMLElement>('[data-directory-row]')) {
      if (row.offsetParent === null) continue
      content = Math.max(content, row.getBoundingClientRect().left - left + measureMenuEntryWidth(row))
    }
    setAutoWidth(clampWidth(content + 12))
  }, [aside, collapsed, manualWidth])

  useEffect(() => {
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  }, [measure])

  useEffect(() => {
    try {
      if (manualWidth === null) localStorage.removeItem(widthKey)
      else localStorage.setItem(widthKey, String(manualWidth))
    } catch { /* Width remains usable for the current document. */ }
  }, [manualWidth])

  useEffect(() => {
    if (!resizing) return
    const previous = document.body.style.userSelect
    document.body.style.userSelect = 'none'
    return () => { document.body.style.userSelect = previous }
  }, [resizing])

  function startResize(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return
    event.preventDefault()
    event.currentTarget.setPointerCapture(event.pointerId)
    setResizing(true)
  }

  function resize(event: PointerEvent<HTMLDivElement>) {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      setManualWidth(clampWidth(event.clientX - (aside?.getBoundingClientRect().left ?? 0)))
    }
  }

  return {
    aside, setAside, collapsed, resizing, measure,
    width: collapsed ? collapsedWidth : manualWidth ?? autoWidth,
    toggle: () => setCollapseOverride(!collapsed),
    startResize, resize,
    stopResize: () => setResizing(false),
    resetWidth: () => setManualWidth(null),
  }
}
