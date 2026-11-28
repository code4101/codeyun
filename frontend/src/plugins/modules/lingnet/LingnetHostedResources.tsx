import React, { lazy, Suspense, useEffect, useRef, useState } from 'react'
import type { AccountSession } from '@/features/account/accountSession'
import { createLingnetHostApi } from './lingnetHostApi'
import './lingnetHostedResources.css'

const Memory = lazy(() => import('./LingnetMemory'))
const Skills = lazy(() => import('./LingnetSkills'))

export type ResourceSession = { ai: 'codex' | 'claude-code'; id: string }
const resourceLabels = { skills: '工程技能', instructions: '指令', memory: '记忆' } as const
type Resource = keyof typeof resourceLabels

/** Keep the original editors and authorization while scoping their catalog to the selected LingNet2 session. */
export default function LingnetHostedResources({ account, session, close }: {
  account: AccountSession; session: ResourceSession; close(): void
}) {
  const [runtime, setRuntime] = useState<{ signal: AbortSignal; api: ReturnType<typeof createLingnetHostApi> }>()
  const [scope, setScope] = useState<{ cwd: string }>()
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  const [resource, setResource] = useState<Resource>()
  const dialog = useRef<HTMLDialogElement>(null)
  const leave = useRef<(() => boolean) | null>(null)
  const [detail, setDetail] = useState<HTMLDivElement | null>(null)
  const [outline, setOutline] = useState<HTMLDivElement | null>(null)
  const { ai, id } = session

  useEffect(() => {
    const controller = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) controller.abort() })
    setRuntime({ api: createLingnetHostApi(account, controller.signal), signal: controller.signal })
    const view = dialog.current
    view?.showModal()
    return () => { stop(); controller.abort(); view?.close() }
  }, [account])

  useEffect(() => {
    if (!runtime) return
    const request = new AbortController()
    const signal = AbortSignal.any([runtime.signal, request.signal])
    const { token } = account.getSnapshot()
    setError('')
    void (async () => {
      const result = await fetch('/api/lingnet2/api/sessions/' + ai + '/' + encodeURIComponent(id), {
        headers: token ? { Authorization: 'Bearer ' + token } : undefined, cache: 'no-store', signal,
      })
      if (!result.ok) throw new Error('无法读取当前会话')
      const data = await result.json()
      if (data?.session?.ai !== ai || data.session.id !== id) throw new Error('无法确认当前会话')
      if (signal.aborted) return
      const cwd = typeof data.session.cwd === 'string' ? data.session.cwd : ''
      setScope({ cwd })
      setResource(cwd ? 'skills' : 'memory')
    })().catch(reason => {
      if (!signal.aborted) setError(reason instanceof Error ? reason.message : '无法读取当前会话')
    })
    return () => request.abort()
  }, [account, ai, id, attempt, runtime])

  function select(next: Resource) {
    if (next !== resource && (!leave.current || leave.current())) setResource(next)
  }

  function dismiss() {
    if (!leave.current || leave.current()) close()
  }

  const editing = resource && scope
  const Panel = resource === 'skills' ? Skills : Memory
  return <dialog ref={dialog} className="lingnet-hosted-resources" aria-label="当前会话的工程资源"
    onCancel={event => { event.preventDefault(); dismiss() }}>
    <header>
      <div className="lingnet-hosted-resource-tabs" role="group" aria-label="工程资源">
        {(Object.keys(resourceLabels) as Resource[]).map(key => <button key={key} type="button"
          aria-pressed={resource === key} disabled={!scope || (!scope.cwd && key !== 'memory')}
          onClick={() => select(key)}>{resourceLabels[key]}</button>)}
      </div>
      <button type="button" onClick={dismiss}>关闭</button>
    </header>
    {error && <p role="alert">{error} <button type="button" onClick={() => retry(n => n + 1)}>重试</button></p>}
    {!scope && !error && <p role="status">正在读取当前会话…</p>}
    <div className="lingnet-hosted-resource-body" hidden={!editing}>
      <div className="lingnet-session-document-host lingnet-hosted-resource-list">
        {editing && runtime && <Suspense fallback={<p role="status">正在加载文档列表…</p>}>
          <Panel key={resource} api={runtime.api} signal={runtime.signal}
            context={{ agent: ai === 'codex' ? 'codex' : 'claude', cwd: scope.cwd, active: true,
              mode: resource === 'skills' ? undefined : resource, detailTarget: detail, outlineTarget: outline, leave }} />
        </Suspense>}
      </div>
      <div className="lingnet-hosted-resource-detail" ref={setDetail} />
      <div className="lingnet-hosted-resource-outline" ref={setOutline} />
    </div>
  </dialog>
}

