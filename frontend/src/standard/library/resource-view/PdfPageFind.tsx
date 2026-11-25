import React, { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { findPageText, indexPageText, joinHighlightRects, type HighlightRect } from './pageTextSearch'
import './pdfPageFind.css'

export interface PageFindRequest {
  query: string
  occurrence: number
  page?: number
}

interface Props {
  surface: { root: HTMLElement } | null
  enabled: boolean
  active: boolean
  continuous: boolean
  request: PageFindRequest | null
}

type Hits = ReturnType<typeof findPageText>

interface Matches {
  root: HTMLElement | null
  hits: Hits
  rects: HighlightRect[][]
  current: number
}

const EMPTY_MATCHES: Matches = { root: null, hits: [], rects: [], current: 0 }

function measureMatches(root: HTMLElement, hits: Hits, occurrence: number, page?: number, previous?: Hits[number]) {
  const retained = previous ? hits.findIndex(hit => hit.start.node === previous.start.node
    && hit.start.start === previous.start.start) : -1
  const candidates = page ? hits.flatMap((hit, index) => hit.start.node.parentElement
    ?.closest<HTMLElement>('[data-source-pages]')?.dataset.sourcePages?.split(',').includes(String(page)) ? [index] : []) : []
  const current = retained >= 0 ? retained : candidates.length
    ? candidates[Math.min(occurrence, candidates.length - 1)]!
    : Math.min(occurrence, Math.max(0, hits.length - 1))
  const bounds = root.getBoundingClientRect()
  const range = root.ownerDocument.createRange()
  const rects = hits.map(hit => {
    range.setStart(hit.start.node, hit.start.start)
    range.setEnd(hit.end.node, hit.end.end)
    return joinHighlightRects([...range.getClientRects()].filter(rect => rect.width && rect.height)
      .map(rect => ({ x: rect.left - bounds.left, y: rect.top - bounds.top, width: rect.width, height: rect.height })))
  })
  return { root, hits, rects, current }
}

function scrollToMatch({ root, rects, current }: Matches) {
  const scroller = root?.closest<HTMLElement>('.pdf-page-scroll, .pdf-continuous-scroll, .reading-scroll')
  const target = rects[current]?.[0]
  if (!root || !scroller || !target) return
  const bounds = root.getBoundingClientRect()
  const view = scroller.getBoundingClientRect()
  scroller.scrollTo({
    top: scroller.scrollTop + bounds.top + target.y - view.top - view.height / 3,
    left: scroller.scrollLeft + bounds.left + target.x - view.left - view.width / 3,
    behavior: 'auto',
  })
}

export function PdfPageFind({ surface, enabled, active, continuous, request }: Props) {
  const [opened, setOpened] = useState(false)
  const [query, setQuery] = useState('')
  const [matches, setMatches] = useState(EMPTY_MATCHES)
  const input = useRef<HTMLInputElement>(null)
  const focusInput = useRef(false)
  const lastSearch = useRef<{ surface: Props['surface']; request: Props['request']; query: string } | null>(null)
  const requested = useRef<PageFindRequest | null>(null)
  const pending = useRef<(() => Matches) | null>(null)
  const latestMatches = useRef(EMPTY_MATCHES)
  const textIndex = useRef<ReturnType<typeof indexPageText>>([])

  function showMatches(next: Matches, scroll: boolean) {
    latestMatches.current = next
    setMatches(next)
    if (scroll) scrollToMatch(next)
  }

  useLayoutEffect(() => {
    if (lastSearch.current?.request !== request) {
      requested.current = request
      if (request) {
        lastSearch.current = null
        setQuery(request.query)
        setOpened(true)
        if (!opened || query !== request.query) return
      }
    }
    const prior = lastSearch.current
    lastSearch.current = { surface, request, query }
    if (!opened || !enabled || !surface) {
      textIndex.current = []
      showMatches(EMPTY_MATCHES, false)
      return
    }
    if (!active) {
      textIndex.current = []
      return
    }
    const queryChanged = !!prior && query !== prior.query
    if (queryChanged && query !== requested.current?.query) requested.current = null
    const scroll = !continuous || !prior || prior.surface?.root !== surface.root || queryChanged
    if (prior?.surface !== surface || !textIndex.current.length) textIndex.current = indexPageText(surface.root)
    const search = () => {
      pending.current = null
      const selection = requested.current
      const hits = findPageText(textIndex.current, query)
      const previous = scroll ? undefined : latestMatches.current.hits[latestMatches.current.current]
      const next = measureMatches(surface.root, hits, selection?.occurrence ?? 0, continuous ? selection?.page : undefined, previous)
      showMatches(next, scroll)
      return next
    }
    if (!queryChanged || prior.surface !== surface) {
      search()
      return
    }
    const timer = window.setTimeout(search, 120)
    pending.current = () => {
      window.clearTimeout(timer)
      return search()
    }
    return () => {
      window.clearTimeout(timer)
      pending.current = null
    }
  }, [active, continuous, enabled, opened, query, request, surface])

  useLayoutEffect(() => {
    if (!active || !enabled) return
    const handleKey = (event: globalThis.KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'f') {
        event.preventDefault()
        event.stopImmediatePropagation()
        if (!opened) {
          focusInput.current = true
          setOpened(true)
        } else {
          input.current?.focus()
          input.current?.select()
        }
      } else if (opened && event.key === 'Escape') {
        event.preventDefault()
        event.stopImmediatePropagation()
        setOpened(false)
      }
    }
    window.addEventListener('keydown', handleKey, true)
    return () => window.removeEventListener('keydown', handleKey, true)
  }, [active, enabled, opened])

  useLayoutEffect(() => {
    if (opened && focusInput.current && input.current) {
      focusInput.current = false
      input.current.focus()
      input.current.select()
    }
  }, [opened])

  function step(direction: number) {
    requested.current = null
    const next = pending.current?.() ?? latestMatches.current
    const count = next.hits.length
    if (count) showMatches({ ...next, current: (next.current + direction + count) % count }, true)
  }

  function handleInputKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
    event.preventDefault()
    event.stopPropagation()
    step(event.shiftKey ? -1 : 1)
  }

  if (!active || !enabled || !opened) return null
  const label = continuous ? '查找已加载正文' : '查找当前页'
  const paintTarget = matches.root === surface?.root ? matches.root?.parentElement : null
  return <>
    <div className="page-find" role="search" aria-label={continuous ? label : '查找当前 PDF 页'}>
      <input ref={input} value={query} placeholder={label} aria-label={label}
        onChange={event => setQuery(event.currentTarget.value)} onKeyDown={handleInputKey} />
      <span className="find-count" aria-live="polite">{surface
        ? `${matches.hits.length ? matches.current + 1 : 0} / ${matches.hits.length}` : '文字准备中'}</span>
      <button type="button" disabled={!matches.hits.length} aria-label="上一处" onClick={() => step(-1)}>↑</button>
      <button type="button" disabled={!matches.hits.length} aria-label="下一处" onClick={() => step(1)}>↓</button>
      <button type="button" aria-label="关闭查找" onClick={() => setOpened(false)}>×</button>
    </div>
    {paintTarget && matches.rects.length > 0 && createPortal(<svg className="find-paint" aria-hidden="true">
      {matches.rects.map((boxes, hitIndex) => <g key={hitIndex}
        className={hitIndex === matches.current ? 'find-hit is-active' : 'find-hit'}>
        {boxes.map(({ x, y, width, height }, index) => <rect key={index} x={x} y={y} width={width} height={height} />)}
      </g>)}
    </svg>, paintTarget)}
  </>
}
