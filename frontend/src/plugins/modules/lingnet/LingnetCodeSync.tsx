import React, { useEffect, useRef, useState } from 'react'
import type { CodeSyncView } from '@lingnet/workspaceApi'
import { formatStamp } from '@lingnet/chat/time'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'

type SyncApi = Pick<LingnetHostApi, 'codeSync' | 'startCodeSync'>

export function LingnetCodeSync({ api, signal }: { api: SyncApi; signal: AbortSignal }) {
  const [view, setView] = useState<CodeSyncView>()
  const [starting, setStarting] = useState(false)
  const [notice, setNotice] = useState<{ ok: boolean; text: string }>()
  const running = useRef(false)

  useEffect(() => {
    if (starting) return
    let live = true
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const next = await api.codeSync()
        if (!live || signal.aborted) return
        if (running.current && !next.running && next.last) {
          const { last } = next
          setNotice({ ok: last.ok, text: last.ok ? [...(last.notes ?? []), last.effect].filter(Boolean).join('，')
            : `同步没完成（${last.step}）：${last.error}` })
        }
        running.current = !!next.running
        setView(next)
      } catch { /* The service can be restarting after synchronization. */ }
      if (live && !signal.aborted) timer = setTimeout(poll, running.current ? 2000 : 60000)
    }
    timer = setTimeout(poll, running.current ? 2000 : 0)
    return () => { live = false; clearTimeout(timer) }
  }, [api, signal, starting])

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(undefined), notice.ok ? 3500 : 8000)
    return () => clearTimeout(timer)
  }, [notice])

  async function start() {
    if (starting || view?.running) return
    setStarting(true)
    setNotice(undefined)
    try {
      const next = await api.startCodeSync()
      if (!signal.aborted) {
        running.current = true
        setView(next)
      }
    } catch (error) {
      if (!signal.aborted) setNotice({ ok: false, text: errorMessage(error) })
    } finally {
      if (!signal.aborted) setStarting(false)
    }
  }

  if (view && !view.available) return null
  const up = (view?.ahead || 0) + (view?.changed ? 1 : 0)
  const down = view?.behind || 0
  const busy = starting || !!view?.running
  const difference = [up ? `↑${up}` : '', down ? `↓${down}` : ''].filter(Boolean).join(' ')
  const last = view?.last
  const previous = last?.ok ? [...(last.notes ?? []), last.effect].filter(Boolean).join('，')
    : last ? `失败（${last.step}）${last.error}` : ''
  const title = ['点一下：提交本机改动、合入 GitHub 的更新、推回 GitHub，并让新代码生效',
    up ? `↑${up}：本机有 ${up} 个提交待上传${view?.changed ? '（含工作区改动，同步时自动提交）' : ''}` : '',
    down ? `↓${down}：GitHub 有 ${down} 个新提交待拉取` : '', view?.fetch_error, view?.error,
    view?.fetched_at ? `上次查看 GitHub：${formatStamp(view.fetched_at * 1000)}` : '',
    last ? `上次同步：${formatStamp(last.at * 1000)} ${previous}` : '',
  ].filter(Boolean).join('\n')
  const tone = busy ? '' : last && !last.ok ? 'bad' : view?.fetch_error || view?.error ? 'warn' : difference ? 'todo' : ''
  return <div className="lingnet-route-sync">
    <button type="button" className={`lingnet-sync-button ${tone}`} title={title} disabled={busy} onClick={() => void start()}>
      <svg className={busy ? 'spinning' : undefined} aria-hidden="true" viewBox="0 0 16 16" fill="none"
        stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
        <path d="M13.5 8a5.5 5.5 0 0 1-9.7 3.5M2.5 8a5.5 5.5 0 0 1 9.7-3.5M12.5 1.8v2.9H9.6M3.5 14.2v-2.9h2.9" />
      </svg>
      {busy ? view?.step || '同步中' : view ? difference || '已同步' : '同步'}
    </button>
    {notice && <span className="lingnet-sync-notice" role={notice.ok ? 'status' : 'alert'}>{notice.text}</span>}
  </div>
}
