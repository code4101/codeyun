import React, { useEffect, useState } from 'react'
import { getFanxiuWwiseMp3Manifest, type FanxiuWwiseMp3ManifestResponse, type FanxiuWwiseMp3ManifestRow } from '@/api/fanxiu/wiki'
import { StandardPagination } from '@/components/StandardPagination'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref, type BrowserQuery } from '@/router/resolveCompatibility'
import { rankingError } from '../schedule/rankingError'
import { formatAudioDuration, getAudioAssetKey, getAudioAssetMeta, getAudioAssetPreview, getAudioAssetTitle,
  openAudioIndependentPlayer } from './audioPlayer'
import { NativeCatalogSearch, wikiQueryValue } from './NativeCatalogSearch'
import { PAGE_CONFIG_STORAGE_KEY } from './wikiTabs'
import { formatByteSize } from './wikiPresentation'
import './audioCatalog.css'

const pageSizes = [20, 50, 100, 200]
const kinds = [['', '全部'], ['bgm', 'BGM'], ['ambient', 'AMB'], ['ui', 'UI'], ['audio', '音效']] as const

function pagePreferences() {
  try { return JSON.parse(localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) ?? '{}') ?? {} } catch { return {} }
}
function savePreferences(patch: { pageSize?: number; audioKindFilter?: string }) {
  try { localStorage.setItem(PAGE_CONFIG_STORAGE_KEY, JSON.stringify({ ...pagePreferences(), ...patch })) }
  catch { /* Keep preferences in the current view. */ }
}

function AudioDetails({ item }: { item: FanxiuWwiseMp3ManifestRow }) {
  const terms = [...new Set([item.kind, item.encoding, item.sample_rate && `${item.sample_rate}Hz`,
    item.channels && `${item.channels}ch`].filter(Boolean))]
  return <>
    <header className="wiki-audio-detail-heading">
      <span className="wiki-audio-badge">MP3</span>
      <div><h3>{getAudioAssetTitle(item)}</h3>
        <div className="wiki-audio-meta"><span>{getAudioAssetMeta(item)}</span>{item.wem_id && <span>WEM {item.wem_id}</span>}</div>
      </div>
    </header>
    {!!terms.length && <div className="wiki-audio-terms">{terms.map(term => <span key={term}>{term}</span>)}</div>}
    <section className="wiki-audio-player" aria-label="音乐播放器">
      <div className="wiki-audio-actions">
        <button type="button" disabled={!item.media_url} title="打开独立播放器"
          onClick={() => openAudioIndependentPlayer(item)}>↗ 独立播放</button>
      </div>
      {item.media_url && <audio controls preload="metadata" src={item.media_url} />}
      <div className="wiki-audio-facts">
        {[
          ['时长', formatAudioDuration(item.duration_seconds)], ['采样率', item.sample_rate], ['声道', item.channels],
          ['WEM大小', formatByteSize(item.wem_size)],
        ].map(([label, value]) => <div key={label}><span>{label}</span><strong>{value || '-'}</strong></div>)}
      </div>
      <dl className="wiki-audio-paths">
        <div><dt>Bank</dt><dd>{item.source_bank}</dd></div>
        <div><dt>MP3</dt><dd>{item.relative_mp3_path}</dd></div>
        {item.encoding && <div><dt>编码</dt><dd>{item.encoding}</dd></div>}
      </dl>
    </section>
  </>
}

