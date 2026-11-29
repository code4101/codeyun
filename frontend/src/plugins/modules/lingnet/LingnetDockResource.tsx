import React, { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { createMemoryApi } from '@lingnet/memoryApi'
import { createSkillApi } from '@lingnet/skillApi'
import type { HttpClient } from '@lingnet/workspaceApi'

const Memory = lazy(() => import('./LingnetMemory'))
const Skills = lazy(() => import('./LingnetSkills'))

type ResourceSession = { ai: 'codex' | 'claude-code'; id: string; owner: string }

function resourceBinding(session: ResourceSession, signal: AbortSignal) {
  let authorizedToken: string | undefined

  async function request<T>(path: string, token: string, method = 'GET', data?: unknown, params?: Record<string, unknown>) {
    signal.throwIfAborted()
    if (localStorage.getItem('token') !== token) throw new Error('登录状态已更新，请重试')
    const url = new URL('/api' + path, location.origin)
    for (const [key, value] of Object.entries(params ?? {})) if (value != null) url.searchParams.set(key, String(value))
    const result = await fetch(url, { method, signal: AbortSignal.any([signal, AbortSignal.timeout(30_000)]), cache: 'no-store', headers: {
      Authorization: `Bearer ${token}`, ...(data === undefined ? {} : { 'Content-Type': 'application/json' }),
    }, body: data === undefined ? undefined : JSON.stringify(data) })
    signal.throwIfAborted()
    if (localStorage.getItem('token') !== token) throw new Error('登录状态已更新，请重试')
    if (!result.ok) {
      const error = await result.json().catch(() => undefined)
      throw new Error(typeof error?.detail === 'string' ? error.detail : `请求失败（${result.status}）`)
    }
    return await result.json() as T
  }

  async function authorize() {
    const token = localStorage.getItem('token')
    if (!token) throw new Error('请登录宿主账号')
    if (token !== authorizedToken) {
      const user = await request<{ id: string | number }>('/auth/me', token)
      if (String(user.id) !== session.owner) throw new Error('当前账号无法管理工程资源')
      authorizedToken = token
    }
    return token
  }

  async function send<T>(path: string, method?: string, data?: unknown, params?: Record<string, unknown>) {
    return { data: await request<T>(path, await authorize(), method, data, params) }
  }

  const http: HttpClient = {
    get: (path, config) => send(path, 'GET', undefined, config?.params),
    put: (path, data) => send(path, 'PUT', data),
    post: (path, data) => send(path, 'POST', data),
    delete: path => send(path, 'DELETE'),
  }

  return { ...createSkillApi(http), ...createMemoryApi(http), async sessionDirectory() {
    const view = await request<{ session: { ai: string; id: string; cwd?: string } }>(
      `/lingnet2/api/sessions/${session.ai}/${encodeURIComponent(session.id)}`, await authorize())
    if (view.session?.ai !== session.ai || view.session.id !== session.id) throw new Error('无法确认当前会话')
    return typeof view.session.cwd === 'string' ? view.session.cwd : ''
  } }
}

/** Uses the same host catalogs and editor in the second-generation workbench. */
export default function LingnetDockResource({ session, resource, visible, active, detailTarget, outlineTarget, registerLeave }: {
  session: ResourceSession; resource: 'skills' | 'instructions' | 'memory'; visible: boolean; active: boolean
  detailTarget: HTMLElement | null; outlineTarget: HTMLElement | null
  registerLeave(handler?: () => boolean): void
}) {
  const { ai, id, owner } = session
  const leave = useRef<(() => boolean) | null>(null)
  const [visited, setVisited] = useState(visible)
  const [scope, setScope] = useState<{ signal: AbortSignal; api: ReturnType<typeof resourceBinding>; cwd: string }>()
  const [problem, setProblem] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => { if (visible) setVisited(true) }, [visible])
  useEffect(() => {
    registerLeave(() => leave.current?.() ?? true)
    return () => registerLeave()
  }, [registerLeave])
  useEffect(() => {
    if (!visited) return
    const controller = new AbortController()
    const { signal } = controller
    const api = resourceBinding({ ai, id, owner }, signal)
    setProblem('')
    void api.sessionDirectory().then(cwd => { if (!signal.aborted) setScope({ signal, api, cwd }) }).catch(error => {
      if (!signal.aborted) setProblem(error instanceof Error ? error.message : '无法读取当前会话')
    })
    return () => controller.abort()
  }, [visited, ai, id, owner, attempt])

  if (problem) return <p role="alert">{problem} <button type="button" onClick={() => setAttempt(value => value + 1)}>重试</button></p>
  if (!scope) return <p role="status">正在读取当前会话…</p>
  if (!scope.cwd && resource !== 'memory') return <p>当前会话没有工作目录。</p>
  const Panel = resource === 'skills' ? Skills : Memory
  return <div className="lingnet-session-document-host">
    <Suspense fallback={<p role="status">正在加载文档列表…</p>}>
      <Panel api={scope.api} signal={scope.signal} context={{ agent: ai === 'codex' ? 'codex' : 'claude', cwd: scope.cwd,
        mode: resource === 'skills' ? undefined : resource, active, detailTarget, outlineTarget, leave }} />
    </Suspense>
  </div>
}
