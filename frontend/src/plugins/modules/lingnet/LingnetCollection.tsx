import React, { useEffect, useId, useRef, useState } from 'react'
import type { CollectionCounts, CollectionFilters, CollectionItem, FeedbackCategory, FeedbackInput, FeedbackRecord } from '@lingnet/workspaceApi'
import { formatStamp } from '@lingnet/chat/time'
import { errorMessage } from '@/api/httpErrors'
import { CollectionEditor } from './LingnetCollectionEditor'
import type { LingnetHostApi } from './lingnetHostApi'
import styles from './lingnetCollection.module.css'

type Page = { items: CollectionItem[]; total: number }
type CollectionEntry = { key: string; label: string; count: number; title?: string }
const emptyPage: Page = { items: [], total: 0 }
const emptyCounts: CollectionCounts = { favorite: 0, comment: 0, tags: [] }
const aiLabels: Record<string, string> = { 'claude-code': 'Claude Code', codex: 'Codex' }

export default function LingnetCollection({ api, signal, href, onOpenSession }: {
  api: LingnetHostApi
  signal: AbortSignal
  href: (hash: string) => string
  onOpenSession: (hash: string) => void
}) {
  const [filters, setFilters] = useState<CollectionFilters>({ kind: 'comment' })
  const [counts, setCounts] = useState(emptyCounts)
  const [categories, setCategories] = useState<FeedbackCategory[]>([])
  const [result, setResult] = useState({ filters, page: emptyPage })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [revision, refresh] = useState(0)
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set())
  const [editing, setEditing] = useState<{ id: string; draft: FeedbackInput }>()
  const [busy, setBusy] = useState(false)
  const [renaming, setRenaming] = useState<CollectionEntry>()
  const [renamed, setRenamed] = useState('')
  const renameTarget = useRef<CollectionEntry | undefined>(undefined)
  const requested = useRef(0)
  const countsRequested = useRef(0)
  const first = useRef(true)
  const writing = useRef(false)
  const latestFilters = useRef(filters)
  latestFilters.current = filters
  const matches = result.filters === filters
  const page = matches ? result.page : emptyPage

  const side = filters.tag ? `tag:${filters.tag}` : filters.category ? `cat:${filters.category}` : filters.kind || 'comment'
  const entries: CollectionEntry[] = [
    { key: 'favorite', label: '收藏', count: counts.favorite },
    { key: 'comment', label: '评论', count: counts.comment },
    ...counts.tags.map(tag => ({ key: `tag:${tag.tag}`, label: tag.tag, count: tag.count, title: '双击改名，改成已有标签即合并' })),
    ...categories.filter(category => category.count).map(category => ({ key: `cat:${category.key}`, label: category.label,
      count: category.count, title: [category.description, '双击改名'].filter(Boolean).join('\n') })),
  ]
  const labels = new Map(categories.map(category => [category.key, category.label]))

  async function load(query: CollectionFilters, previous?: Page) {
    const request = ++requested.current
    const current = () => request === requested.current && latestFilters.current === query && !signal.aborted
    setLoading(true)
    setError('')
    try {
      const next = await api.collection(query, 100, previous?.items.length ?? 0)
      if (current()) setResult({ filters: query, page: previous ? { ...next, items: [...previous.items, ...next.items] } : next })
    } catch (failure) {
      if (current()) setError(errorMessage(failure))
    } finally {
      if (current()) setLoading(false)
    }
  }

  function loadCounts() {
    const request = ++countsRequested.current
    void api.collectionCounts().then(next => {
      if (request === countsRequested.current && !signal.aborted) setCounts(next)
    }).catch(() => {})
  }
  useEffect(() => {
    const timer = setTimeout(() => { first.current = false; void load(filters) }, first.current ? 0 : 250)
    return () => { clearTimeout(timer); requested.current++ }
  }, [api, filters, revision, signal])

  useEffect(() => {
    loadCounts()
    let revision = 0
    function loadCategories() {
      const request = ++revision
      void api.feedbackCategories().then(next => {
        if (request === revision && !signal.aborted) setCategories(next)
      }).catch(() => {})
    }
    loadCategories()
    const unsubscribe = api.subscribeFeedbackCategories(loadCategories)
    return () => { revision++; unsubscribe() }
  }, [api, signal])

  function pick(key: string) {
    if (key === side) return
    const [kind, value = ''] = key.split(/:(.*)/s)
    setFilters(old => ({ ...old, kind: kind === 'favorite' ? 'favorite' : 'comment',
      tag: kind === 'tag' ? value : '', category: kind === 'cat' ? value : '' }))
  }

  async function mutate(action: () => Promise<void>) {
    if (writing.current || signal.aborted) return
    writing.current = true
    setBusy(true)
    setError('')
    try { await action() } catch (failure) {
      if (!signal.aborted) setError(errorMessage(failure))
    } finally {
      writing.current = false
      if (!signal.aborted) setBusy(false)
    }
  }

  function rename(entry?: CollectionEntry) {
    renameTarget.current = entry
    setRenaming(entry)
    if (entry) setRenamed(entry.label)
  }

  function finishRename() {
    const entry = renameTarget.current
    rename(undefined)
    const label = renamed.trim()
    if (!entry || !label || label === entry.label) return
    const [kind, value] = entry.key.split(/:(.*)/s)
    void mutate(async () => {
      if (kind === 'tag') {
        await api.renameFeedbackTag(value, label)
        const tag = label.split(/[,，、]/)[0].trim()
        setFilters(old => old.tag === value ? { ...old, tag } : old)
      } else {
        await api.updateFeedbackCategory(value, { label })
      }
      refresh(value => value + 1)
      loadCounts()
    })
  }

  function updateItem(item: CollectionItem, replacement: CollectionItem | null) {
    setResult(old => {
      if (!old.page.items.some(found => found.id === item.id)) return old
      return { ...old, page: { total: old.page.total - Number(!replacement),
        items: old.page.items.flatMap(found => found.id !== item.id ? [found] : replacement ? [replacement] : []) } }
    })
    loadCounts()
  }

  function save(item: FeedbackRecord & { kind: 'comment' }, draft: FeedbackInput) {
    void mutate(async () => {
      const saved = await api.saveFeedback(item.ai, item.session_id, item.message_id, draft, item.id)
      updateItem(item, saved ? { ...saved, kind: 'comment' } : null)
      setEditing(undefined)
    })
  }

  function remove(item: CollectionItem) {
    if (!window.confirm(item.kind === 'favorite' ? '取消收藏这条消息？' : '删除这条评论？')) return
    void mutate(async () => {
      if (item.kind === 'favorite') await api.unstar(item.ai, item.session_id, item.message_id)
      else await api.deleteFeedback(item.id)
      updateItem(item, null)
      if (editing?.id === item.id) setEditing(undefined)
    })
  }

  function exportAll() {
    const { ai, role, tag, category, q } = filters
    void mutate(() => api.exportFeedback({ ai, role, tag, category, q }))
  }

  function edit(item: CollectionItem) {
    if (item.kind !== 'comment' || editing?.id === item.id) return
    setEditing({ id: item.id, draft: {
      rating: item.rating, categories: [...item.categories], comment: item.comment, expected: item.expected,
      remark: item.remark ?? '', tag: item.tag, comment_type: item.comment_type, feedback_scope: item.feedback_scope,
    } })
  }

  return <div className={styles.panel}>
    <aside className={styles.side} aria-label="评论收藏分类">
      {entries.map((entry, index) => renaming?.key === entry.key
        ? <input key={entry.key} className={styles.rename} maxLength={40} aria-label={`重命名 ${entry.label}`}
          autoFocus onFocus={event => event.target.select()} value={renamed} onChange={event => setRenamed(event.target.value)}
          onBlur={finishRename} onKeyDown={event => {
            if (event.nativeEvent.isComposing) return
            if (event.key === 'Enter') { event.preventDefault(); finishRename() }
            if (event.key === 'Escape') { event.preventDefault(); rename(undefined) }
          }} />
        : <button type="button" key={entry.key} className={`${styles.category} ${index > 1 ? styles.sub : ''}`}
          aria-pressed={entry.key === side} title={entry.title} disabled={busy} onClick={() => pick(entry.key)}
          onDoubleClick={index > 1 && !busy ? () => rename(entry) : undefined}>
          <span>{entry.label}</span><small>{entry.count || ''}</small>
        </button>)}
    </aside>
    <section className={styles.main}>
      <div className={styles.filters}>
        <select className={styles.sidePick} aria-label="评论收藏分类" value={side} disabled={busy} onChange={event => pick(event.target.value)}>
          {entries.map(entry => <option key={entry.key} value={entry.key}>{entry.label}</option>)}
        </select>
        <input type="search" placeholder="搜索评论和消息原文" aria-label="搜索评论和消息原文" value={filters.q ?? ''} disabled={busy}
          onChange={event => setFilters(old => ({ ...old, q: event.target.value }))} />
        <select aria-label="AI" value={filters.ai ?? ''} disabled={busy} onChange={event => setFilters(old => ({ ...old, ai: event.target.value }))}>
          <option value="">全部 AI</option><option value="claude-code">Claude Code</option><option value="codex">Codex</option>
        </select>
        <select aria-label="消息方" value={filters.role ?? ''} disabled={busy} onChange={event => setFilters(old => ({ ...old, role: event.target.value }))}>
          <option value="">全部消息</option><option value="assistant">AI 回答</option><option value="user">我的消息</option>
        </select>
        <small>{page.total} 条</small>
        {filters.kind !== 'favorite' && <button type="button" disabled={busy} onClick={exportAll}>导出评论 JSONL</button>}
      </div>
      {error && <div className={styles.error} role="alert">{error}
        {(!matches || !page.items.length) && <button type="button" disabled={busy} onClick={() => void load(filters)}>重试</button>}
      </div>}
      <div className={styles.list} aria-busy={loading || (!matches && !error)}>
        {page.items.map(item => {
          const hash = `#sessions/${item.ai}/${encodeURIComponent(item.session_id)}`
          return <CollectionCard key={item.id} item={item} labels={labels} href={href(hash)}
            openSession={event => {
              if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
              event.preventDefault()
              onOpenSession(hash)
            }}
            expanded={expanded.has(item.id)} toggle={() => setExpanded(old => {
              const next = new Set(old)
              if (!next.delete(item.id)) next.add(item.id)
              return next
            })}
            busy={busy || loading} edit={() => edit(item)} remove={() => remove(item)}
            editor={item.kind === 'comment' && editing?.id === item.id ? <CollectionEditor key={item.id}
              remark={!!(item.remark || item.comment_type)} draft={editing.draft} update={change => {
                setEditing(old => old?.id === item.id ? { ...old, draft: change(old.draft) } : old)
              }} api={api} signal={signal} categories={categories}
              busy={busy || loading} save={draft => save(item, draft)} close={() => setEditing(undefined)} /> : null} />
        })}
        {loading || (!matches && !error) ? <p role="status">正在加载…</p> : matches && !page.items.length && !error &&
          <p>{filters.q ? '没有搜到。' : '还没有。悬停会话里的消息，点 ☆ 收藏、点气泡写评论。'}</p>}
        {page.items.length < page.total && <button type="button" className={styles.more}
          disabled={loading || busy} onClick={() => void load(filters, page)}>加载更多</button>}
      </div>
    </section>
  </div>
}

