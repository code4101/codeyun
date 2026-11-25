import React, { useCallback, useLayoutEffect, useRef, useState, useSyncExternalStore, type CSSProperties } from 'react'
import {
  collectFanxiuGongfaAtlas,
  getFanxiuGongfaAtlas,
  getFanxiuGongfaAtlasBookDetail,
  type FanxiuGongfaAtlasBook,
  type FanxiuGongfaAtlasBookDetail,
  type FanxiuGongfaAtlasSnapshot,
} from '@/api/fanxiu/gongfa'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { renderFanxiuTaggedRichText } from '../resourceRenderer'
import './gongfaAtlas.css'

const columns = ['编号', '功法', '品级', '体系', '层数', '融合', '悟境', '通玄']

function matchesBook(book: FanxiuGongfaAtlasBook, query: string) {
  return !query || [book.name, book.filter_category, book.quality_type_name, ...book.sub_type_names]
    .some(value => String(value).toLocaleLowerCase().includes(query))
}

function BooksTable({ books, selectedId, onSelect }: {
  books: FanxiuGongfaAtlasBook[]; selectedId: number; onSelect: (id: number) => void
}) {
  return <table className="gongfa-books" aria-label="个人功法清单">
    <thead><tr>{columns.map(column => <th key={column} scope="col">{column}</th>)}</tr></thead>
    <tbody>{books.map(book => <tr key={book.book_id} data-current={book.book_id === selectedId}
      style={{ '--gongfa-grade-color': book.quality_grade_color || undefined } as CSSProperties}
      onClick={() => onSelect(book.book_id)}>
      <td>{book.upgrade_index}</td>
      <td><button type="button" className="gongfa-book-name" title={book.name}
        aria-pressed={book.book_id === selectedId}>{book.name}</button></td>
      <td>{book.quality_grade_name}</td>
      <td>{book.filter_category}</td>
      <td>{book.max_grade ? `${book.grade} / ${book.max_grade}` : book.grade}</td>
      <td>{book.jie} / {book.max_jie || '?'}</td>
      <td>{book.max_wujing ? `${book.wujing}/${book.max_wujing}` : '—'}</td>
      <td>{book.max_tongxuan ? `${book.tongxuan}/${book.max_tongxuan}` : '—'}</td>
    </tr>)}</tbody>
  </table>
}

function BookDetails({ detail }: { detail: FanxiuGongfaAtlasBookDetail }) {
  const channelGroups = new Map<string, FanxiuGongfaAtlasBookDetail['acquisition_channels']>()
  for (const channel of detail.acquisition_channels) {
    const group = channelGroups.get(channel.kind)
    if (group) group.push(channel)
    else channelGroups.set(channel.kind, [channel])
  }

  return <>
    {detail.usages.length > 0 && <section className="gongfa-detail-section">
      <h3>搭配使用</h3>
      <div className="gongfa-usages">{detail.usages.map((usage, index) => {
        const effect = usage.effect_rich_text || usage.effect_text
        return <article key={`${usage.category}-${usage.slot}-${usage.role}-${index}`}>
          <div className="gongfa-usage-heading">
            <strong>{usage.location_name}</strong>
            <span>{usage.category_name}第 {usage.slot} 栏 · {usage.role_name}</span>
          </div>
          {effect && <div className="gongfa-usage-effect"
            dangerouslySetInnerHTML={{ __html: renderFanxiuTaggedRichText(effect, { tone: 'light' }) }} />}
        </article>
      })}</div>
    </section>}
    {channelGroups.size > 0 && <section className="gongfa-detail-section">
      <h3>获取渠道</h3>
      <div className="gongfa-channel-groups">{[...channelGroups].map(([kind, channels]) => (
        <div key={kind} className="gongfa-channel-group">
          <h4>{kind}</h4>
          <ul>{channels.map((channel, index) => <li key={`${channel.source}-${channel.item_id}-${channel.level}-${index}`}>
            <strong>{channel.source} · {channel.title}</strong>
            <span>{channel.detail}</span>
          </li>)}</ul>
        </div>
      ))}</div>
    </section>}
  </>
}

export default function GongfaAtlasRoute({ account }: ReactRouteServices) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const canCollect = Boolean(user && (user.is_superuser || user.username === '凡修手游'))
  return <GongfaAtlas key={account.getGeneration()} canCollect={canCollect} />
}

