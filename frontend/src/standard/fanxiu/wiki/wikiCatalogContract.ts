import type { WikiTab } from './wikiTabs'

export interface WikiCatalogSnapshot {
  tab: WikiTab
  query: string
  history: string[]
  placeholder: string
  loading: boolean
  total: number | string
  resultUnit: string
  sort: { label: string; next: string; active: boolean } | null
  stages: { items: Array<{ id: string; label: string }>; selected: string } | null
}

export interface WikiCatalogActions {
  chooseTab: (tab: WikiTab) => void
  setQuery: (query: string) => void
  search: (query: string) => void
  clearQuery: () => void
  clearHistory: () => void
  nextSort: () => void
  selectStage?: (stage: string) => void
}
