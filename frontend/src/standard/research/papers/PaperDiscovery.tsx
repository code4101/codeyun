import React, { useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { AccountSession } from '@/features/account/accountSession'
import { paperAppearance } from '@/features/research/paper/paperAppearance'
import { RouteLink } from '@/router/RouteLink'
import type { RouteNavigation } from '@/router/reactRoute'
import { filterPapers, papersPath, type DiscoveryPaper, type PaperGroup } from './paperDiscoveryData'
import { usePaperDirectory } from './usePaperDirectory'
import styles from './papers.module.css'

const groups = { mine: '我的论文', references: '引用文献' } as const
const initialPageSize = 10

interface Props {
  account: AccountSession
  navigation: RouteNavigation
  collectionId: string
}

export function PaperDiscovery({ account, navigation, collectionId }: Props) {
  const [group, setGroup] = useState<PaperGroup>('mine')
  const [query, setQuery] = useState('')
  const [collection, setCollection] = useState(collectionId)
  const [view, setView] = useState('list')
  const [page, setPage] = useState(1)
  const [layout, setLayout] = useState({ rowHeight: 35, pageSize: initialPageSize })
  const resultViewport = useRef<HTMLDivElement>(null)
  const directory = usePaperDirectory(account, group)
  const collections = useMemo(() => new Map(directory.papers.filter(paper => paper.collection !== 'references')
    .map(paper => [paper.collection, paper.collection_name])), [directory.papers])
  const filtered = useMemo(() => filterPapers(directory.papers, group, collection, query),
    [directory.papers, group, collection, query])
  const pageCount = Math.max(1, Math.ceil(filtered.length / layout.pageSize))
  const currentPage = Math.min(page, pageCount)
  const visible = filtered.slice((currentPage - 1) * layout.pageSize, currentPage * layout.pageSize)

  useLayoutEffect(() => {
    const viewport = resultViewport.current
    if (!viewport || !filtered.length || typeof ResizeObserver === 'undefined') return
    let frame = 0
    const measure = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const rowHeight = viewport.querySelector('article')?.getBoundingClientRect().height ?? 0
        if (rowHeight <= 0) return
        const pageSize = Math.max(initialPageSize, Math.floor((viewport.clientHeight - 13) / rowHeight))
        setLayout(previous => previous.rowHeight === rowHeight && previous.pageSize === pageSize
          ? previous : { rowHeight, pageSize })
      })
    }
    const observer = new ResizeObserver(measure)
    observer.observe(viewport)
    measure()
    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
    }
  }, [directory.loading, directory.error, view, filtered.length, currentPage])

  useLayoutEffect(() => {
    resultViewport.current?.closest('main')?.scrollTo({ top: 0 })
  }, [currentPage, group, query, collection])

  return <section className={styles.discovery} aria-label="论文库">
    <header>
      <h1>论文库</h1>
      <div className={styles.groups} role="tablist" aria-label="论文分组">
        {Object.entries(groups).map(([id, label]) => <button type="button" key={id} role="tab" aria-selected={group === id}
          onClick={() => { setGroup(id as PaperGroup); setCollection(''); setPage(1) }}>
          {label} <small>{directory.counts?.[id as PaperGroup] ?? '—'}</small>
        </button>)}
      </div>
      <RouteLink className={styles.authors} navigation={navigation} to="/paper-research/authors">作者库 →</RouteLink>
    </header>
    <div className={styles.tools}>
      <input value={query} type="search" aria-label="搜索论文" placeholder="搜索论文…"
        onChange={event => { setQuery(event.target.value); setPage(1) }} />
      <select value={collection} aria-label="合集" onChange={event => { setCollection(event.target.value); setPage(1) }}>
        <option value="">全部合集</option>
        {collection && !collections.has(collection) && <option value={collection}>{collection}</option>}
        {[...collections].map(([id, name]) => <option value={id} key={id}>{name}</option>)}
      </select>
      <select value={view} aria-label="显示方式" onChange={event => setView(event.target.value)}>
        <option value="list">论文列表</option>
        <option value="table">表格</option>
      </select>
    </div>
    {directory.membershipError && <p role="alert">{directory.membershipError}</p>}
    {directory.error
      ? <p role="alert">{directory.error} <button type="button" onClick={directory.retry}>重试</button></p>
      : directory.loading
        ? <p role="status">正在读取论文目录…</p>
        : <>
          {(query || collection) && <p className={styles.count}>{filtered.length} 篇</p>}
          {view === 'table' ? <PaperTable papers={filtered} navigation={navigation} />
            : <div ref={resultViewport} className={styles.resultView} style={filtered.length
              ? { minHeight: layout.rowHeight * Math.min(initialPageSize, filtered.length) + 12 } : undefined}>
              <div className={styles.results}>
                {visible.map(paper => <PaperRow key={paper.id} paper={paper} navigation={navigation}
                  pending={Boolean(directory.pending)} onToggle={() => void directory.toggle(paper)} />)}
                {!visible.length && <p>没有匹配的论文。</p>}
              </div>
            </div>}
          {view === 'list' && pageCount > 1 && <div className={styles.pager}>
            <button type="button" disabled={currentPage === 1} onClick={() => setPage(currentPage - 1)}>上一页</button>
            <span>{currentPage} / {pageCount}</span>
            <button type="button" disabled={currentPage === pageCount} onClick={() => setPage(currentPage + 1)}>下一页</button>
          </div>}
        </>}
  </section>
}

