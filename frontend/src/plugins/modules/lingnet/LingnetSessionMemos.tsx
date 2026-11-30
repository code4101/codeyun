import React, { useEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import MarkdownContent from '@/components/rich-text/LingnetMarkdownContent'
import type { SessionMemo } from '@lingnet/sessionNotesApi'
import type { LingnetHostApi } from './lingnetHostApi'
import { LingnetSessionNoteEditor } from './LingnetSessionNoteEditor'

export default function LingnetSessionMemos({ api, signal, ai, sessionId, active, count }: {
  api: LingnetHostApi
  signal: AbortSignal
  ai: string
  sessionId: string
  active: boolean
  count: (ai: string, session: string, count: number) => void
}) {
  const [rows, setRows] = useState<SessionMemo[]>([])
  const [status, setStatus] = useState<'idle' | 'loading' | 'ready' | 'failed'>('idle')
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [editing, setEditing] = useState<SessionMemo | null>()
  const adding = useRef<HTMLButtonElement>(null)
  const isEditing = useRef(false)
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    if (!active || !sessionId || isEditing.current || signal.aborted) return
    let live = true
    setStatus('loading')
    setError('')
    void api.sessionMemos(ai, sessionId).then(items => {
      if (!live || signal.aborted) return
      setRows(items)
      setStatus('ready')
      count(ai, sessionId, items.length)
    }).catch(reason => {
      if (!live || signal.aborted) return
      setError(errorMessage(reason))
      setStatus('failed')
    })
    return () => { live = false }
  }, [api, signal, ai, sessionId, active, retry, count])

  function open(memo: SessionMemo | null) {
    isEditing.current = true
    setEditing(memo)
  }
  function close() {
    isEditing.current = false
    setEditing(undefined)
    requestAnimationFrame(() => adding.current?.focus())
  }
  async function save(text: string) {
    const saved = editing ? await api.editSessionMemo(ai, sessionId, editing.id, text)
      : await api.addSessionMemo(ai, sessionId, text)
    if (!mounted.current || signal.aborted) return
    const next = editing ? rows.map(row => row.id === saved.id ? saved : row) : [saved, ...rows]
    setRows(next)
    if (!editing) count(ai, sessionId, next.length)
  }
  async function remove() {
    if (!editing) return
    await api.removeSessionMemo(ai, sessionId, editing.id)
    if (!mounted.current || signal.aborted) return
    const next = rows.filter(row => row.id !== editing.id)
    setRows(next)
    count(ai, sessionId, next.length)
  }

  return <div className="lingnet-session-notes lingnet-memos">
    {!sessionId ? <p>选择会话后添加备忘。</p>
      : status === 'failed' ? <p role="alert">{error} <button type="button" onClick={() => setRetry(value => value + 1)}>重试</button></p>
        : status === 'loading' ? <p role="status">正在读取备忘…</p>
          : status === 'ready' && <>
            <button type="button" ref={adding} className="lingnet-note-text-button"
              disabled={editing !== undefined} onClick={() => open(null)}>＋ 添加卡片</button>
            <ul>
              {editing === null && <li><LingnetSessionNoteEditor label="添加备忘" text="" signal={signal} memo active={active}
                close={close} save={save} /></li>}
              {rows.map(row => <li key={row.id}>
                {editing?.id === row.id ? <LingnetSessionNoteEditor label="编辑备忘" text={row.text} signal={signal} memo active={active}
                  close={close} save={save} remove={remove} />
                  : <div className="lingnet-memo-card" role="button" tabIndex={editing === undefined ? 0 : -1}
                    aria-disabled={editing !== undefined} onClick={event => {
                      if (editing === undefined && event.target instanceof Element && !event.target.closest('a,button')) open(row)
                    }} onKeyDown={event => {
                      if (editing !== undefined || event.nativeEvent.isComposing) return
                      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open(row) }
                    }}><MarkdownContent text={row.text} /></div>}
              </li>)}
            </ul>
          </>}
  </div>
}
