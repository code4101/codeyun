import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { OTHER } from '@lingnet/combosPresentation'
import { useConversationPopover } from './useConversationPopover'

function viewport() {
  return { width: window.innerWidth, height: window.innerHeight }
}

export function ComboModelPreview({ family, models, active, choose }: {
  family: string; models: string[]; active: boolean; choose: () => void
}) {
  const id = useId()
  const anchor = useRef<HTMLButtonElement>(null)
  const preview = useRef<HTMLDivElement>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const focusPreview = useRef(false)
  const [open, setOpen] = useState(false)
  const [size, setSize] = useState(viewport)
  const [query, setQuery] = useState('')
  const [page, setPage] = useState(0)
  useConversationPopover(active && open, anchor, preview, 'bottom-start', undefined, 'fixed')

  function close() {
    clearTimeout(timer.current)
    focusPreview.current = false
    setOpen(false)
    setQuery('')
    setPage(0)
  }
  function hover(visible: boolean) {
    clearTimeout(timer.current)
    if (visible && open) return
    timer.current = setTimeout(visible ? () => { setSize(viewport()); setOpen(true) } : close, visible ? 200 : 100)
  }

  useEffect(() => {
    if (!active) close()
    return () => clearTimeout(timer.current)
  }, [active])
  useEffect(() => {
    if (!open) return
    const resize = () => { setSize(viewport()); setPage(0) }
    const outside = (event: PointerEvent) => {
      const target = event.target
      if (target instanceof Node && !anchor.current?.contains(target) && !preview.current?.contains(target)) close()
    }
    window.addEventListener('resize', resize)
    document.addEventListener('pointerdown', outside)
    return () => {
      window.removeEventListener('resize', resize)
      document.removeEventListener('pointerdown', outside)
    }
  }, [open])
  useLayoutEffect(() => {
    if (!open || !focusPreview.current) return
    focusPreview.current = false
    const surface = preview.current
    const control = surface?.querySelector('input') ?? surface
    control?.focus()
  }, [open])

  const text = query.trim().toLowerCase()
  const filtered = models.filter(model => model.toLowerCase().includes(text))
  const available = Math.max(1, size.width - 64)
  const longest = filtered.reduce((length, model) => Math.max(length, model.length), 0)
  const columnWidth = Math.min(available, Math.max(140, longest * 7 + 6))
  const maxColumns = Math.max(1, Math.floor((available + 20) / (columnWidth + 20)))
  const maxRows = Math.max(1, Math.min(18, Math.floor((size.height - 180) / 20)))
  const pageSize = maxColumns * maxRows
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize))
  const index = Math.min(page, pages - 1)
  const items = filtered.slice(index * pageSize, (index + 1) * pageSize)
  const columns = Math.max(1, Math.min(maxColumns, Math.ceil(items.length / maxRows)))
  const rows = Math.max(1, Math.ceil(items.length / columns))

  function focusContents() {
    clearTimeout(timer.current)
    if (open) {
      const surface = preview.current
      const control = surface?.querySelector('input') ?? surface
      control?.focus()
    } else {
      focusPreview.current = true
      setSize(viewport())
      setOpen(true)
    }
  }

  return <>
    <button ref={anchor} type="button" data-other={family === OTHER || undefined} aria-controls={active && open ? id : undefined} aria-keyshortcuts="ArrowDown"
      onPointerEnter={event => { if (event.pointerType !== 'touch') hover(true) }}
      onPointerLeave={event => { if (event.pointerType !== 'touch' && !preview.current?.contains(document.activeElement)) hover(false) }}
      onKeyDown={event => {
        if (event.key === 'ArrowDown') { event.preventDefault(); focusContents() }
        if (event.key === 'Escape' && open) { event.stopPropagation(); close() }
      }} onClick={() => { close(); choose() }}>
      {family}{models.length > 1 ? ` ${models.length}` : ''}
    </button>
    {active && open && createPortal(<div ref={preview} id={id} className="combo-model-hover" role="region"
      aria-label={`${family} 供应型号`} tabIndex={-1}
      onPointerEnter={() => clearTimeout(timer.current)}
      onPointerLeave={() => { if (!preview.current?.contains(document.activeElement)) hover(false) }}
      onBlur={event => { if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) close() }}
      onKeyDown={event => {
        if (event.key === 'Escape') { event.stopPropagation(); close(); anchor.current?.focus() }
      }}>
      {models.length > 40 && <input type="search" aria-label="搜索模型" placeholder="搜索模型" value={query}
        onChange={event => { setQuery(event.currentTarget.value); setPage(0) }} />}
      {items.length ? <ul style={{ gridTemplateRows: `repeat(${rows}, 20px)`, gridTemplateColumns: `repeat(${columns}, ${columnWidth}px)` }}>
        {items.map(model => <li key={model} title={model}>{model}</li>)}
      </ul> : <p>没有匹配的模型</p>}
      {pages > 1 && <footer>
        <button type="button" disabled={!index} aria-label="上一页" onClick={() => setPage(index - 1)}>‹</button>
        <span>{index + 1} / {pages}</span>
        <button type="button" disabled={index + 1 >= pages} aria-label="下一页" onClick={() => setPage(index + 1)}>›</button>
      </footer>}
    </div>, document.body)}
  </>
}
