import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { SessionExcerpt } from '@lingnet/sessionNotesApi'
import { formatStamp } from '@lingnet/chat/time'
import MarkdownContent from '@/components/rich-text/LingnetMarkdownContent'
import { LingnetSessionNoteEditor } from './LingnetSessionNoteEditor'

export interface SessionExcerptsView {
  scope: string
  rows: SessionExcerpt[]
  loading: boolean
  error: string
  ensure: () => Promise<boolean>
  reload: () => Promise<boolean>
  toggle: (mid: string, remove?: boolean) => Promise<void>
  read: (mid: string) => Promise<SessionExcerpt | undefined>
  edit: (mid: string, text: string) => Promise<SessionExcerpt>
}

export default function LingnetSessionExcerpts({ view, signal, active, jump }: {
  view: SessionExcerptsView
  signal: AbortSignal
  active: boolean
  jump: (mid: string) => void
}) {
  const [expanded, setExpanded] = useState('')
  const [body, setBody] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const request = useRef(0)
  const dialog = useRef<HTMLDialogElement>(null)
  const { scope, rows, loading, ensure } = view
  useEffect(() => {
    if (scope && active && !signal.aborted) void ensure()
  }, [scope, active, signal, ensure])
  useEffect(() => () => { request.current++ }, [])
  useLayoutEffect(() => {
    const element = dialog.current
    if (editing && element && !element.open) element.showModal()
    if (!editing && element?.open) element.close()
  }, [editing])

  async function preview(mid: string) {
    const id = ++request.current
    setExpanded(expanded === mid ? '' : mid)
    setBody(null)
    setError('')
    setNotice('')
    if (expanded === mid) return
    try {
      const item = await view.read(mid)
      if (id === request.current && !signal.aborted) setBody(item?.text ?? null)
    } catch (reason) {
      if (id === request.current && !signal.aborted) setError(errorMessage(reason))
    }
  }

  async function copy() {
    if (!body || signal.aborted) return
    try { await navigator.clipboard.writeText(body); setNotice('已复制摘录正文') }
    catch { setNotice('无法访问剪贴板，可选中正文后复制') }
  }

  return <div className="lingnet-session-notes lingnet-excerpts">
    {!scope ? <p>选择会话后查看摘录。</p>
      : view.error ? <p role="alert">{view.error} <button type="button" onClick={() => void view.reload()}>重试</button></p>
        : loading ? <p role="status">读取摘录…</p>
          : !rows.length ? <p>右键消息可加入摘录。</p>
            : <ul>{rows.map(row => <li key={row.message_id}>
              <button type="button" className="lingnet-excerpt-preview" aria-expanded={expanded === row.message_id}
                onClick={() => void preview(row.message_id)}>
                <span className="lingnet-excerpt-meta">{row.role === 'user' ? '提问' : '回复'}
                  {row.ts && <time>{formatStamp(row.ts)}</time>}</span>
                {expanded !== row.message_id && <span className="lingnet-excerpt-snippet">{row.text || '（无文字，见原消息）'}</span>}
              </button>
              {expanded === row.message_id && <div className="lingnet-excerpt-detail">
                {error ? <p role="alert">{error}</p> : body === null ? <p role="status">读取正文…</p>
                  : <MarkdownContent text={body || '（无文字，见原消息）'} />}
                <div className="lingnet-note-actions">
                  <button type="button" onClick={() => jump(row.message_id)}>跳到原消息</button>
                  {body !== null && <button type="button" onClick={() => setEditing(true)}>编辑</button>}
                  {body && <button type="button" onClick={() => void copy()}>复制正文</button>}
                  <button type="button" onClick={() => void view.toggle(row.message_id, true)}>移除摘录</button>
                </div>
                {notice && <p role="status">{notice}</p>}
              </div>}
            </li>)}</ul>}
    <dialog className="lingnet-excerpt-dialog" ref={dialog} aria-label="编辑摘录" onCancel={event => {
      event.preventDefault()
      if (!busy) setEditing(false)
    }}>
      {editing && body !== null && <>
        <h3>编辑摘录</h3>
        <LingnetSessionNoteEditor label="摘录正文" text={body} signal={signal} close={() => setEditing(false)} onBusy={setBusy}
          save={async text => { setBody((await view.edit(expanded, text)).text) }} />
      </>}
    </dialog>
  </div>
}
