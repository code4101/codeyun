import React, { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { fetchPokemonTcgCards, fetchPokemonTcgMeta, pokemonTcgImageUrl } from '@/api/pokemonTcg'
import { StandardPagination } from '@/components/StandardPagination'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { CardDetail } from './CardDetail'
import './catalog.css'

const setOptions = [['', '全部卡包'], ['base-set', 'Base Set'], ['jungle', 'Jungle'], ['fossil', 'Fossil'], ['team-rocket', 'Team Rocket']]
const typeOptions = [['', '全部属性'], ['{ G }', '草'], ['{ R }', '火'], ['{ W }', '水'], ['{ L }', '雷'],
  ['{ P }', '超'], ['{ F }', '斗'], ['{ C }', '无'], ['none', '无属性']]
const pageSizes = [30, 60, 120]
const paneSize = {
  storageKey: 'pokemon-tcg:catalog-card-pane-height', minimum: 260,
  adaptiveHeight: (viewport: number) => Math.floor(Math.max(520, viewport - 230) * .58),
  maximumHeight: (viewport: number) => Math.max(320, viewport - 450),
}

export default function PokemonTcgCatalog({ account }: ReactRouteServices) {
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <Catalog key={account.getGeneration()} />
}

function Catalog() {
  const metadata = useCatalogResource(fetchPokemonTcgMeta)
  const [filter, setFilter] = useState({ q: '', set: '', type: '', page: 1, page_size: 60 })
  const [slug, setSlug] = useState('')
  const { q, set, type, page, page_size: pageSize } = filter
  const query = q.trim()
  const loadCards = useCallback((signal: AbortSignal) => fetchPokemonTcgCards({ q: query, set, type, page, page_size: pageSize }, signal),
    [query, set, type, page, pageSize])
  const result = useCatalogResource(loadCards)
  const cards = result.data?.items
  const selected = cards?.find(card => card.source_card_slug === slug) ?? cards?.[0]
  const total = result.data?.total ?? 0
  const pane = useCatalogPaneHeight(paneSize)

  useEffect(() => {
    if (!result.data) return
    setSlug(selected?.source_card_slug ?? '')
    const lastPage = Math.max(1, Math.ceil(result.data.total / pageSize))
    if (page > lastPage) setFilter(current => ({ ...current, page: lastPage }))
  }, [result.data, selected, page, pageSize])

  function changeFilter(next: Partial<typeof filter>) {
    setFilter(current => ({ ...current, page: 1, ...next }))
  }

  const progress = metadata.data?.progress
  const status = String(progress?.status || '')
  const target = Number(progress?.target_count || 0)
  const progressText = status && target > 0 ? `${status} ${Number(progress?.done_count || 0)}/${target}` : status

  return <main className="pokemon-tcg-page">
    <header className="page-head">
      <h1>宝可梦 TCG 旧卡图鉴</h1>
      {metadata.data && <span className="status-pill">{progressText || '未生成快照'}</span>}
      {metadata.error && <div className="catalog-status" role="alert">图鉴资料加载失败。 <button type="button" onClick={metadata.retry}>重试</button></div>}
    </header>
    <section className="toolbar" aria-label="筛选卡牌">
      <input type="search" className="search-input" aria-label="搜索名称、编号、招式" placeholder="搜索名称、编号、招式"
        value={q} onChange={event => changeFilter({ q: event.target.value })} />
      <select className="set-select" aria-label="卡包" value={set} onChange={event => changeFilter({ set: event.target.value })}>
        {setOptions.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select>
      <select className="type-select" aria-label="属性" value={type} onChange={event => changeFilter({ type: event.target.value })}>
        {typeOptions.map(([key, label]) => {
          const count = key ? metadata.data?.type_counts?.[key]?.count : undefined
          return <option key={key} value={key}>{count == null ? label : `${label} ${count}`}</option>
        })}
      </select>
    </section>
    <section className={`browser${pane.resizing ? ' resizing' : ''}`} aria-label="旧卡图鉴">
      <CatalogViewport key={JSON.stringify([query, set, type, page, pageSize])} className="card-pane" label="卡墙" style={{ height: pane.height }}>
        {result.loading && <p className="catalog-status" role="status">正在加载卡牌…</p>}
        {result.error && <p className="catalog-status" role="alert">卡牌加载失败。 <button type="button" onClick={result.retry}>重试</button></p>}
        {cards?.length === 0 && <p className="catalog-status">没有匹配的卡牌</p>}
        {!!cards?.length && <div className="card-list">
          {cards.map(card => {
            const active = card === selected
            return <button className={`card-tile${active ? ' active' : ''}`} key={card.source_card_slug} type="button"
              aria-pressed={active} onClick={() => setSlug(card.source_card_slug)}>
              <img src={pokemonTcgImageUrl(card)} alt={card.zh?.display_title || card.display_title} loading="lazy" />
              <span>{card.zh?.official_name || card.official_name}</span>
              <em>{card.official_id || `${card.set_name} #${card.official_number}`}</em>
            </button>
          })}
        </div>}
      </CatalogViewport>
      <div className="pagination">
        <StandardPagination page={page} pageSize={pageSize} pageSizeOptions={pageSizes} total={total} disabled={result.loading}
          onPageChange={value => changeFilter({ page: value })} onPageSizeChange={value => changeFilter({ page_size: value })} />
      </div>
      <div className="catalog-resizer" role="separator" aria-label="卡墙高度" aria-orientation="horizontal" tabIndex={0}
        title="拖动调整卡墙和详情的比例" {...pane.separator}><span /></div>
      {selected && <CardDetail card={selected} />}
    </section>
  </main>
}