export default function AudioCatalog({ account, route, navigation }: Pick<ReactRouteServices, 'account' | 'route' | 'navigation'>) {
  const routeQuery = wikiQueryValue(route.query.q)
  const routeId = wikiQueryValue(route.query.id)
  const [query, setQuery] = useState(routeQuery)
  const [filter, setFilter] = useState(() => {
    const saved = pagePreferences()
    const kind = kinds.find(([value]) => value === saved.audioKindFilter)?.[0] ?? ''
    return { query: routeQuery, kind, page: 1, pageSize: pageSizes.includes(saved.pageSize) ? Number(saved.pageSize) : 50 }
  })
  const [result, setResult] = useState<FanxiuWwiseMp3ManifestResponse>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    setQuery(routeQuery)
    setFilter(previous => previous.query === routeQuery ? previous : { ...previous, query: routeQuery, page: 1 })
  }, [routeQuery])
  useEffect(() => {
    let cancelled = false
    const generation = account.getGeneration()
    const current = () => !cancelled && account.getGeneration() === generation
    setLoading(true)
    setError('')
    void getFanxiuWwiseMp3Manifest({ query: filter.query, kind: filter.kind,
      limit: filter.pageSize, offset: (filter.page - 1) * filter.pageSize,
    }).then(data => {
      if (!current()) return
      const page = Math.max(1, Math.ceil(data.filtered / filter.pageSize))
      if (filter.page > page) setFilter({ ...filter, page })
      else setResult(data)
    }).catch(cause => {
      if (current()) { setResult(undefined); setError(rankingError(cause, '读取音乐图鉴失败')) }
    }).finally(() => { if (current()) setLoading(false) })
    return () => { cancelled = true }
  }, [filter, account])

  const rows = result?.rows ?? []
  const selected = rows.find(item => getAudioAssetKey(item) === routeId) ?? rows[0]
  const selectedId = selected ? getAudioAssetKey(selected) : ''

  function replaceSelection(id: string, search = routeQuery) {
    const next: BrowserQuery = { ...route.query, tab: 'audio' }
    if (id) next.id = id
    else delete next.id
    if (search) next.q = search
    else delete next.q
    navigation.replaceCurrent?.(route.fullPath, compatibilityHref({ path: route.path, hash: route.hash, query: next }))
  }
  useEffect(() => {
    if (result && !loading && selectedId !== routeId) replaceSelection(selectedId)
  }, [result, loading, selectedId, routeId])

  function search(value: string) {
    setQuery(value)
    setFilter({ ...filter, query: value, page: 1 })
    if (routeQuery && value !== routeQuery) replaceSelection('', value)
  }
  const counts = result?.stats?.query_kinds ?? result?.stats?.kinds ?? {}

  return <section className="wiki-audio-catalog" aria-label="音乐图鉴">
    <NativeCatalogSearch tab="audio" query={query} placeholder="搜索音乐 / BGM / WEM / bank / 文件名" loading={loading}
      total={result?.filtered ?? 0} onChange={setQuery} onSearch={search} />
    <div className="wiki-audio-filters">
      <span>类型</span>
      {kinds.map(([kind, label]) => {
        const count = kind ? Number(counts[kind] ?? 0) : result?.stats?.query_total ?? result?.total ?? 0
        return <button key={kind} type="button" aria-pressed={filter.kind === kind} disabled={filter.kind !== kind && count <= 0}
          onClick={() => {
            setFilter({ ...filter, kind, query, page: 1 })
            savePreferences({ audioKindFilter: kind })
          }}>{label} <small>{count}</small></button>
      })}
    </div>
    {error && <p role="alert">{error}</p>}
    <div className="wiki-audio-workspace">
      <aside className="wiki-audio-list" aria-label="音乐列表" aria-busy={loading}>
        <div className="wiki-audio-items">
          {rows.map(item => {
            const id = getAudioAssetKey(item)
            return <button type="button" key={id} aria-pressed={selectedId === id} onClick={() => replaceSelection(id)}>
              <span className="wiki-audio-badge">{item.kind || 'audio'}</span>
              <span><strong>{getAudioAssetTitle(item)}</strong><small>{getAudioAssetMeta(item)}</small>
                <small>{getAudioAssetPreview(item)}</small></span>
            </button>
          })}
          {!rows.length && <p>{loading ? '正在读取音乐…' : '没有匹配音乐'}</p>}
        </div>
        <StandardPagination page={filter.page} pageSize={filter.pageSize} total={result?.filtered ?? 0}
          pageSizeOptions={pageSizes} disabled={loading} onPageChange={page => setFilter({ ...filter, page, query })}
          onPageSizeChange={pageSize => { savePreferences({ pageSize }); setFilter({ ...filter, pageSize, page: 1, query }) }} />
      </aside>
      <div className="wiki-audio-detail">{selected ? <AudioDetails key={selectedId} item={selected} /> : <p>未选择音乐</p>}</div>
    </div>
  </section>
}
