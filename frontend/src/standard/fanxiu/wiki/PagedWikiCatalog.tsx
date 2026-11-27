import React, { useEffect, useRef, useState, type MouseEvent, type ReactNode } from 'react'
import { StandardPagination } from '@/components/StandardPagination'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref, type BrowserQuery } from '@/router/resolveCompatibility'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { rankingError } from '../schedule/rankingError'
import { NativeCatalogSearch, wikiQueryValue } from './NativeCatalogSearch'
import { PAGE_CONFIG_STORAGE_KEY, type WikiTab } from './wikiTabs'
import './pagedWikiCatalog.css'
import './wikiCatalogFacets.css'

const pageSizes = [20, 50, 100, 200]
type PageResult<Row> = {
  items: Row[]
  total: number
  catalogPath?: string
  stage_options?: Array<{ id?: string | number; name?: string; level_count?: number }>
  groupCounts?: Record<string, number>
  prefiltered?: number
}
type PageQuery = { query: string; limit: number; offset: number; stage?: string; group?: string }

export interface PagedWikiSource<Row, Detail> {
  tab: WikiTab
  label: string
  placeholder: string
  stagePreferenceKey?: string
  groupFilter?: { preferenceKey: string; options: readonly { value: string; label: string }[] }
  keyOf: (row: Row) => string
  search: (params: PageQuery) => Promise<PageResult<Row>>
  searchImage?: (image: File, params: PageQuery) => Promise<PageResult<Row>>
  loadDetail?: (id: string) => Promise<Detail>
  detailFromRow?: (row: Row) => Detail
}

function preferences() {
  try { return JSON.parse(localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) ?? '{}') ?? {} }
  catch { return {} }
}

