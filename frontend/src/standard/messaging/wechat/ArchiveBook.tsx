import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { fetchWeChatChatBookStatus, fetchWeChatChatBookTask, startWeChatChatBook, type WeChatChatBookSnapshot,
  type WeChatChatBookTask, type WeChatDbChat } from '@/api/wechatArchive'
import { ArchiveDialog } from './ArchiveDialog'
import { formatNumber, getErrorMessage } from './archiveDisplay'

function bookProgress(task: WeChatChatBookTask | null, snapshot: WeChatChatBookSnapshot | null) {
  if (task?.running) return task.message || '正在后台整理'
  if (task?.status === 'failed') return task.error || '整理失败'
  if (snapshot?.status === 'error') return snapshot.error || '整理失败'
  if (snapshot?.status === 'done') {
    const book = snapshot.book
    return book ? `已整理 ${book.month_count ?? book.chapter_count} 个月，约 ${book.estimated_page_count} 页` : '已存入图书馆'
  }
  return '系统按年份和月份整理群聊语录，过滤低信息内容。'
}

export default function ArchiveBook({ chat, device, close, openLibrary }: {
  chat: WeChatDbChat; device: string; close: () => void; openLibrary: (path: string) => void
}) {
  const defaultTitle = `${chat.name || '微信群聊'}群志`
  const [title, setTitle] = useState(defaultTitle)
  const [snapshot, setSnapshot] = useState<WeChatChatBookSnapshot | null>(null)
  const [task, setTask] = useState<WeChatChatBookTask | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const lifetime = useRef<AbortController | null>(null)
  useLayoutEffect(() => {
    const request = new AbortController()
    lifetime.current = request
    return () => { request.abort(); lifetime.current = null }
  }, [])
  useEffect(() => {
    const signal = lifetime.current?.signal
    if (!signal) return
    void fetchWeChatChatBookStatus({ device_id: device, chat_username: chat.username }, signal).then(result => {
      if (signal.aborted) return
      setSnapshot(result.snapshot)
      setTask(result.task)
      if (result.snapshot?.title) setTitle(result.snapshot.title)
    }).catch(failure => {
      if (!signal.aborted) setError(getErrorMessage(failure))
    }).finally(() => { if (!signal.aborted) setLoading(false) })
  }, [device, chat.username])

  const taskId = task?.running ? task.task_id : undefined
  useEffect(() => {
    if (!taskId) return
    const request = new AbortController()
    const { signal } = request
    let timer: number | undefined
    async function poll(id: string) {
      try {
        const result = await fetchWeChatChatBookTask(id, signal)
        if (signal.aborted) return
        if (result.status === 'completed') {
          const done = await fetchWeChatChatBookStatus({ device_id: device, chat_username: chat.username }, signal)
          if (!signal.aborted) setSnapshot(done.snapshot)
        }
        if (signal.aborted) return
        setTask(result)
        if (result.running) timer = window.setTimeout(() => { void poll(id) }, 2000)
      } catch (failure) {
        if (!signal.aborted) setError(getErrorMessage(failure))
      }
    }
    void poll(taskId)
    return () => { request.abort(); window.clearTimeout(timer) }
  }, [taskId, device, chat.username])

  async function generate(force: boolean) {
    const signal = lifetime.current?.signal
    if (!signal || loading || task?.running) return
    setLoading(true)
    setError('')
    try {
      const response = await startWeChatChatBook({
        device_id: device, chat_username: chat.username, title: title.trim() || defaultTitle, force,
      }, signal)
      if (signal.aborted) return
      setSnapshot(response.snapshot)
      setTask(response.task)
    } catch (failure) {
      if (!signal.aborted) setError(getErrorMessage(failure))
    } finally {
      if (!signal.aborted) setLoading(false)
    }
  }

  const done = snapshot?.status === 'done'
  const statistics = snapshot?.statistics
  return <ArchiveDialog label="群聊语录成书" className="archive-book-dialog" close={close}>
    <div className="book-dialog" aria-busy={loading}>
      <h2>群聊语录成书</h2>
      <p className="book-source">{chat.name} · {formatNumber(chat.message_count)} 条消息</p>
      <label>书名<input value={title} maxLength={240} onChange={event => setTitle(event.currentTarget.value)} /></label>
      {error && <p role="alert">{error}</p>}
      <p className="book-progress" role="status">{loading ? '正在读取书稿状态…' : bookProgress(task, snapshot)}</p>
      {Boolean(task?.running && task.progress_total) &&
        <progress aria-label="整理进度" value={task?.progress_current || 0} max={task?.progress_total ?? undefined} />}
      {statistics && <dl className="book-statistics">
        <div><dt>扫描</dt><dd>{formatNumber(statistics.scanned_message_count)}</dd></div>
        <div><dt>入选</dt><dd>{formatNumber(statistics.kept_message_count)}</dd></div>
        <div><dt>过滤</dt><dd>{formatNumber(statistics.discarded_message_count)}</dd></div>
      </dl>}
      <footer className="archive-book-actions">
        <button type="button" onClick={close}>关闭</button>
        <button type="button" disabled={loading || Boolean(task?.running)} onClick={() => { void generate(done) }}>
          {done ? '重新整理' : '开始整理'}
        </button>
        {done && <button type="button" onClick={() => openLibrary(snapshot?.library_path || '/notes/library')}>打开图书馆</button>}
      </footer>
    </div>
  </ArchiveDialog>
}
