import type { WikiTab } from './wikiTabs'

interface CatalogFacetOption {
  value: string
  label: string
  count: number
  html?: string
  color?: string
}

export type WikiCatalogFacetRow =
  | { kind: 'options'; key: string; label: string; value: string; options: CatalogFacetOption[];
      choose(value: string): void; more?: { label: string; toggle(): void } }
  | { kind: 'server'; value: string; options: readonly { value: string; label: string }[];
      choose(value: string): void }
  | { kind: 'view'; value: string; options: { value: string; label: string; choose(): void }[] }
  | { kind: 'range'; scheduleCount?: number; hideOlder: boolean; visibleCount: number; toggleOlder(): void }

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
  facets?: { target: HTMLDivElement; rows: WikiCatalogFacetRow[] }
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
