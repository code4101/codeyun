import React, { useLayoutEffect, useRef, useState } from 'react'
import { clampPaginationPage, DEFAULT_PAGE_SIZES, normalizePageSizes, paginationPageCount } from './paginationModel'
import './standardPagination.css'

interface Props {
  page: number
  pageSize: number
  total: number
  pageCount?: number
  pageSizeOptions?: readonly number[]
  showPageSize?: boolean
  showFixedPageSize?: boolean
  disabled?: boolean
  onPageChange: (page: number) => void
  onPageSizeChange?: (pageSize: number) => void
}

export function StandardPagination({
  page, pageSize, total, pageCount, pageSizeOptions = DEFAULT_PAGE_SIZES, showPageSize = true, showFixedPageSize = false,
  disabled = false, onPageChange, onPageSizeChange,
}: Props) {
  const [draft, setDraft] = useState<string | null>(null)
  const editing = draft !== null
  const input = useRef<HTMLInputElement>(null)
  const cancelled = useRef(false)
  const count = paginationPageCount(total, pageSize, pageCount)
  const current = clampPaginationPage(page, count)

  useLayoutEffect(() => {
    if (!editing) return
    input.current?.focus()
    input.current?.select()
  }, [editing])

  function goTo(value: number) {
    if (disabled || !Number.isFinite(value)) return
    const target = clampPaginationPage(value, count)
    if (target !== page) onPageChange(target)
  }

  function startEdit() {
    cancelled.current = false
    setDraft(String(current))
  }

  function finishEdit() {
    if (!cancelled.current) goTo(Number.parseInt(draft?.trim() ?? '', 10))
    setDraft(null)
  }

  return <nav className="react-standard-pagination" aria-label="分页">
    {showPageSize && <select aria-label="每页条数" value={pageSize} disabled={disabled} onChange={event => onPageSizeChange?.(Number(event.target.value))}>
      {normalizePageSizes(pageSizeOptions).map(size => <option key={size} value={size}>{size}条/页</option>)}
    </select>}
    {!showPageSize && showFixedPageSize && <span className="pagination-size-label">每页 {pageSize} 条</span>}
    <div className="pagination-nav">
      <button type="button" className="pagination-arrow" aria-label="上一页" title="上一页" disabled={disabled || current <= 1}
        onClick={() => goTo(current - 1)}>‹</button>
      {editing ? <input ref={input} className="pagination-input" value={draft} inputMode="numeric"
        aria-label={`当前页，共 ${count} 页`} onChange={event => setDraft(event.target.value)} onBlur={finishEdit}
        onKeyDown={event => {
          if (event.key !== 'Escape' && event.key !== 'Enter') return
          event.preventDefault()
          cancelled.current = event.key === 'Escape'
          event.currentTarget.blur()
        }} /> :
        <button type="button" className="pagination-status" title="双击编辑当前页" aria-label={`当前页 ${current}，共 ${count} 页`}
          disabled={disabled} onDoubleClick={startEdit} onClick={event => { if (event.detail === 0) startEdit() }}>
          <b>{current}</b><span>/{count}</span>
        </button>}
      <button type="button" className="pagination-arrow" aria-label="下一页" title="下一页" disabled={disabled || current >= count}
        onClick={() => goTo(current + 1)}>›</button>
    </div>
  </nav>
}
