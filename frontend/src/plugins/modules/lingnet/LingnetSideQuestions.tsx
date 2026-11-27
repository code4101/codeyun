import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { sideQuestionImagePayload } from '@lingnet/chat/sideQuestionImages'
import { formatStamp } from '@lingnet/chat/time'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'
import MarkdownContent from '@/components/rich-text/LingnetMarkdownContent'
import { LingnetSideQuestionComposer } from './LingnetSideQuestionComposer'
import './lingnetSideQuestions.css'

type Entry = {
  id: string; question: string; answer?: string; error?: string; pending: boolean
  askedAt: number; images?: string[]; imageCount?: number
}
type History = Record<string, Entry[]>

function readCache<T extends object>(kind: 'localStorage' | 'sessionStorage', key?: string): T {
  try {
    const value = key ? JSON.parse(window[kind].getItem(key) || '{}') : {}
    return value && typeof value === 'object' && !Array.isArray(value) ? value : {} as T
  } catch { return {} as T }
}

function writeCache(kind: 'localStorage' | 'sessionStorage', key: string | undefined, value: object) {
  if (!key) return
  try { window[kind].setItem(key, JSON.stringify(value)) } catch { /* Storage can be unavailable. */ }
}

export default function LingnetSideQuestions({ api, signal, viewerId, ai, sessionId, cwd, headerTarget, titleTarget }: {
  api: LingnetHostApi
  signal: AbortSignal
  viewerId?: string
  ai: string
  sessionId: string
  cwd: string
  headerTarget?: HTMLElement | null
  titleTarget?: HTMLElement | null
}) {
  // The original unscoped browser cache has no author metadata for shared sessions.
  const historyKey = viewerId && `lingnet:btw:v2:${viewerId}`
  const branchKey = viewerId && `lingnet:side-threads:v2:${viewerId}`
  const [history, setHistory] = useState(() => Object.fromEntries(
    Object.entries(readCache<History>('localStorage', historyKey)).filter(([, rows]) => Array.isArray(rows))
      .map(([key, rows]) => [key, rows.filter(row => typeof row?.id === 'string' && typeof row.question === 'string'
        && Number.isFinite(row.askedAt) && Math.abs(row.askedAt) <= 8.64e15 && !row.pending)]),
  ))
  const [branchIds] = useState(() => readCache<Record<string, string>>('sessionStorage', branchKey))
  const inFlight = useRef(new Set<string>())
  const restarting = useRef(new Set<string>())
  const [resets, setResets] = useState<ReadonlySet<string>>(new Set())
  const list = useRef<HTMLDivElement>(null)
  const live = useRef(true)
  const scope = `${ai}/${sessionId}`
  const entries = history[scope] ?? []
  const codex = ai === 'codex'
  const pending = codex && entries.some(entry => entry.pending)
  const resetting = resets.has(scope)

  useEffect(() => {
    live.current = true
    return () => { live.current = false }
  }, [])
  useEffect(() => {
    if (signal.aborted) return
    const done = Object.entries(history).map(([key, rows]) => [key,
      rows.filter(row => !row.pending).map(({ images, ...row }) => ({
        ...row, imageCount: images?.length ?? row.imageCount,
      })),
    ] as const).filter(([, rows]) => rows.length).slice(-50)
    writeCache('localStorage', historyKey, Object.fromEntries(done))
  }, [history, historyKey, signal])

  useLayoutEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight
  }, [scope, entries])

  function update(key: string, change: (rows: Entry[]) => Entry[]) {
    setHistory(previous => {
      const { [key]: rows = [], ...other } = previous
      return { ...other, [key]: change(rows).slice(-30) }
    })
  }

  function submit(question: string, images: string[]) {
    if (signal.aborted || restarting.current.has(scope) || (codex && inFlight.current.has(scope))
      || (!question && !images.length)) return false
    const id = crypto.randomUUID()
    if (codex) inFlight.current.add(scope)
    update(scope, rows => [...rows, { id, question, images, askedAt: Date.now(), pending: true }])
    const complete = (change: { answer?: string; error?: string }) => {
      if (live.current && !signal.aborted) {
        update(scope, rows => rows.map(row => row.id === id ? { ...row, ...change, pending: false } : row))
      }
    }
    void api.askBtw(ai, sessionId, question, cwd, images.map(sideQuestionImagePayload),
      codex && typeof branchIds[scope] === 'string' ? branchIds[scope] : '').then(result => {
      if (codex && result.side_id && live.current && !signal.aborted) {
        branchIds[scope] = result.side_id
        writeCache('sessionStorage', branchKey, branchIds)
      }
      complete({ answer: result.answer || '（没有回答）' })
    }).catch(reason => complete({ error: errorMessage(reason) }))
      .finally(() => inFlight.current.delete(scope))
    return true
  }

  async function restart() {
    if (signal.aborted || inFlight.current.has(scope) || restarting.current.has(scope)) return
    restarting.current.add(scope)
    setResets(new Set(restarting.current))
    try {
      const branch = branchIds[scope]
      if (typeof branch === 'string' && branch) await api.closeSide(sessionId, branch)
      if (!live.current || signal.aborted) return
      delete branchIds[scope]
      writeCache('sessionStorage', branchKey, branchIds)
      update(scope, () => [])
    } catch (reason) {
      if (live.current && !signal.aborted) update(scope, rows => [...rows, {
        id: crypto.randomUUID(), question: '重新开始', error: errorMessage(reason), pending: false, askedAt: Date.now(),
      }])
    } finally {
      restarting.current.delete(scope)
      if (live.current && !signal.aborted) setResets(new Set(restarting.current))
    }
  }

  const mode = codex ? '/side · 可追问' : '/btw · 单轮'
  const hint = codex ? '独立临时分支，支持连续追问。空闲 30 分钟或服务重启后需重新开始。'
    : '每条旁问独立，带主会话上下文。'
  const title = <span className="lingnet-side-mode" title={hint}>{headerTarget ? mode : `旁问 ${mode}`}</span>
  const actions = <div className="lingnet-side-head" data-inline={!!headerTarget}>
    {titleTarget ? createPortal(title, titleTarget) : title}
    {codex && <button type="button" disabled={pending || resetting} onClick={() => void restart()}>重新开始</button>}
  </div>
  return <aside className="lingnet-side-questions" aria-label="旁问">
    {headerTarget ? createPortal(actions, headerTarget) : actions}
    <div ref={list} className="lingnet-side-history">
      {entries.map(entry => <article key={entry.id}>
        <div className="lingnet-side-question" tabIndex={0}>
          {!!entry.images?.length && <div className="lingnet-side-thumbnails">{entry.images.map((src, index) =>
            <img src={src} key={index} alt={`提问图片 ${index + 1}`} />)}</div>}
          {!entry.images?.length && entry.imageCount ? <span>[图片 ×{entry.imageCount}] </span> : null}
          {entry.question}
          {!entry.pending && <button type="button" aria-label="移除此条旁问"
            title={codex ? '移除显示记录，分支上下文仍保留' : '删除'}
            onClick={() => update(scope, rows => rows.filter(row => row.id !== entry.id))}>×</button>}
          <time dateTime={new Date(entry.askedAt).toISOString()}>{formatStamp(entry.askedAt)}</time>
        </div>
        {entry.pending ? <p role="status">在读会话上下文…</p>
          : entry.error ? <p role="alert">{entry.error}</p> : <MarkdownContent text={entry.answer ?? ''} />}
      </article>)}
    </div>
    <LingnetSideQuestionComposer key={scope} codex={codex} pending={pending} resetting={resetting} submit={submit} />
  </aside>
}