function PaperTitle({ paper, navigation }: { paper: DiscoveryPaper; navigation: RouteNavigation }) {
  const title = paper.title_zh || paper.title
  if (paper.href.startsWith('/') && !paper.href.startsWith('//')) {
    return <RouteLink to={paper.href} navigation={navigation}>{title}</RouteLink>
  }
  return paper.href ? <a href={paper.href} target="_blank" rel="noopener">{title}</a> : <span>{title}</span>
}

function PaperRow({ paper, navigation, pending, onToggle }: {
  paper: DiscoveryPaper
  navigation: RouteNavigation
  pending: boolean
  onToggle: () => void
}) {
  const appearance = paperAppearance(undefined, paper.meta?.venue, paper.meta?.published)
  return <article>
    <h2><PaperTitle paper={paper} navigation={navigation} /></h2>
    <span className={styles.year}>{paper.meta?.published?.slice(0, 4)}</span>
    <span className={styles.venue} style={appearance.style} title={appearance.title}>{paper.meta?.venue?.name}</span>
    <div className={styles.citations}>
      {paper.cited_by.length > 0 && <details>
        <summary>被引 {paper.cited_by.length}</summary>
        <div className={styles.sources}>
          {paper.cited_by.map(from => <RouteLink key={from.id} navigation={navigation}
            to={`${papersPath}/${encodeURIComponent(from.id)}`}>{from.title}</RouteLink>)}
        </div>
      </details>}
    </div>
    <button className={styles.membership} type="button" onClick={onToggle} disabled={pending}
      aria-label={paper.mine ? '移至引用文献' : '加入我的论文'}>{paper.mine ? '移出' : '加入'}</button>
  </article>
}

function PaperTable({ papers, navigation }: { papers: DiscoveryPaper[]; navigation: RouteNavigation }) {
  if (!papers.length) return <p>没有匹配的论文。</p>
  return <div className={styles.tableViewport}>
    <table aria-label="论文列表">
      <thead><tr><th scope="col">论文</th><th scope="col">方向</th><th scope="col">发表于</th><th scope="col">年份</th></tr></thead>
      <tbody>{papers.map(paper => <tr key={paper.id}>
        <td><PaperTitle paper={paper} navigation={navigation} /></td>
        <td>{paper.topic}</td>
        <td>{paper.meta?.venue?.name}</td>
        <td>{paper.meta?.published}</td>
      </tr>)}</tbody>
    </table>
  </div>
}
