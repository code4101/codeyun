import React, { Fragment, useEffect, useRef, useState } from 'react'
import api from '@/api'
import { studyEndpoint, videoStudyError } from './studyVideoTypes'

interface Comment {
  id: string
  author: string
  text: string
  likes: number
  time: number
  reply_count: number
  replies: Comment[]
}
type Results = { items: Comment[]; total: number }
type Thread = Results & { page: number }
const pageSize = 20
const timePattern = /^(\d{1,2}:\d{2}(?::\d{2})?)$/

function CommentText({ text, seek }: { text: string; seek: (seconds: number) => void }) {
  return <>{text.split(/(\b\d{1,2}:\d{2}(?::\d{2})?\b)/).map((part, index) => timePattern.test(part)
    ? <button type="button" key={index} onClick={() => seek(part.split(':').reduce((seconds, value) => seconds * 60 + Number(value), 0))}>{part}</button>
    : <Fragment key={index}>{part}</Fragment>)}</>
}

export function CommentsTool({ id, seek }: { id: string; seek: (seconds: number) => void }) {
  const [results, setResults] = useState<Results>({ items: [], total: 0 })
  const [threads, setThreads] = useState<Record<string, Thread>>({})
  const [page, setPage] = useState(1)
  const [sort, setSort] = useState('hot')
  const [attempt, retry] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const active = useRef<AbortController>(undefined)
  const endpoint = `${studyEndpoint(id)}/comments`

  useEffect(() => {
    const request = new AbortController()
    active.current = request
    const { signal } = request
    setLoading(true)
    setError('')
    void api.get<Results>(endpoint, { params: { page, sort }, timeout: 60_000, signal }).then(({ data }) => {
      if (!signal.aborted) {
        setResults(data)
        setThreads({})
      }
    }, error => { if (!signal.aborted) setError(videoStudyError(error, '评论加载失败')) })
      .finally(() => { if (!signal.aborted) setLoading(false) })
    return () => request.abort()
  }, [endpoint, page, sort, attempt])

  async function loadReplies(root: string) {
    const signal = active.current?.signal
    if (!signal || signal.aborted || loading) return
    const next = (threads[root]?.page || 0) + 1
    setLoading(true)
    setError('')
    try {
      const { data } = await api.get<Results>(endpoint, { params: { root, page: next }, timeout: 60_000, signal })
      if (!signal.aborted) setThreads(previous => ({
        ...previous, [root]: { page: next, total: data.total, items: [...(previous[root]?.items ?? []), ...data.items] },
      }))
    } catch { if (!signal.aborted) setError('回复加载失败，请重试') }
    finally { if (!signal.aborted) setLoading(false) }
  }

  return <section className="study-comments-tool">
    <div className="study-comments-toolbar">
      <select value={sort} aria-label="评论排序" onChange={event => { setSort(event.target.value); setPage(1) }}>
        <option value="hot">热门评论</option><option value="new">最新评论</option>
      </select>
      <span>{results.total} 条</span><button type="button" disabled={loading} onClick={() => retry(value => value + 1)}>刷新</button>
    </div>
    {error && <p role="alert">{error} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>}
    <div className="study-comments-list" aria-busy={loading}>
      {loading && <p>正在加载评论…</p>}
      {results.items.map(item => {
        const thread = threads[item.id]
        return <article key={item.id}>
          <header><strong>{item.author}</strong><small>赞 {item.likes}</small></header>
          <p><CommentText text={item.text} seek={seek} /></p>
          <small>{new Date(item.time * 1000).toLocaleDateString()}</small>
          <div className="study-comment-replies">
            {(thread?.items || item.replies).map(reply => <p key={reply.id}><strong>{reply.author}：</strong>{reply.text}</p>)}
            {item.reply_count > 0 && (!thread || thread.items.length < thread.total)
              && <button type="button" disabled={loading} onClick={() => void loadReplies(item.id)}>
                {thread ? '加载更多回复' : `查看 ${item.reply_count} 条回复`}
              </button>}
          </div>
        </article>
      })}
      {!loading && !results.items.length && !error && <p>暂无评论</p>}
    </div>
    <div className="study-comments-toolbar">
      <button type="button" disabled={loading || page === 1} onClick={() => setPage(value => value - 1)}>上一页</button>
      <span>第 {page} 页</span>
      <button type="button" disabled={loading || page * pageSize >= results.total} onClick={() => setPage(value => value + 1)}>下一页</button>
    </div>
  </section>
}
