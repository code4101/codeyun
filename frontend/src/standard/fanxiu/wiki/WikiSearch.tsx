import React, { useEffect, useState } from 'react'
import type { WikiCatalogActions, WikiCatalogSnapshot } from './wikiCatalogContract'

type SearchActions = Pick<WikiCatalogActions, 'setQuery' | 'search' | 'clearQuery' | 'clearHistory'>
  & Partial<Pick<WikiCatalogActions, 'nextSort' | 'selectStage'>>

type SearchSnapshot = Pick<WikiCatalogSnapshot,
  'tab' | 'query' | 'history' | 'placeholder' | 'loading' | 'stages' | 'sort' | 'total' | 'resultUnit'>

export function WikiSearch({ snapshot, actions }: { snapshot: SearchSnapshot; actions: SearchActions }) {
  const [draft, setDraft] = useState(snapshot.query)
  const [historyOpen, setHistoryOpen] = useState(false)
  useEffect(() => setDraft(snapshot.query), [snapshot.query, snapshot.tab])
  useEffect(() => setHistoryOpen(false), [snapshot.tab])

  function search(value: string) {
    setDraft(value)
    setHistoryOpen(false)
    actions.search(value)
  }

  return <form className="wiki-search" onSubmit={event => { event.preventDefault(); search(draft) }}>
    <div className="wiki-search-field" onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget)) setHistoryOpen(false)
    }} onKeyDown={event => { if (event.key === 'Escape') setHistoryOpen(false) }}>
      <input type="text" aria-label="图鉴搜索" placeholder={snapshot.placeholder}
        value={draft} onFocus={() => setHistoryOpen(true)} onChange={event => {
          setDraft(event.target.value)
          actions.setQuery(event.target.value)
          setHistoryOpen(true)
        }} />
      {draft && <button type="button" className="wiki-search-clear" aria-label="清除搜索" onClick={() => {
        setDraft('')
        actions.clearQuery()
        setHistoryOpen(true)
      }}>×</button>}
      {historyOpen && snapshot.history.length > 0 && <section className="wiki-search-history" aria-label="最近搜索">
        <header>最近搜索 <button type="button" onClick={() => { setHistoryOpen(false); actions.clearHistory() }}>清空</button></header>
        {snapshot.history.map(text => <button key={text} type="button" onClick={() => search(text)}>{text}</button>)}
      </section>}
    </div>
    <button type="submit" className="wiki-primary" disabled={snapshot.loading}>搜索</button>
    {snapshot.stages && <select aria-label="章节" value={snapshot.stages.selected} onChange={event => actions.selectStage?.(event.target.value)}>
      <option value="">全部章节</option>
      {snapshot.stages.items.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
    </select>}
    {snapshot.sort && <button type="button" aria-pressed={snapshot.sort.active} title={`切换到 ${snapshot.sort.next}`}
      onClick={actions.nextSort}>{snapshot.sort.label}</button>}
    <span className="wiki-search-result" aria-live="polite">{snapshot.total} {snapshot.resultUnit}</span>
  </form>
}
