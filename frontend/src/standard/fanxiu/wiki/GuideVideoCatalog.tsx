import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { getFanxiuGuideVideos, syncFanxiuGuideVideos,
  type FanxiuGuideVideoCatalogResponse, type FanxiuGuideVideoItem } from '@/api/fanxiu/guides'
import { StandardPagination } from '@/components/StandardPagination'
import type { AccountSession } from '@/features/account/accountSession'
import { canEditFanxiuActivity } from '../components/activityStatus'
import { rankingError } from '../schedule/rankingError'
import { useWikiPanelLayout, WikiPanelFeedback, WikiPanelSeparator, type WikiPanelNotice } from './wikiPanelLayout'

const defaultFilter = { query: '', source_id: '', page: 1, page_size: 20 }
const roles = { official: '官方', original: '原创攻略', guide: '攻略作者', clip: '授权切片' }
const columns = [['来源', 180], ['渠道', 66], ['发布时间', 168], ['标题', 360], ['时长', 72], ['播放', 78], ['视频号', 150], ['', 24]] as const

function channel(platform: string) { return platform === 'douyin' ? '抖音' : 'B站' }
function date(timestamp: number) {
  return timestamp ? new Date(timestamp * 1000).toLocaleString('zh-CN', { hour12: false }) : '—'
}
function running(catalog?: FanxiuGuideVideoCatalogResponse) {
  return catalog?.status === 'running' || catalog?.download_status === 'running'
}

function GuideDetail({ item }: { item: FanxiuGuideVideoItem }) {
  const video = useRef<HTMLVideoElement>(null)
  const research = item.research
  return <>
    <header className="guide-detail-heading">
      <h2>{item.title}</h2><span>{item.uploader_name} · {channel(item.platform)} · {roles[item.source_role] ?? item.source_role}</span>
      <span>{item.duration_text || '—'}</span><span>{date(item.published_at)}</span>
    </header>
    <a className="guide-video-url" href={item.url} target="_blank" rel="noopener">{item.url}</a>
    {item.description && <p className="guide-description">{item.description}</p>}
    {research?.status === 'done' && <section className="wiki-guide-research">
      <video ref={video} src={research.media_url || undefined} controls preload="metadata" />
      <header>
        <h3>攻略研究</h3>
        {research.transcript_url && <a href={research.transcript_url} target="_blank" rel="noopener">转录稿</a>}
        {research.document_url && <a href={research.document_url} target="_blank" rel="noopener">完整文档</a>}
      </header>
      <p>{research.summary}</p>
      {!!research.topics?.length && <div className="guide-research-topics">
        {research.topics.map(topic => <span className="wiki-panel-tag" key={topic}>{topic}</span>)}
      </div>}
      {!!research.conclusions?.length && <ul>{research.conclusions.map(conclusion => <li key={conclusion}>{conclusion}</li>)}</ul>}
      {!!research.timeline?.length && <ol>{research.timeline.map(entry => <li key={`${entry.time}-${entry.label}`}>
        <button type="button" onClick={() => {
          if (!video.current) return
          video.current.currentTime = Math.max(Number(entry.time || 0), 0)
          void video.current.play().catch(() => undefined)
        }}>{entry.label}</button><span>{entry.description}</span>
      </li>)}</ol>}
      {research.version_note && <p className="guide-version-note">{research.version_note}</p>}
    </section>}
  </>
}

