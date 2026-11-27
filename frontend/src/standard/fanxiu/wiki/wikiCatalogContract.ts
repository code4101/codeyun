import type { WikiTab } from './wikiTabs'
import type { WikiActivityDetailView } from './WikiActivityDetail'
import type { WikiGongfaDetailView, WikiGongfaOverviewView } from './WikiGongfaDetail'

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

export interface WikiCatalogRow {
  id: string
  name: string
  iconText: string
  iconUrl: string
  meta: string
  preview: string
  stale?: boolean
  quality?: { title: string; html: string }
  documentHref?: string
}

export interface WikiActivityPeriod {
  title: string
  days: { key: string; dayLabel: string; weekdayLabel: string; isToday: boolean }[]
  gridStyle: Record<string, string>
  rows: {
    key: string; id: string; name: string; rangeLabel: string
    left: number; width: number; top: number; labelLeft: number; labelTop: number; labelWidth: number
    segments: { key: string; kind: string; label: string; left: number; width: number }[]
  }[]
  setScrollElement(element: HTMLDivElement | null): void
}

export interface WikiCatalogSidebarSnapshot {
  content: { kind: 'gongfa' | 'activity' | 'document'; rows: WikiCatalogRow[] } | { kind: 'period'; period: WikiActivityPeriod | null }
  loading: boolean
  selectedId: string
  select(id: string): void
  showContextMenu(event: MouseEvent, id: string): void
  pagination?: { page: number; pageSize: number; pageCount: number; total: number; pageSizeOptions: readonly number[];
    onPageChange(page: number): void; onPageSizeChange(size: number): void }
}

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
  facets: WikiCatalogFacetRow[]
  sidebar: WikiCatalogSidebarSnapshot
  activityDetail?: WikiActivityDetailView
  gongfaDetail?: WikiGongfaDetailView
  gongfaOverview?: WikiGongfaOverviewView
  detailLoading: boolean
  objectLabel: string
  period?: { height: number; resizing: boolean }
  contextMenu?: { x: number; y: number; href: string }
  notice?: { kind: 'success' | 'warning' | 'error' | 'info'; message: string }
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