function CollectionCard({ item, labels, href, openSession, expanded, toggle, busy, edit, remove, editor }: {
  item: CollectionItem
  labels: ReadonlyMap<string, string>
  href: string
  openSession: React.MouseEventHandler<HTMLAnchorElement>
  expanded: boolean
  toggle: () => void
  busy: boolean
  edit: () => void
  remove: () => void
  editor: React.ReactNode
}) {
  const contextId = useId()
  const { snapshot } = item
  const comment = item.kind === 'comment' ? item : null
  const source = item.role === 'user' ? '我的消息' : 'AI 回答'
  const context = [
    ['前一条回复', snapshot.previous_answer],
    ['这一轮的提问', item.role === 'assistant' && snapshot.prompt],
    [item.role === 'user' ? source : comment ? '被评论的回答' : '收藏的回答', snapshot.text],
    ['这一轮的最终回答', snapshot.answer !== snapshot.text && snapshot.answer],
    ['后续提问', snapshot.next_prompt],
  ]
  return <article className={styles.card}>
    <header>
      {!comment ? <span className={`${styles.kind} ${styles.favorite}`}>★ 收藏</span> : <>
        {comment.rating && <span className={styles.rating}>{comment.rating === 'down' ? '👎' : '👍'}</span>}
        {(comment.remark || comment.comment_type) && <span className={styles.kind}>
          {comment.tag || (comment.comment_type === 'issue' ? '问题线索' : comment.comment_type === 'dislike' ? '回复不满意' : '评论')}
        </span>}
        {comment.feedback_scope === 'personal' && <span className={styles.kind}>个人偏好未对齐</span>}
        {comment.categories.map(key => <span className={styles.tag} key={key}>{labels.get(key) ?? key}</span>)}
      </>}
      <span className={styles.source}>{aiLabels[item.ai] ?? item.ai} · {source} · {formatStamp(item.updated_at * 1000)}</span>
      <span className={styles.operations}>
        <a href={href} onClick={openSession}>打开会话</a>
        {comment && <button type="button" disabled={busy} onClick={edit}>修改</button>}
        <button type="button" className={styles.danger} disabled={busy} onClick={remove}>{comment ? '删除' : '取消收藏'}</button>
      </span>
    </header>
    {comment && (editor ?? <>
      {comment.remark && <p className={styles.comment}>{comment.remark}</p>}
      {comment.comment && <p className={styles.comment}>{comment.comment}</p>}
      {comment.expected && <p className={styles.expected}>应该：{comment.expected}</p>}
    </>)}
    <button type="button" className={`${styles.evidence} ${comment ? '' : styles.favoriteQuote}`}
      aria-expanded={expanded} aria-controls={contextId} onClick={toggle}>
      {comment && snapshot.prompt ? `问：${snapshot.prompt}` : snapshot.text}
    </button>
    <div id={contextId} className={styles.context} hidden={!expanded}>
      {expanded && <>
        {context.map(([label, body]) => body && <div key={String(label)}><b>{label}</b><pre>{body}</pre></div>)}
        <p className={styles.ids}>{snapshot.cwd} · 会话 {item.session_id} · 消息 {item.message_id}
          {snapshot.tools?.length ? ` · 用到 ${snapshot.tools.join('、')}` : ''}</p>
      </>}
    </div>
  </article>
}
