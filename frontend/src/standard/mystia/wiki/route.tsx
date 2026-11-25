import React, { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { getMystiaCatalogEntries, type MystiaCatalogKind } from '@/api/mystia'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { StandardPagination } from '@/components/StandardPagination'
import type { ReactRouteServices } from '@/router/reactRoute'
import { CatalogTable } from './CatalogTable'
import { CatalogDetails } from './CatalogDetails'
import { rowKey, tabs, type Row } from './catalogModel'
import './wiki.css'

const sizes = [20, 50, 100, 200]
const noRows: Row[] = []
type Sort = { sortBy: string; sortOrder: 'asc' | 'desc' | '' }
type Criteria = Sort & { kind: MystiaCatalogKind; query: string; page: number; pageSize: number }
const defaultSort: Sort = { sortBy: '', sortOrder: '' }

export default function MystiaWiki({ account }: ReactRouteServices) {
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <WikiCatalog key={account.getGeneration()} />
}

function WikiCatalog() {
  const [criteria, setCriteria] = useState<Criteria>({ kind: 'foods', query: '', page: 1, pageSize: 50, ...defaultSort })
  const [search, setSearch] = useState('')
  const [selectedId, setSelectedId] = useState('')
  const tab = tabs.find(tab => tab.kind === criteria.kind) ?? tabs[0]!
  const request = useCallback((signal: AbortSignal) => getMystiaCatalogEntries<Row>(criteria.kind, criteria, signal), [criteria])
  const { data, error, loading, retry } = useCatalogResource(request)
  const rows = data?.items ?? noRows
  const selected = rows.find(row => rowKey(row) === selectedId) ?? rows[0]
  const pane = useCatalogPaneHeight({ storageKey: 'mystia:wiki:list-pane-height', minimum: 180,
    adaptiveHeight: height => Math.floor(Math.max(420, height - 210) * .55),
    maximumHeight: height => Math.max(220, Math.max(420, height - 210) - 180) })

  useEffect(() => {
    if (search === criteria.query) return
    const timer = window.setTimeout(() => setCriteria(value => ({ ...value, query: search, page: 1 })), 200)
    return () => window.clearTimeout(timer)
  }, [search, criteria.query])

  useEffect(() => {
    if (data) setSelectedId(selected ? rowKey(selected) : '')
  }, [data, selected])

  function chooseKind(kind: MystiaCatalogKind) {
    if (kind !== criteria.kind) setCriteria(value => ({ ...value, ...defaultSort, query: search, kind, page: 1 }))
  }

  function toggleSort(key: string) {
    setCriteria(value => {
      const sort: Sort = value.sortBy !== key ? { sortBy: key, sortOrder: 'asc' } :
        value.sortOrder === 'asc' ? { sortBy: key, sortOrder: 'desc' } : defaultSort
      return { ...value, ...sort, query: search, page: 1 }
    })
  }

  return <section className="mystia-wiki-page" aria-label="东方夜雀食堂图鉴">
    <header className="wiki-toolbar">
      <div className="wiki-kinds" role="group" aria-label="图鉴分类">
        {tabs.map(option => <button type="button" key={option.kind} aria-pressed={option.kind === tab.kind}
          onClick={() => chooseKind(option.kind)}>{option.label}</button>)}
      </div>
      <input className="wiki-search" type="search" aria-label="搜索名称、描述、标签、素材" placeholder="搜索名称、描述、标签、素材"
        value={search} onChange={event => setSearch(event.target.value)} />
    </header>
    <div className={`wiki-body${pane.resizing ? ' is-resizing' : ''}`}>
      <CatalogViewport label={`${tab.label}列表`} className="wiki-list" style={{ height: pane.height }}>
        {error ? <p role="alert">{error} <button type="button" onClick={retry}>重试</button></p> :
          <CatalogTable tab={tab} rows={rows} selected={selected} loading={loading} {...criteria} select={setSelectedId} sort={toggleSort} />}
      </CatalogViewport>
      {data && data.total > 0 && <div className="wiki-pagination"><StandardPagination page={data.page} pageSize={data.page_size} total={data.total}
        pageSizeOptions={sizes} onPageChange={page => setCriteria(value => ({ ...value, page }))}
        onPageSizeChange={pageSize => setCriteria(value => ({ ...value, pageSize, page: 1 }))} /></div>}
      <div className="wiki-resizer" role="separator" aria-label="调整图鉴列表高度" aria-orientation="horizontal" tabIndex={0}
        {...pane.separator}><span /></div>
      {selected && <CatalogViewport label="图鉴详情" className="wiki-detail">
        <CatalogDetails key={`${tab.kind}:${rowKey(selected)}`} row={selected} tab={tab} />
      </CatalogViewport>}
    </div>
  </section>
}