export default function GuideVideoCatalog({ account }: { account: AccountSession }) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [filter, setFilter] = useState(defaultFilter)
  const [keyword, setKeyword] = useState('')
  const [catalog, setCatalog] = useState<FanxiuGuideVideoCatalogResponse>()
  const [selectedId, setSelectedId] = useState('')
  const [loading, setLoading] = useState(true)
  const [syncingRequest, setSyncingRequest] = useState(false)
  const [syncRevision, setSyncRevision] = useState(0)
  const [notice, setNotice] = useState<WikiPanelNotice>(null)
  const active = useRef(false)
  const waitingForSync = useRef(false)
  const writePending = useRef(false)
  const pane = useWikiPanelLayout('guide')
  const items = catalog?.items ?? []
  const sources = catalog?.sources ?? []
  const selected = items.find(item => item.item_id === selectedId) ?? items[0]
  const source = sources.find(item => item.source_id === filter.source_id)
  const syncing = catalog?.status === 'running'
  const downloading = catalog?.download_status === 'running'

  useLayoutEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])

  useEffect(() => {
    const generation = account.getGeneration()
    let cancelled = false
    let timer: number | undefined
    const current = () => !cancelled && account.getGeneration() === generation
    async function read(quiet: boolean) {
      if (!quiet) setLoading(true)
      try {
        const result = await getFanxiuGuideVideos(filter)
        if (!current()) return
        setCatalog(result)
        setSelectedId(previous => result.items.some(item => item.item_id === previous) ? previous : result.items[0]?.item_id ?? '')
        if (running(result)) timer = window.setTimeout(() => { void read(true) }, 2000)
        else if (quiet && result.status === 'done') setNotice({ text: `已同步 ${result.done_count} 条攻略视频` })
        else if (quiet && result.status === 'error') setNotice({ error: true, text: result.error || '攻略视频同步失败' })
      } catch (error) {
        if (current()) setNotice({ error: true, text: rankingError(error, '读取攻略视频失败') })
      } finally {
        if (current()) setLoading(false)
      }
    }
    if (waitingForSync.current) {
      waitingForSync.current = false
      timer = window.setTimeout(() => { void read(true) }, 2000)
    } else void read(false)
    return () => { cancelled = true; window.clearTimeout(timer) }
  }, [account, filter, syncRevision])

  async function sync() {
    if (writePending.current || !canEditFanxiuActivity(account.getSnapshot().user)) return
    const generation = account.getGeneration()
    const current = () => active.current && account.getGeneration() === generation
    writePending.current = true
    setSyncingRequest(true)
    setNotice(null)
    try {
      const result = await syncFanxiuGuideVideos()
      if (!current()) return
      setCatalog(previous => previous ? { ...result, items: previous.items, total: previous.total } : result)
      waitingForSync.current = true
      setSyncRevision(value => value + 1)
    } catch (error) {
      if (current()) setNotice({ error: true, text: rankingError(error, '启动攻略视频同步失败') })
    } finally {
      writePending.current = false
      if (current()) setSyncingRequest(false)
    }
  }

  return <section ref={pane.root} className="wiki-guide-panel" aria-label="攻略视频">
    <header className="wiki-guide-toolbar">
      <span className="wiki-guide-status">{sources.length} 个来源
        {!!catalog?.done_count && ` · ${catalog.done_count} 条`}
        {!!catalog?.research_count && ` · 已研究 ${catalog.research_count} 条`}
        {!!catalog?.download_target_count && <>
          {' · 已下载 '}{catalog.download_done_count}/{catalog.download_target_count}
          {!!catalog.download_failed_count && ` · 失败 ${catalog.download_failed_count}`}
          {downloading && ' · 串行下载中'}
        </>}
        {' · '}{catalog?.updated_at ? date(catalog.updated_at) : '尚未同步'}
        {syncing && ` · 正在同步 ${catalog.done_count || 0}`}
      </span>
      <div className="wiki-guide-actions">
        <select aria-label="攻略来源" value={filter.source_id} onChange={event => {
          setFilter({ ...filter, query: keyword.trim(), source_id: event.target.value, page: 1 })
        }}>
          <option value="">全部来源</option>
          {sources.map(option => <option key={option.source_id} value={option.source_id}>{option.uploader_name} · {channel(option.platform)}</option>)}
        </select>
        <form onSubmit={event => {
          event.preventDefault()
          setNotice(null)
          setFilter({ ...filter, query: keyword.trim(), page: 1 })
        }}>
          <input type="search" aria-label="搜索标题、作者或视频号" placeholder="搜索标题、作者或视频号" value={keyword}
            onChange={event => {
              const value = event.target.value
              setKeyword(value)
              if (!value && filter.query) setFilter({ ...filter, query: '', page: 1 })
            }} />
        </form>
        {canEditFanxiuActivity(user) && <button type="button" className="wiki-panel-primary" disabled={syncing || syncingRequest}
          onClick={() => { void sync() }}>同步来源</button>}
      </div>
    </header>
    {!!source?.collections?.length && <nav className="wiki-guide-collections" aria-label="作者合集">
      {source.collections.map(collection => <a key={collection.collection_id} href={collection.url} target="_blank" rel="noopener">
        {collection.title}{!!collection.episode_count && <span> · {collection.episode_count}集</span>}
      </a>)}
    </nav>}
    <WikiPanelFeedback notice={notice ?? (catalog?.status === 'error' && catalog.error ? { error: true, text: catalog.error } : null)} />
    <div className={`wiki-panel-body${pane.resizing ? ' is-resizing' : ''}`}>
      <div className="wiki-guide-list" style={{ height: pane.height }}>
        <div className="wiki-panel-table-scroll" aria-busy={loading}>
          {items.length ? <table className="wiki-panel-table wiki-guide-table" aria-label="攻略视频列表">
            <colgroup>{columns.map(([heading, width]) => <col key={heading} style={{ width }} />)}</colgroup>
            <thead><tr>{columns.map(([heading]) => <th key={heading} scope="col">{heading}</th>)}</tr></thead>
            <tbody>{items.map(item => <tr key={item.item_id} className={selected?.item_id === item.item_id ? 'is-selected' : undefined}
              tabIndex={0} onClick={() => setSelectedId(item.item_id)} onKeyDown={event => {
                if (event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) {
                  event.preventDefault()
                  setSelectedId(item.item_id)
                }
              }}>
              <td title={item.uploader_name}>{item.uploader_name}</td><td>{channel(item.platform)}</td>
              <td>{date(item.published_at)}</td>
              <td title={item.title}>
                {item.is_pinned && <span className="wiki-panel-tag is-warning">置顶</span>}
                {item.download?.status === 'done' && <span className="wiki-panel-tag is-info">已下载</span>}
                {item.research?.status === 'done' && <span className="wiki-panel-tag is-success">已研究</span>}
                <a href={item.url} target="_blank" rel="noopener" onClick={event => event.stopPropagation()}>{item.title}</a>
              </td>
              <td>{item.duration_text}</td><td className="wiki-panel-number">{item.play_text}</td><td>{item.video_id}</td><td></td>
            </tr>)}</tbody>
          </table> : <p className="wiki-panel-empty">{loading ? '正在读取攻略视频…' : '尚无匹配攻略视频'}</p>}
        </div>
        <StandardPagination page={filter.page} pageSize={filter.page_size} total={catalog?.total || 0} disabled={loading}
          onPageChange={page => setFilter({ ...filter, query: keyword.trim(), page })}
          onPageSizeChange={page_size => setFilter({ ...filter, query: keyword.trim(), page_size, page: 1 })} />
      </div>
      <WikiPanelSeparator controls={pane.separator} />
      <div className="wiki-guide-detail">{selected ? <GuideDetail key={selected.item_id} item={selected} />
        : <p className="wiki-panel-empty">选择一条攻略视频查看详情</p>}</div>
    </div>
  </section>
}
