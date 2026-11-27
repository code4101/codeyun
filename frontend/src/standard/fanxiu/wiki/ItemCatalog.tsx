import React, { useEffect, useRef, useState, type MouseEvent } from 'react'
import { getFanxiuItemCard, searchFanxiuItemCards, type FanxiuItemCard, type FanxiuItemSearchResponse } from '@/api/fanxiu/items'
import { StandardPagination } from '@/components/StandardPagination'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref, type BrowserQuery } from '@/router/resolveCompatibility'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { buildFanxiuResourceHref } from '../resourceRenderer'
import { rankingError } from '../schedule/rankingError'
import { ItemWikiDetail } from './ItemWikiDetail'
import { ItemWikiFacets } from './ItemWikiFacets'
import { itemFilterKeys, itemPreferenceKeys, readItemFilters, updateItemFilter, type ItemFilters } from './itemWikiFilters'
import { getItemCategoryLabel, getItemQualityLabel } from './itemWikiPresentation'
import { NativeCatalogSearch, normalizeWikiSearch, wikiQueryValue } from './NativeCatalogSearch'
import { CharacterIcon } from './WikiCharacterParts'
import { compactText } from './wikiPresentation'
import { getProgressionSummary } from './wikiProgression'
import { PAGE_CONFIG_STORAGE_KEY } from './wikiTabs'
import { getFirstTimelineShortLabel } from './wikiTimeline'
import './pagedWikiCatalog.css'
import './wikiCatalogFacets.css'
import './wikiCharacterCatalog.css'
import './itemWikiCatalog.css'

const sizes = [20, 50, 100, 200]
const sorts = ['default', 'time_asc', 'time_desc'] as const
type Sort = typeof sorts[number]
const sortNames: Record<Sort, string> = { default: '默认', time_asc: '时间↑', time_desc: '时间↓' }
type Request = { filters: ItemFilters; query: string; page: number; size: number; sort: Sort }
type Detail = { id: string; evidence: string; item?: FanxiuItemCard; error?: string }

function preferences() {
  try { return JSON.parse(localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) || '{}') ?? {} } catch { return {} }
}