export function PagedWikiCatalog<Row, Detail>({ services, source, renderRow, renderDetail, renderImageSearch, onRowContextMenu }: {
  services: ReactRouteServices
  source: PagedWikiSource<Row, Detail>
  renderRow: (row: Row) => ReactNode
  renderDetail: (detail: Detail, selectedRow?: Row, catalogPath?: string) => ReactNode
  renderImageSearch?: (image: File, prefiltered: number | undefined, clear: () => void) => ReactNode
  onRowContextMenu?: (event: MouseEvent<HTMLButtonElement>, row: Row) => void
}) {
  const { account, route, navigation } = services
  const { tab, label, keyOf, search, searchImage, loadDetail, detailFromRow, stagePreferenceKey, groupFilter } = source
  const routeQuery = wikiQueryValue(route.query.q)
  const routeId = wikiQueryValue(route.query.id)
  const [draft, setDraft] = useState(routeQuery)
  const [request, setRequest] = useState(() => {
    const saved = preferences()
    const page = Math.floor(Number(saved.page))
    const size = Math.floor(Number(saved.pageSize))
    const group = groupFilter && String(saved[groupFilter.preferenceKey] ?? '').trim().toLowerCase()
    return { query: routeQuery, stage: stagePreferenceKey ? String(saved[stagePreferenceKey] ?? '') : undefined,
      group: groupFilter?.options.find(option => option.value === group)?.value ?? '',
      image: null as File | null,
      page: Number.isFinite(page) && page > 0 ? page : 1,
      pageSize: pageSizes.includes(size) ? size : 50 }
  })
  const [result, setResult] = useState<PageResult<Row>>()
  const [finished, setFinished] = useState<{ request: typeof request; error?: string }>()
  const [detail, setDetail] = useState<{ id: string; item?: Detail; error?: string }>()
  const listRef = useRef<HTMLDivElement>(null)
  const hasRowContextMenu = !!onRowContextMenu
  const cache = useRef(new Map<string, Detail>())
  const loading = finished?.request !== request
  const listError = !loading && finished?.error
  const rows = result?.items ?? []
  const matchingRow = rows.find(item => keyOf(item) === routeId)
  const selectedId = (loadDetail || matchingRow ? routeId : '') || (rows.length ? keyOf(rows[0]) : '')
  const row = routeId === selectedId ? matchingRow : rows[0]
  const selected = (row === undefined ? undefined : detailFromRow?.(row)) ?? (detail?.id === selectedId ? detail.item : undefined)
  const detailError = detail?.id === selectedId ? detail.error : undefined

  function replaceSelection(id: string, queryText = routeQuery) {
    if (id === routeId && queryText === routeQuery && route.query.tab === tab) return
    const query: BrowserQuery = { ...route.query, tab }
    if (id) query.id = id
    else delete query.id
    if (queryText) query.q = queryText
    else delete query.q
    navigation.replaceCurrent?.(route.fullPath, compatibilityHref({ path: route.path, hash: route.hash, query }))
  }

  useEffect(() => {
    setDraft(routeQuery)
    setRequest(previous => previous.query === routeQuery ? previous : { ...previous, query: routeQuery, page: 1 })
  }, [routeQuery])

  useEffect(() => {
    if (hasRowContextMenu && listRef.current) return registerContextMenuSurface(listRef.current, { selector: '.object-row' })
  }, [hasRowContextMenu])

  useEffect(() => {
    try {
      const saved = { ...preferences(), page: request.page, pageSize: request.pageSize }
      if (stagePreferenceKey) saved[stagePreferenceKey] = request.stage
      if (groupFilter) saved[groupFilter.preferenceKey] = request.group
      localStorage.setItem(PAGE_CONFIG_STORAGE_KEY, JSON.stringify(saved))
    }
    catch { /* Keep preferences in the current view. */ }
  }, [request.page, request.pageSize, request.stage, request.group, stagePreferenceKey, groupFilter])

  useEffect(() => {
    let cancelled = false
    const generation = account.getGeneration()
    const current = () => !cancelled && account.getGeneration() === generation
    const params = { query: request.query, stage: request.stage, group: groupFilter ? request.group : undefined,
      limit: request.pageSize, offset: (request.page - 1) * request.pageSize }
    const read = request.image && searchImage ? searchImage(request.image, params) : search(params)
    void read.then(data => {
      if (!current()) return
      const lastPage = Math.max(1, Math.ceil(data.total / request.pageSize))
      if (request.page > lastPage) { setRequest({ ...request, page: lastPage }); return }
      if (loadDetail && detailFromRow) for (const item of data.items) cache.current.set(keyOf(item), detailFromRow(item))
      setResult(data)
      setFinished({ request })
    }).catch(error => {
      if (!current()) return
      if (!loadDetail) setResult(undefined)
      setFinished({ request, error: rankingError(error, `读取${label}失败`) })
    })
    return () => { cancelled = true }
  }, [account, request, search, searchImage, loadDetail, detailFromRow, keyOf, label, groupFilter])

  useEffect(() => {
    if (loading || (listError && loadDetail) || selectedId === routeId) return
    replaceSelection(selectedId)
  }, [loading, listError, loadDetail, selectedId, routeId])

  useEffect(() => {
    if (!loadDetail || loading || listError || !selectedId || (detailFromRow && row !== undefined)) return
    const cached = cache.current.get(selectedId)
    if (cached !== undefined) { setDetail({ id: selectedId, item: cached }); return }
    let cancelled = false
    const generation = account.getGeneration()
    const current = () => !cancelled && account.getGeneration() === generation
    setDetail(currentDetail => currentDetail?.id === selectedId ? undefined : currentDetail)
    void loadDetail(selectedId).then(item => {
      if (!current()) return
      cache.current.set(selectedId, item)
      setDetail({ id: selectedId, item })
    }).catch(error => {
      if (current()) setDetail({ id: selectedId, error: rankingError(error, `读取${label}详情失败`) })
    })
    return () => { cancelled = true }
  }, [account, selectedId, row, loading, listError, detailFromRow, loadDetail, label])

  function changePage(page: number, pageSize = request.pageSize, queryText = draft, stage = request.stage, group = request.group,
    image = request.image) {
    const query = queryText.trim()
    setRequest({ page, pageSize, query, stage, group, image })
    replaceSelection('', routeQuery ? query : '')
  }

  useEffect(() => {
    if (!searchImage) return
    function paste(event: ClipboardEvent) {
      for (const item of Array.from(event.clipboardData?.items ?? [])) {
        if (!item.type.startsWith('image/')) continue
        const file = item.getAsFile()
        if (!file) continue
        event.preventDefault()
        const type = file.type || item.type
        const extension = type.split('/')[1] || 'png'
        const image = new File([file], `剪贴板截图.${extension === 'jpeg' ? 'jpg' : extension}`, { type })
        changePage(1, request.pageSize, draft, request.stage, request.group, image)
        return
      }
    }
    window.addEventListener('paste', paste)
    return () => window.removeEventListener('paste', paste)
  }, [searchImage, request, draft, navigation, route])

  return <section className="wiki-object-catalog" aria-label={`${label}图鉴`}>
    <NativeCatalogSearch tab={tab} query={draft} placeholder={source.placeholder} loading={loading} total={result?.total ?? 0}
      stages={stagePreferenceKey ? { selected: request.stage ?? '', items: (result?.stage_options ?? []).flatMap(option => option.id == null ? [] : [{
        id: String(option.id), label: `${option.name || option.id}${option.level_count ? ` (${option.level_count})` : ''}`,
      }]) } : null} onStageChange={stage => { cache.current.clear(); changePage(1, request.pageSize, draft, stage) }}
      onChange={setDraft} onSearch={value => {
        setDraft(value)
        cache.current.clear()
        changePage(1, request.pageSize, value, request.stage, request.group, null)
      }} />
    {listError && <p role="alert">{listError}</p>}
    <div className={`catalog-layout${groupFilter ? ' catalog-layout-with-facets' : ''}`}>
      {request.image && renderImageSearch?.(request.image, loading ? undefined : result?.prefiltered,
        () => changePage(1, request.pageSize, draft, request.stage, request.group, null))}
      {groupFilter && <div className="facet-panel"><div className="facet-row" role="group" aria-label="类型">
        <span className="facet-label">类型</span><span className="facet-options">{groupFilter.options.map(({ value, label }) => {
          const count = result?.groupCounts?.[value] ?? 0
          return <button className="facet-option" type="button" key={value} aria-pressed={request.group === value}
            disabled={request.group !== value && count <= 0} onClick={() => changePage(1, request.pageSize, draft, request.stage, value)}>
            <span>{label}</span><small>{count}</small>
          </button>
        })}</span>
      </div></div>}
      <div className="object-workspace">
        <aside className="object-list" aria-label={`${label}列表`} aria-busy={loading}>
          <div className="object-list-scroll" ref={listRef}>
            {rows.map((item, index) => {
              const id = keyOf(item)
              return <button className="object-row" type="button" key={id || index} disabled={loading || !id}
                aria-pressed={!!id && selectedId === id} onClick={() => replaceSelection(id)}
                onContextMenu={onRowContextMenu && (event => onRowContextMenu(event, item))}>{renderRow(item)}</button>
            })}
            {!rows.length && <div className="empty-state">{loading ? `正在读取${label}…` : `没有匹配${label}`}</div>}
          </div>
          {!!result?.total && <StandardPagination page={request.page} pageSize={request.pageSize} total={result.total}
            pageSizeOptions={pageSizes} disabled={loading} onPageChange={changePage} onPageSizeChange={size => changePage(1, size)} />}
        </aside>
        <div className="object-detail" aria-label="配置详情" aria-busy={!!selectedId && !selected && !detailError && !listError}>
          {detailError && <p className="empty-state" role="alert">{detailError}</p>}
          {selected ? <React.Fragment key={selectedId}>{renderDetail(selected, row, result?.catalogPath)}</React.Fragment> : !detailError && <div className="empty-state">
            {selectedId && !listError ? `正在读取${label}详情…` : `未选择${label}`}
          </div>}
        </div>
      </div>
    </div>
  </section>
}
