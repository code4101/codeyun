import React, { Fragment, useMemo, useState } from 'react'
import type { PdfOutlineEntry } from '@/api/pdfDocuments'
import { structuredPatternGroups } from './structuredBook'
import { usePdfBookSearch, type SearchScope, type SearchTarget } from './usePdfBookSearch'
import './pdfBookSearch.css'

interface Props {
  pdfId: number
  scope: SearchScope | null
  outline?: PdfOutlineEntry[]
  onNavigate: (hit: SearchTarget) => void
  onClearScope: () => void
  onSelectEntry: (id: string) => void
}

function normalizePattern(text: string) {
  return text.normalize('NFKC').toLowerCase().replace(/\s+/g, '')
}

/** OCR snippets are plain text with the search service's whitespace normalization. */
function Snippet({ text, term }: { text: string; term: string }) {
  if (!term) return text
  const parts: React.ReactNode[] = []
  const normalized = text.toLowerCase()
  let cursor = 0
  while (cursor < text.length) {
    const start = normalized.indexOf(term, cursor)
    if (start < 0) {
      parts.push(text.slice(cursor))
      break
    }
    if (start > cursor) parts.push(text.slice(cursor, start))
    parts.push(<mark>{text.slice(start, start + term.length)}</mark>)
    cursor = start + term.length
  }
  return parts.map((part, index) => <Fragment key={index}>{part}</Fragment>)
}

export function PdfBookSearch({ pdfId, scope, outline, onNavigate, onClearScope, onSelectEntry }: Props) {
  const [query, setQuery] = useState('')
  const [composing, setComposing] = useState(false)
  const [mode, setMode] = useState<'text' | 'patterns'>('text')
  const [chapter, setChapter] = useState('')
  const [patternQuery, setPatternQuery] = useState('')
  const patternGroups = useMemo(() => structuredPatternGroups(outline ?? []), [outline])
  const showPatterns = mode === 'patterns' && patternGroups.length > 0
  const { results, retry, togglePage, expandPage, retryPage } = usePdfBookSearch(pdfId, query, scope, !showPatterns && !composing)
  const patternTerm = normalizePattern(patternQuery)
  const filteredPatterns = showPatterns ? patternGroups
    .filter(group => !chapter || group.chapter.id === chapter)
    .map(group => ({
      ...group,
      patterns: group.patterns.filter(entry => normalizePattern(entry.title).includes(patternTerm)),
    })).filter(group => group.patterns.length > 0) : []
  const titleTerm = query.trim().toLowerCase()
  const titleMatches = titleTerm ? (outline ?? []).filter(entry => entry.page != null
    && entry.title.toLowerCase().includes(titleTerm)
    && (!scope || (entry.page >= scope.start && entry.page <= scope.end))) : []
  const snippetTerm = query.toLowerCase().replace(/\s/g, '')

  return <div className="book-search">
    {patternGroups.length > 0 && <div className="lookup-mode" role="group" aria-label="查阅方式">
      <button type="button" aria-pressed={!showPatterns} onClick={() => setMode('text')}>全书搜索</button>
      <button type="button" aria-pressed={showPatterns} onClick={() => setMode('patterns')}>模式索引</button>
    </div>}
    {showPatterns ? <>
      <input type="search" value={patternQuery} onChange={event => setPatternQuery(event.currentTarget.value)}
        placeholder="筛选模式名称" aria-label="筛选模式名称" />
      <select value={chapter} onChange={event => setChapter(event.currentTarget.value)} aria-label="按章节筛选模式">
        <option value="">全部章节</option>
        {patternGroups.map(group => <option key={group.chapter.id} value={group.chapter.id}>{group.chapter.title}</option>)}
      </select>
      {!filteredPatterns.length && <p role="status">没有符合条件的模式</p>}
      {filteredPatterns.map(group => <section key={group.chapter.id} className="pattern-group">
        {!chapter && <h3>{group.chapter.title}</h3>}
        {group.patterns.map(entry => <button key={entry.id} type="button" className="pattern-entry"
          onClick={() => onSelectEntry(entry.id)}><span>{entry.title}</span><small>{entry.page}</small></button>)}
      </section>)}
    </> : <>
      <div className="search-scope"><span>{scope ? `该节：${scope.title}` : '全书'}</span>
        {scope && <button type="button" onClick={onClearScope}>切换全书</button>}
      </div>
      {scope && <small>第 {scope.start}–{scope.end} 页</small>}
      <input type="search" value={query} onChange={event => setQuery(event.currentTarget.value)}
        onCompositionStart={() => setComposing(true)} onCompositionEnd={() => setComposing(false)}
        maxLength={120} placeholder="输入关键词" aria-label="搜索书中文字" />
      {titleMatches.length > 0 && <section className="title-matches" aria-label="目录匹配">
        <strong>目录匹配</strong>
        {titleMatches.map(entry => <button key={entry.id} type="button" onClick={() => onSelectEntry(entry.id)}>
          {entry.title} <small>第 {entry.page} 页</small>
        </button>)}
      </section>}
      {results.error ? <p role="alert">{results.error} <button type="button" onClick={retry}>重试</button></p>
        : results.busy ? <div className="search-progress" role="status"><span>搜索中…</span><progress aria-label="搜索进度" /></div>
          : titleTerm && <p>{results.total ? `${results.total} 处匹配` : '已识别页面中没有匹配'}</p>}
      {results.pages.map(({ page, count, snippet, loaded, matches, open, busy, error, limit }) => <section key={page} className="search-result">
        <div className="page-heading">
          <button type="button" className="page-jump" onClick={() => onNavigate({ page, occurrence: 0, query })}>
            <b>第 {page} 页</b>
            <span className="page-preview" title={snippet}><Snippet text={snippet ?? ''} term={snippetTerm} /></span>
          </button>
          <button type="button" className="page-expand" aria-expanded={open}
            aria-label={`${open ? '折叠' : '展开'}第 ${page} 页匹配`} onClick={() => togglePage(page)}>
            {count} 处 <span className="page-expand-chevron" aria-hidden="true" />
          </button>
        </div>
        {open && <>
          {matches.slice(0, limit).map(hit => <button key={hit.occurrence} type="button" disabled={results.busy} className="search-match"
            onClick={() => onNavigate({ ...hit, query })}><Snippet text={hit.snippet} term={snippetTerm} /></button>)}
          {(matches.length > limit || loaded < count) && <button type="button" className="expand-results" disabled={busy}
            aria-label={`展开第 ${page} 页的更多匹配结果`} onClick={() => expandPage(page)}>{busy ? '加载中…' : '...'}</button>}
          {error && <button type="button" onClick={() => retryPage(page)}>{error}</button>}
        </>}
      </section>)}
    </>}
  </div>
}
