import React, { useState } from 'react'
import { WikiSearch } from './WikiSearch'
import type { WikiCatalogSnapshot } from './wikiCatalogContract'
import type { WikiTab } from './wikiTabs'

const storageKey = 'fanxiu:wiki:search-history'

function loadHistories(): Record<string, unknown> {
  try { return JSON.parse(localStorage.getItem(storageKey) ?? '{}') ?? {} } catch { return {} }
}

export function wikiQueryValue(value: unknown) {
  return String((Array.isArray(value) ? value[0] : value) ?? '').trim()
}

export function normalizeWikiSearch(value: string) {
  return value.replace(/\s+/g, ' ').trim()
}

export function NativeCatalogSearch({ tab, query, placeholder, loading, total, resultUnit = '个对象', stages = null, sort = null,
  onStageChange, onSortChange, onChange, onSearch }: {
  tab: WikiTab
  query: string
  placeholder: string
  loading: boolean
  total: WikiCatalogSnapshot['total']
  resultUnit?: string
  stages?: WikiCatalogSnapshot['stages']
  sort?: WikiCatalogSnapshot['sort']
  onStageChange?: (stage: string) => void
  onSortChange?: () => void
  onChange: (value: string) => void
  onSearch: (value: string) => void
}) {
  const [history, setHistory] = useState<string[]>(() => {
    const rows = loadHistories()[tab]
    if (!Array.isArray(rows)) return []
    return [...new Set(rows.filter((row): row is string => typeof row === 'string').map(normalizeWikiSearch).filter(Boolean))].slice(0, 12)
  })
  function store(rows: string[]) {
    setHistory(rows)
    try { localStorage.setItem(storageKey, JSON.stringify({ ...loadHistories(), [tab]: rows })) } catch { /* Keep the history for this view. */ }
  }
  const needle = normalizeWikiSearch(query)
  return <WikiSearch snapshot={{ tab, query, history: needle ? history.filter(item => item.includes(needle)) : history,
    placeholder, loading, total, resultUnit, sort, stages }}
    actions={{
      setQuery: onChange,
      search: value => {
        const text = normalizeWikiSearch(value)
        if (text) store([text, ...history.filter(item => item !== text)].slice(0, 12))
        onSearch(value)
      },
      clearQuery: () => onSearch(''),
      clearHistory: () => store([]),
      selectStage: onStageChange,
      nextSort: onSortChange,
    }} />
}