export default function ItemCatalog({ route, navigation, account }: ReactRouteServices) {
  const routeQuery = wikiQueryValue(route.query.q)
  const routeId = wikiQueryValue(route.query.id)
  const routeFilterKey = JSON.stringify(readItemFilters(route.query))
  const routeCriteria = JSON.stringify([routeQuery, routeFilterKey])
  const lastCriteria = useRef(routeCriteria)
  const [draft, setDraft] = useState(routeQuery)
  const [request, setRequest] = useState<Request>(() => {
    const saved = preferences()
    const size = Math.floor(Number(saved.pageSize))
    const page = Math.floor(Number(saved.page))
    const filters = !route.query.tab && itemFilterKeys.every(key => route.query[key] === undefined)
      ? readItemFilters(saved, true) : readItemFilters(route.query)
    return { filters, query: routeQuery, size: sizes.includes(size) ? size : 50,
      page: Number.isFinite(page) && page > 0 ? page : 1,
      sort: sorts.includes(saved.sortMode) ? saved.sortMode : 'default' }
  })
  const [expanded, setExpanded] = useState<Record<string, boolean>>(() => preferences().expandedFacetRows ?? {})
  const [response, setResponse] = useState<FanxiuItemSearchResponse>()
  const [settled, setSettled] = useState<{ request: Request; error?: string }>()
  const [detail, setDetail] = useState<Detail>()
  const [progressionTab, setProgressionTab] = useState('')
  const [menu, setMenu] = useState<{ id: string; x: number; y: number }>()
  const list = useRef<HTMLDivElement>(null)
  const detailCache = useRef(new Map<string, Detail>())
  const loading = settled?.request !== request
  const error = !loading && settled?.error
  const items = response?.items ?? []
  const selectedId = routeId || (!loading && !error && items.length ? String(items[0].id) : '')
  const selectedRow = items.find(row => String(row.id) === selectedId)
  const preview = selectedRow?.effect_detail_preview
  const evidence = JSON.stringify([preview ?? '', response?.stats?.item_with_effect_detail_count, response?.stats?.item_with_talisman_detail_count])
  const selected = detail?.id === selectedId ? detail : undefined

  function updateUrl(id: string, filters = request.filters, text = routeQuery) {
    const query: BrowserQuery = { ...route.query, tab: 'item' }
    const values = { ...filters, id, q: text }
    for (const [key, value] of Object.entries(values)) {
      if (value) query[key] = value
      else delete query[key]
    }
    navigation.replaceCurrent?.(route.fullPath, compatibilityHref({ path: route.path, hash: route.hash, query }))
  }

  useEffect(() => {
    if (lastCriteria.current === routeCriteria) return
    const previousQuery = JSON.parse(lastCriteria.current)[0]
    lastCriteria.current = routeCriteria
    if (previousQuery !== routeQuery) setDraft(routeQuery)
    setRequest(previous => {
      const query = previousQuery !== routeQuery ? routeQuery : previous.query
      if (JSON.stringify(previous.filters) === routeFilterKey && previous.query === query) return previous
      return { ...previous, filters: JSON.parse(routeFilterKey), query, page: 1 }
    })
  }, [routeCriteria, routeFilterKey, routeQuery])

  useEffect(() => {
    try {
      const saved = { ...preferences(), page: request.page, pageSize: request.size, sortMode: request.sort, expandedFacetRows: expanded }
      for (const key of itemFilterKeys) saved[itemPreferenceKeys[key]] = request.filters[key]
      localStorage.setItem(PAGE_CONFIG_STORAGE_KEY, JSON.stringify(saved))
    } catch { /* Keep current preferences in memory. */ }
  }, [request.page, request.size, request.filters, request.sort, expanded])

  useEffect(() => {
    const controller = new AbortController()
    const generation = account.getGeneration()
    const current = () => !controller.signal.aborted && account.getGeneration() === generation
    const { query, filters, sort, size, page } = request
    void searchFanxiuItemCards({ query, ...filters, limit: size, offset: (page - 1) * size,
      include_facets: !!normalizeWikiSearch(query) || Object.values(filters).some(Boolean),
      ...(sort === 'default' ? {} : { sort_by: 'time', sort_order: sort === 'time_desc' ? 'desc' : 'asc' }),
    }, controller.signal).then(data => {
      if (!current()) return
      const lastPage = Math.max(1, Math.ceil(data.total / size))
      if (lastPage < page) { setRequest({ ...request, page: lastPage }); return }
      setResponse(data)
      setSettled({ request })
    }).catch(cause => {
      if (current()) setSettled({ request, error: rankingError(cause, '读取道具图鉴失败') })
    })
    return () => controller.abort()
  }, [account, request])

  useEffect(() => {
    if (!loading && !error && (selectedId !== routeId || route.query.tab !== 'item')) updateUrl(selectedId)
  }, [loading, error, selectedId, routeId, route.query.tab])

  useEffect(() => {
    if (loading || error || !selectedId) return
    const cached = detailCache.current.get(selectedId)
    if (cached && (cached.evidence === evidence || cached.item?.effect_details?.length)) { setDetail(cached); return }
    const controller = new AbortController()
    const generation = account.getGeneration()
    const current = () => !controller.signal.aborted && account.getGeneration() === generation
    void (async () => {
      try {
        let { card } = await getFanxiuItemCard(selectedId, controller.signal)
        if (!current()) return
        if ((preview || card.effect_detail_preview) && !card.effect_details?.length) {
          try { card = (await getFanxiuItemCard(selectedId, controller.signal)).card } catch { /* Keep the first usable detail. */ }
        }
        if (!current()) return
        const next = { id: selectedId, evidence, item: card }
        detailCache.current.set(selectedId, next)
        setDetail(next)
      } catch (cause) {
        if (current()) setDetail({ id: selectedId, evidence, error: rankingError(cause, '读取道具详情失败') })
      }
    })()
    return () => controller.abort()
  }, [account, loading, error, selectedId, evidence, preview])

  useEffect(() => { if (list.current) return registerContextMenuSurface(list.current, { selector: '.object-row' }) }, [])
  useEffect(() => {
    if (!menu) return
    const close = () => setMenu(undefined)
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') close() }
    window.addEventListener('click', close)
    window.addEventListener('resize', close)
    window.addEventListener('scroll', close, true)
    window.addEventListener('keydown', escape)
    return () => {
      window.removeEventListener('click', close)
      window.removeEventListener('resize', close)
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('keydown', escape)
    }
  }, [menu])

  function apply(change: Partial<Request>, query = draft) {
    const next = { ...request, page: 1, query: query.trim(), ...change }
    setRequest(next)
    updateUrl('', next.filters, routeQuery ? next.query : '')
  }

  function contextMenu(event: MouseEvent<HTMLButtonElement>, id: string) {
    event.preventDefault()
    setMenu({ id, x: Math.max(8, Math.min(event.clientX, innerWidth - 162)), y: Math.max(8, Math.min(event.clientY, innerHeight - 46)) })
  }

  const sort = sorts[(sorts.indexOf(request.sort) + 1) % sorts.length]
  return <section className="wiki-object-catalog" aria-label="道具图鉴">
    <NativeCatalogSearch tab="item" query={draft} placeholder="搜索道具 / 效果 / 描述 / ID" loading={loading}
      total={response?.total ?? 0} sort={{ label: sortNames[request.sort], next: sortNames[sort], active: request.sort !== 'default' }}
      onChange={setDraft} onSearch={value => { setDraft(value); apply({}, value) }} onSortChange={() => apply({ sort })} />
    {error && <p role="alert">{error}</p>}
    <div className="catalog-layout catalog-layout-with-facets">
      <ItemWikiFacets response={response} filters={request.filters} expanded={expanded}
        choose={(key, value) => apply({ filters: updateItemFilter(request.filters, key, value) })}
        toggle={row => setExpanded(previous => ({ ...previous, [row]: !previous[row] }))} />
      <div className="object-workspace">
        <aside className="object-list" aria-label="道具列表" aria-busy={loading}>
          <div className="object-list-scroll" ref={list}>{items.map(row => {
            const id = String(row.id)
            const meta = [getItemQualityLabel(row), getItemCategoryLabel(row), getProgressionSummary(row), getFirstTimelineShortLabel(row)]
              .filter(Boolean).join(' · ')
            return <button type="button" className="object-row" key={id} disabled={loading} aria-pressed={selectedId === id}
              data-item-id={id} data-item-icon={row.icon || row.small_icon || ''}
              onClick={() => updateUrl(id)} onContextMenu={event => contextMenu(event, id)}>
              <CharacterIcon className="object-row-icon" name={row.name} icon={row.icon || row.small_icon} lazy />
              <span className="object-row-main"><span className="object-row-title">{row.name}</span>
                <span className="object-row-meta">{meta}</span>
                <span className="object-row-preview">{compactText(row.effect_detail_preview || row.effect_preview || row.description_preview, 96)}</span>
              </span>
            </button>
          })}
            {!items.length && <div className="empty-state">{loading ? '正在读取道具…' : '没有匹配道具'}</div>}
          </div>
          {!!response?.total && <StandardPagination page={request.page} pageSize={request.size} total={response.total} pageSizeOptions={sizes}
            disabled={loading} onPageChange={page => apply({ page })} onPageSizeChange={size => apply({ size })} />}
        </aside>
        <div className="object-detail" aria-label="配置详情" aria-busy={!!selectedId && !selected}>
          {selected?.item ? <ItemWikiDetail key={selectedId} card={selected.item} row={selectedRow} account={account}
            catalogPath={response?.catalog_path} progressionTab={progressionTab} onProgressionTabChange={setProgressionTab} />
            : selected?.error ? <p className="empty-state" role="alert">{selected.error}</p>
              : <div className="empty-state">{selectedId ? '正在读取道具详情…' : '未选择道具'}</div>}
        </div>
      </div>
    </div>
    {menu && <a className="wiki-category-menu" href={buildFanxiuResourceHref('item', menu.id)} target="_blank" rel="noopener noreferrer"
      style={{ left: menu.x, top: menu.y }}>独立窗口打开</a>}
  </section>
}
