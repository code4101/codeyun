import React, { useEffect, useMemo, useRef, useState } from 'react'
import { EBOOK_SEARCH_LIMIT, searchEbook, type EbookSearchArticle, type EbookSearchHit } from './ebookFullText'
import { useReaderOverflowTail } from './useReaderOverflowTail'
import './ebookSearchPanel.css'

interface Props {
  corpus: readonly EbookSearchArticle[]
  resetVersion: number
  onSelect: (hit: EbookSearchHit, query: string) => void
  onClear: () => void
}

export function EbookSearchPanel(props: Props) {
  return <SearchPanel key={props.resetVersion} {...props} />
}

function SearchPanel({ corpus, onSelect, onClear }: Props) {
  const [text, setText] = useState('')
  const [query, setQuery] = useState('')
  const [composing, setComposing] = useState(false)
  const view = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const term = text.trim()
  const { results, total, chapterCount } = useMemo(() => searchEbook(corpus, query), [corpus, query])
  const pending = Boolean(term && (composing || term !== query))
  useReaderOverflowTail(view, content)

  useEffect(() => {
    if (!term || composing || term === query) return
    const timer = setTimeout(() => setQuery(term), 180)
    return () => clearTimeout(timer)
  }, [term, composing, query])

  function change(next: string) {
    setText(next)
    if (!next.trim()) {
      setQuery('')
      onClear()
    }
  }

  return <div className="book-search-tool">
    <div className="book-search-input">
      <input type="search" placeholder="搜索全文" aria-label="搜索全文" value={text}
        onCompositionStart={() => setComposing(true)} onCompositionEnd={() => setComposing(false)}
        onChange={event => change(event.currentTarget.value)}
        onKeyDown={event => {
          if (event.key !== 'Enter' || event.nativeEvent.isComposing || composing || !term) return
          event.preventDefault()
          const first = pending ? searchEbook(corpus, term).results[0] : results[0]
          if (pending) setQuery(term)
          if (first) onSelect(first, term)
        }} />
      {text && <button type="button" aria-label="清除搜索" onClick={event => {
        change('')
        event.currentTarget.parentElement?.querySelector('input')?.focus()
      }}>×</button>}
    </div>
    <div className="book-search-panel" aria-live="polite">
      <div className="book-search-summary">
        <span>{pending ? '搜索中…' : `${total} 处 · ${chapterCount} 章`}</span>
        {!pending && total > EBOOK_SEARCH_LIMIT && <span>显示前 {EBOOK_SEARCH_LIMIT} 处</span>}
      </div>
      <div ref={view} className="book-search-results" hidden={pending || !results.length}>
        <div ref={content}>
          {results.map(hit => <button key={JSON.stringify([hit.anchor, hit.matchOrdinal])} type="button"
            className="book-search-result" onClick={() => onSelect(hit, query)}>
            <strong>{hit.title}</strong>
            <span className="book-search-snippet">{hit.before}<mark>{hit.match}</mark>{hit.after}</span>
          </button>)}
        </div>
      </div>
      {!pending && !results.length && <div className="book-search-empty">{query ? '没有找到相关正文' : '输入关键词搜索全书'}</div>}
    </div>
  </div>
}