function GongfaAtlas({ canCollect }: { canCollect: boolean }) {
  const load = useCatalogResource(getFanxiuGongfaAtlas)
  const collection = useCatalogAction()
  const [collectedSnapshot, setCollectedSnapshot] = useState<FanxiuGongfaAtlasSnapshot | null>(null)
  const snapshot = collectedSnapshot ?? load.data
  const loadError = collectedSnapshot ? '' : load.error
  const [keyword, setKeyword] = useState('')
  const [selectedId, setSelectedId] = useState(0)
  const query = keyword.trim().toLocaleLowerCase()
  const books = (snapshot?.books ?? []).filter(book => matchesBook(book, query))
  const selected = books.find(book => book.book_id === selectedId) ?? books[0]
  const bookId = selected?.book_id ?? 0
  if (bookId !== selectedId) setSelectedId(bookId)

  const loadDetail = useCallback((signal: AbortSignal) => getFanxiuGongfaAtlasBookDetail(bookId, signal), [bookId])
  const detail = useCatalogResource(bookId ? loadDetail : null)
  const body = useRef<HTMLDivElement>(null)
  const [bodyHeight, setBodyHeight] = useState(0)
  useLayoutEffect(() => {
    const element = body.current
    if (!element) return
    const measure = () => setBodyHeight(element.clientHeight)
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    measure()
    return () => observer.disconnect()
  }, [])

  const availableHeight = (viewport: number) => Math.max(480, bodyHeight || Math.max(620, viewport - 220) - 54)
  const pane = useCatalogPaneHeight({
    storageKey: 'fanxiu:wiki:gongfa-list-pane-height',
    minimum: 180,
    adaptiveHeight: viewport => Math.max(220, Math.floor(availableHeight(viewport) * .48)),
    maximumHeight: viewport => Math.max(260, availableHeight(viewport) - 260),
  })

  const timestamp = Number(snapshot?.runtime_updated_at || 0)
  const updatedAt = timestamp ? new Date(timestamp * 1000).toLocaleString('zh-CN', { hour12: false }) : '尚未更新'

  function collect() {
    if (!canCollect || load.loading) return
    void collection.run(async signal => {
      const updated = await collectFanxiuGongfaAtlas()
      if (signal.aborted) return
      setCollectedSnapshot(updated)
      detail.retry()
      return `已按当前搭配更新 ${updated.runtime_item_count} 本功法顺序`
    })
  }

  return <section className="gongfa-atlas" aria-label="个人功法">
    <header className="gongfa-toolbar">
      <div className="gongfa-heading">
        <h1>个人功法</h1>
        <span>{snapshot?.summary?.learned_count || 0} 本</span>
        <span>未满 {snapshot?.summary?.upgradeable_count || 0}</span>
        <span>已悟境 {snapshot?.summary?.wujing_count || 0}</span>
        <span>已通玄 {snapshot?.summary?.tongxuan_count || 0}</span>
        <span>{updatedAt}</span>
      </div>
      <div className="gongfa-actions">
        <input type="search" aria-label="搜索功法" placeholder="搜索功法" value={keyword}
          onChange={event => setKeyword(event.target.value)} />
        <button type="button" className="gongfa-refresh" onClick={collect}
          disabled={!canCollect || load.loading || collection.busy}
          title={canCollect ? undefined : '凡修手游账号或管理员可从游戏更新'}>从游戏更新</button>
      </div>
    </header>

    {loadError && <p className="gongfa-status" role="alert">{loadError} <button type="button" onClick={load.retry}>重试</button></p>}
    {collection.error && <p className="gongfa-status" role="alert">{collection.error}</p>}
    {(collection.busy || collection.notice) && <p className="gongfa-status" role="status">
      {collection.busy ? '正在从游戏更新…' : collection.notice}
    </p>}

    <div ref={body} className="gongfa-body" data-resizing={pane.resizing}>
      <CatalogViewport label="功法清单" className="gongfa-list" style={{ height: pane.height }}>
        {books.length ? <BooksTable books={books} selectedId={bookId} onSelect={setSelectedId} />
          : !loadError && <p className="gongfa-empty" role="status">
            {load.loading ? '正在读取个人功法…' : '没有符合条件的功法'}
          </p>}
      </CatalogViewport>

      <div className="gongfa-separator" role="separator" aria-orientation="horizontal" aria-label="功法清单高度"
        title="拖动调整功法清单和详情的比例" tabIndex={0} {...pane.separator}><span /></div>

      <CatalogViewport label="功法详情" className="gongfa-detail">
        {selected ? <>
          <div className="gongfa-detail-heading">
            <h2>{selected.name}</h2>
            <strong style={{ color: selected.quality_grade_color }}>{selected.quality_grade_name}</strong>
            <span>{selected.filter_category}</span>
            <a href={selected.catalog_href} target="_blank" rel="noopener">完整静态图鉴</a>
          </div>
          {detail.loading && <p className="gongfa-empty" role="status">正在读取功法详情…</p>}
          {detail.error && <p className="gongfa-status" role="alert">{detail.error} <button type="button" onClick={detail.retry}>重试</button></p>}
          {detail.data && <BookDetails detail={detail.data} />}
        </> : <p className="gongfa-empty">选择一本功法查看详情</p>}
      </CatalogViewport>
    </div>
  </section>
}
