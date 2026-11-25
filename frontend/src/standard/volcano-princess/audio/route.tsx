import React, { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { isAxiosError } from 'axios'
import {
  getVolcanoPrincessAudioEntries, getVolcanoPrincessAudioEntry,
  type VolcanoPrincessAudioCategory, type VolcanoPrincessAudioEntry,
} from '@/api/volcanoPrincess'
import { StandardPagination } from '@/components/StandardPagination'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { AudioDetails, AudioTable } from './AudioViews'
import { audioDefaults, categories, pageSizes, readAudioQuery, type AudioQuery, type AudioSort } from './audioQuery'
import { useAudioPlayback } from './useAudioPlayback'
import '../catalog.css'
import './audio.css'

const emptyRows: VolcanoPrincessAudioEntry[] = []

export default function VolcanoPrincessAudio(services: ReactRouteServices) {
  const { account } = services
  const { token } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <AudioCatalog key={account.getGeneration()} {...services} authenticated={Boolean(token)} />
}

function AudioCatalog({ route, navigation, authenticated }: ReactRouteServices & { authenticated: boolean }) {
  const { q, category, sort, order, page, page_size, id } = readAudioQuery(route.query)
  const [draft, setDraft] = useState({ from: q, text: q })
  const search = draft.from === q ? draft.text : q
  useEffect(() => { setDraft({ from: q, text: q }) }, [q])

  const replace = useCallback((change: Partial<AudioQuery>) => {
    const query = { ...route.query }
    for (const key of Object.keys(change) as Array<keyof AudioQuery>) {
      const value = change[key]
      if (value === audioDefaults[key]) delete query[key]
      else if (value !== undefined) query[key] = String(value)
    }
    navigation.replace(compatibilityHref({ path: route.path, query, hash: route.hash }))
  }, [route, navigation])

  useEffect(() => {
    const needle = search.trim()
    if (needle === q) return
    const timer = window.setTimeout(() => replace({ q: needle, page: 1, id: 0 }), 250)
    return () => window.clearTimeout(timer)
  }, [search, q, replace])

  const loadRows = useCallback((signal: AbortSignal) => getVolcanoPrincessAudioEntries({
    q, category, sortBy: sort, sortOrder: order, page, pageSize: page_size,
  }, signal), [q, category, sort, order, page, page_size])
  const list = useCatalogResource(loadRows)
  const response = list.data
  const rows = response?.items ?? emptyRows
  const selectedRow = id ? rows.find(row => row.path_id === id) : rows[0]
  const [lastSelection, setLastSelection] = useState<VolcanoPrincessAudioEntry | null>(null)
  const currentSelection = lastSelection?.path_id === id ? lastSelection : null
  const loadDetail = useCallback(async (signal: AbortSignal) => {
    try { return await getVolcanoPrincessAudioEntry(id, signal) }
    catch (error) {
      if (isAxiosError(error) && error.response?.status === 404) return null
      throw error
    }
  }, [id])
  const detail = useCatalogResource(id && !selectedRow && !currentSelection ? loadDetail : null)
  const entry = selectedRow ?? currentSelection ?? detail.data
  const playback = useAudioPlayback(entry, authenticated)
  const pane = useCatalogPaneHeight({ storageKey: 'volcano-princess:audio:list-pane-height', minimum: 190,
    adaptiveHeight: viewport => viewport * .42, maximumHeight: viewport => viewport - 390 })

  useEffect(() => { if (entry) setLastSelection(entry) }, [entry])

  useEffect(() => {
    if (!response) return
    const firstId = response.items[0]?.path_id ?? 0
    const missingSelection = id && !entry && !detail.loading && !detail.error
    const nextId = missingSelection ? firstId : id || firstId
    if (page !== response.page || nextId !== id) replace({ page: response.page, id: nextId })
  }, [id, page, replace, response, entry, detail.loading, detail.error])

  function select(row: VolcanoPrincessAudioEntry) {
    if (id !== row.path_id) replace({ id: row.path_id })
  }

  function sortRows(key: AudioSort) {
    replace({ sort: key, order: key === sort && order === 'asc' ? 'desc' : 'asc', page: 1 })
  }

  return <section className="audio-catalog-page volcano-catalog-page" aria-labelledby="audio-title">
    <header className="page-head"><h1 id="audio-title">火山的女儿 · 音频图鉴</h1></header>
    <div className="catalog-toolbar">
      <input type="search" className="search-input" aria-label="搜索名称或对象 ID" placeholder="搜索名称或对象 ID"
        value={search} onChange={event => setDraft({ from: q, text: event.target.value })} />
      <select className="category-select" aria-label="音频分类" value={category}
        onChange={event => replace({ category: event.target.value as VolcanoPrincessAudioCategory | '', q: search.trim(), page: 1, id: 0 })}>
        <option value="">全部分类</option>{Object.entries(categories).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
    </div>
    <section className={`catalog-body${pane.resizing ? ' is-resizing' : ''}`} aria-label="音频目录">
      {list.loading && <div className="catalog-notice" role="status">正在读取音频…</div>}
      {list.error && <div className="catalog-notice" role="alert">{list.error} <button type="button" onClick={list.retry}>重试列表</button></div>}
      <CatalogViewport label="音频列表" className="audio-list" style={{ height: pane.height }}>
        <AudioTable rows={rows} selected={entry?.path_id ?? null} playing={playback.playing} sort={sort} order={order} loading={list.loading}
          sortRows={sortRows} select={select} toggle={row => { select(row); void playback.toggle(row) }} />
      </CatalogViewport>
      {Boolean(response?.total) && response && <div className="catalog-pagination"><StandardPagination
        page={response.page} pageSize={response.page_size} total={response.total} pageSizeOptions={[...pageSizes, response.page_size]}
        onPageChange={value => replace({ page: value })} onPageSizeChange={value => replace({ page: 1, page_size: value })} /></div>}
      <div className="catalog-resizer" role="separator" aria-orientation="horizontal" aria-label="调整音频列表高度" tabIndex={0} {...pane.separator}><span /></div>
      <CatalogViewport label="音频详情" className="audio-detail">
        <div id="audio-details">
          {entry && <div className="detail-heading"><div><span className="detail-id">AudioClip #{entry.path_id}</span><h2>{entry.name}</h2></div>
            <span className="category-label">{categories[entry.category]}</span></div>}
          <audio ref={playback.element} className="audio-player" aria-label="音频试听" controls preload="metadata" hidden={!entry}
            onPlay={playback.updatePlaying} onPause={playback.updatePlaying} onEnded={playback.updatePlaying} onError={playback.sourceError} />
          {entry && <AudioDetails entry={entry} />}
          {playback.error && <p role="alert">{playback.error}</p>}
          {playback.loading && <p role="status">正在读取试听音频…</p>}
          {detail.loading && <p className="detail-empty" role="status">正在读取音频详情…</p>}
          {detail.error && <p className="detail-empty" role="alert">{detail.error} <button type="button" onClick={detail.retry}>重试详情</button></p>}
          {!entry && !detail.loading && !detail.error && <p className="detail-empty">选择一条音频查看并试听</p>}
        </div>
      </CatalogViewport>
    </section>
  </section>
}
