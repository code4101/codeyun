import React, { lazy, Suspense, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { lingnetGroups } from './lingnetNavigation'
import type { BrowserHandoffChoice, BrowserHandoffReview, BrowserHandoffState } from './legacyBrowserOutbox'
import './lingnetRoute.css'

const LegacyLingnet = lazy(() => import('./route'))
const Lingnet2 = lazy(() => import('./preview'))

type ReleaseMode = 'off' | 'enabled' | 'primary'
type SessionStatus = 'available' | 'unavailable' | 'retrying'
const connectionTimeout = 12_000
const reviewReason: Record<BrowserHandoffReview['reason'], string> = {
  delivery: '原投递结果待确认', permission: '原运行权限未开放', access: '当前账号无法续发到原会话',
  attachment: '原附件不可用', target: '找不到对应的二代会话', rejected: '二代未接受这条消息',
}

async function checkSession(path: string, token: string, signal: AbortSignal, allowGetFallback: boolean): Promise<SessionStatus> {
  const options = { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', signal } as const
  let response = await fetch(path, { ...options, method: 'HEAD' })
  // Older native builds did not implement HEAD. Distinguish their generic 404
  // from a session 404 issued by the current runtime.
  if (allowGetFallback && (response.status === 404 || response.status === 405) && !response.headers.has('X-LingNet-Session-Probe')) {
    response = await fetch(path, options)
    void response.body?.cancel()
  }
  if (response.ok) return 'available'
  if ([400, 401, 403, 404, 405, 410].includes(response.status)) return 'unavailable'
  return 'retrying'
}

export default function LingnetProduction(services: ReactRouteServices) {
  const [release, setRelease] = useState<{
    generation: number; mode: ReleaseMode; revision: string; acceptingHandoff: boolean
  }>()
  const [releaseError, setReleaseError] = useState<number>()
  const [sessionCheck, setSessionCheck] = useState<{ key: string; path: string; generation: number; status: SessionStatus }>()
  const { route, account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const [lastSession, setLastSession] = useState<{ generation: number; hash: string }>()
  const [embeddedRoute, setEmbeddedRoute] = useState<{ source: string; hash: string }>()
  const [handoff, setHandoff] = useState<BrowserHandoffState>()
  const [sending, setSending] = useState<string>()
  const recoverHandoff = useRef<((choice: BrowserHandoffChoice) => Promise<void>) | undefined>(undefined)
  const secondary = route.path === '/cluster/lingnet2'
  const forceLegacy = new URLSearchParams(route.fullPath.split('#', 1)[0].split('?')[1]).get('lingnet') === 'legacy'
  const collectionRoute = route.hash === '#collection' || route.hash === '#feedback'
  const session = /^#sessions\/(codex|claude-code|dsh)\/([a-zA-Z0-9_.-]+)$/.exec(route.hash)
  const peer = /^#sessions\/device\/([a-zA-Z0-9][\w.-]{0,99})$/.exec(route.hash)
  const allowGetFallback = !peer
  const isLegacyDraft = /^#sessions\/(codex|claude-code|dsh)\/new\/[\w-]+$/.test(route.hash)
  const sessionPath = session ? `/api/lingnet2/api/sessions/${session[1]}/${encodeURIComponent(session[2])}`
    : peer ? `/api/lingnet2/api/peer-messages/${encodeURIComponent(peer[1])}` : null
  const target = forceLegacy || secondary ? null : sessionPath
  const activeRelease = release?.generation === generation ? release : undefined
  const sessionCheckKey = activeRelease?.mode === 'primary' && target ? JSON.stringify([generation, activeRelease.revision, target]) : null

  useEffect(() => {
    const controller = new AbortController()
    let checking = false
    async function checkRelease() {
      if (checking || controller.signal.aborted) return
      checking = true
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(connectionTimeout)])
        const response = await fetch('/api/lingnet-host/release', { cache: 'no-store', signal })
        if (!response.ok && response.status !== 404) throw new Error('暂时无法确认灵网入口')
        const data = response.ok ? await response.json() : null
        const mode: ReleaseMode = data?.mode === 'primary' ? 'primary' : data?.mode === 'enabled' ? 'enabled' : 'off'
        const revision = typeof data?.revision === 'string' ? data.revision : ''
        const acceptingHandoff = mode === 'primary' && !!revision && data?.acceptingHandoff === true
        if (!controller.signal.aborted) {
          setReleaseError(undefined)
          setRelease(previous => previous?.generation === generation && previous.mode === mode &&
            previous.revision === revision && previous.acceptingHandoff === acceptingHandoff ? previous :
            { generation, mode, revision, acceptingHandoff })
        }
      } catch {
        if (!controller.signal.aborted) setReleaseError(generation)
      } finally {
        checking = false
      }
    }
    const checkVisible = () => { if (!document.hidden) void checkRelease() }
    void checkRelease()
    const poll = window.setInterval(checkVisible, 5000)
    document.addEventListener('visibilitychange', checkVisible)
    window.addEventListener('online', checkVisible)
    return () => {
      controller.abort()
      window.clearInterval(poll)
      document.removeEventListener('visibilitychange', checkVisible)
      window.removeEventListener('online', checkVisible)
    }
  }, [account, generation])

  useEffect(() => {
    if (!target || !sessionCheckKey) { setSessionCheck(undefined); return }
    const controller = new AbortController()
    let checking = false
    let complete = false
    async function verify() {
      if (checking || complete || controller.signal.aborted || !target || !sessionCheckKey) return
      checking = true
      let status: SessionStatus = 'retrying'
      try {
        const token = account.getSnapshot().token
        status = token ? await checkSession(target, token, AbortSignal.any([controller.signal, AbortSignal.timeout(connectionTimeout)]), allowGetFallback) : 'unavailable'
      } catch { /* Keep the primary route selected while the next lookup retries. */ }
      finally { checking = false }
      if (!controller.signal.aborted) {
        complete = status !== 'retrying'
        setSessionCheck(previous => status === 'retrying' && previous?.path === target &&
          previous.generation === generation && previous.status === 'available' ? previous :
          { key: sessionCheckKey, path: target, generation, status })
      }
    }
    const recheck = () => { if (!document.hidden) void verify() }
    void verify()
    const poll = window.setInterval(recheck, 5000)
    window.addEventListener('online', recheck)
    return () => {
      controller.abort()
      window.clearInterval(poll)
      window.removeEventListener('online', recheck)
    }
  }, [account, generation, sessionCheckKey, target, allowGetFallback])

  const acceptsHandoff = activeRelease?.acceptingHandoff
  useEffect(() => {
    setHandoff(undefined)
    if (!acceptsHandoff) return
    const active = new AbortController()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) active.abort() })
    let processing: Promise<void> | undefined
    async function recover(choice?: BrowserHandoffChoice) {
      if (processing) {
        if (!choice) return
        await processing
      }
      const { token, user } = account.getSnapshot()
      if (active.signal.aborted || !token || !user || !navigator.onLine) return
      const task = reconcile(token, String(user.id), choice)
      processing = task
      try { await task } finally { if (processing === task) processing = undefined }
    }
    async function reconcile(token: string, owner: string, choice?: BrowserHandoffChoice) {
      try {
        const { handoffLegacyBrowserOutbox, transferredDraft } = await import('./legacyBrowserOutbox')
        const state = await handoffLegacyBrowserOutbox(owner, token, active.signal, choice)
        if (!active.signal.aborted) {
          setHandoff(state)
          const draft = /^#sessions\/(codex|claude-code|dsh)\/new\/([\w-]+)$/.exec(window.location.hash)
          const sessionId = draft && transferredDraft(owner, draft[1], draft[2])
          if (sessionId) {
            const hash = `#sessions/${draft[1]}/${sessionId}`
            services.navigation.replace(compatibilityHref({ path: route.path, query: route.query, hash }))
          }
        }
      } catch {
        if (!active.signal.aborted) setHandoff({ waiting: 0, blocked: 0, review: [], unowned: 0, storageUnavailable: true })
      }
    }
    const autoRecover = () => { void recover() }
    recoverHandoff.current = recover
    autoRecover()
    const poll = window.setInterval(autoRecover, 5000)
    window.addEventListener('online', autoRecover)
    return () => {
      active.abort()
      stop()
      recoverHandoff.current = undefined
      window.removeEventListener('online', autoRecover)
      window.clearInterval(poll)
    }
  }, [account, acceptsHandoff, generation, activeRelease?.revision, route.path, route.query, services.navigation])

  if (!activeRelease) return <p role="status">{releaseError === generation ? '灵网暂时无法连接，正在重试' : '正在连接灵网'}</p>
  const { mode, revision } = activeRelease
  const sessionStatus = sessionCheck?.generation === generation && sessionCheck.path === target &&
    (sessionCheck.key === sessionCheckKey || sessionCheck.status === 'available') ? sessionCheck.status : undefined
  if (sessionCheckKey && (!sessionStatus || sessionStatus === 'retrying')) {
    return <p role="status">{sessionStatus === 'retrying' ? '灵网暂时无法连接，正在重试' : '正在连接灵网'}</p>
  }
  const sessionAvailable = sessionStatus === 'available'
  const useLingnet2 = mode !== 'off' && !isLegacyDraft && (secondary || (mode === 'primary' && !forceLegacy && (!target || sessionAvailable) &&
    (!route.hash || collectionRoute || /^#sessions(?:\/|$)/.test(route.hash))))
  const currentHash = embeddedRoute?.source === route.fullPath ? embeddedRoute.hash : route.hash
  const returnHash = lastSession?.generation === generation ? lastSession.hash : undefined
  const collectionActive = currentHash === '#collection' || currentHash === '#feedback'
  const sessionHash = /^#sessions(?:\/|$)/.test(currentHash) ? currentHash : returnHash || '#sessions'
  const legacyHref = '/cluster/lingnet?lingnet=legacy' + currentHash
  const reviewCount = handoff ? handoff.review.length + handoff.unowned : 0
  async function continueDelivery(choice: BrowserHandoffChoice) {
    if (sending || !recoverHandoff.current) return
    setSending(choice.id)
    try { await recoverHandoff.current(choice) } finally { setSending(undefined) }
  }
  if (secondary && mode === 'off') return <p>灵网二代未启用。<a href={legacyHref}>打开灵网</a></p>
  return <div style={{ display: 'flex', flexDirection: 'column', flex: 1, height: '100%', minHeight: 0 }}>
    {useLingnet2 && <header className="lingnet-route-header">
      <nav aria-label="灵网主导航">
        {lingnetGroups.map((group, index) => <React.Fragment key={group[0].key}>
          {index > 0 && <span className="lingnet-route-separator" aria-hidden="true" />}
          {group.map(({ key, label, hint }) => {
            const active = key === (currentHash === '#node' && secondary ? 'node' : collectionActive ? 'collection' : 'sessions')
            const href = compatibilityHref({ path: key === 'sessions' || key === 'collection' || (key === 'node' && secondary) ? route.path : '/cluster/lingnet',
              query: route.query, hash: key === 'sessions' ? sessionHash : `#${key}` })
            return <a href={href} key={key} title={hint} aria-current={active ? 'page' : undefined}
              onClick={event => {
                if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
                event.preventDefault()
                if (active) return
                if (key !== 'sessions') setLastSession({ generation, hash: sessionHash })
                services.navigation.push(href)
              }}>{label}</a>
          })}
        </React.Fragment>)}
      </nav>
      {acceptsHandoff && handoff && (handoff.waiting > 0 || reviewCount > 0 || handoff.storageUnavailable) && <details className="lingnet-handoff">
        <summary>{reviewCount ? `${reviewCount} 条待核对` : handoff.storageUnavailable ? '待发记录不可读' : `${handoff.waiting} 条接续中`}</summary>
        <div className="lingnet-handoff-details">
          {handoff.waiting > 0 && <p role="status">正在接续 {handoff.waiting} 条待发消息。</p>}
          {handoff.storageUnavailable && <p role="status">此浏览器无法读取旧版待发记录。</p>}
          {reviewCount > 0 && <p role="status">{reviewCount} 条旧版待发消息待核对，原待发记录仍在此浏览器。</p>}
          {handoff.blocked > 0 && <p>{handoff.blocked} 条消息等待同一会话的前一条处理。</p>}
          {handoff.unowned > 0 && <p>{handoff.unowned} 条消息缺少原账号记录。</p>}
          {handoff.review.map(row => <section className="lingnet-handoff-message" key={row.id}>
            <strong>{reviewReason[row.reason]}</strong>
            {row.text && <p className="lingnet-handoff-text">{row.text}</p>}
            {!!row.files.length && <p className="lingnet-handoff-files">{row.files.join('、')}</p>}
            {row.choice && <button type="button" disabled={!!sending} onClick={() => row.choice && void continueDelivery(row.choice)}>
              {sending === row.id ? '正在核对并接续…' : row.choice.permission === 'read-only' ? '使用只读权限接续' : '使用运行器默认权限接续'}
            </button>}
            {row.session && <a href={'/cluster/lingnet?lingnet=legacy#sessions/' + row.session}>查看旧版会话</a>}
          </section>)}
        </div>
      </details>}
      <a href={legacyHref}>旧版会话</a>
    </header>}
    <Suspense fallback={<p role="status">正在加载灵网</p>}>
      {useLingnet2 ? <Lingnet2 key={route.hash} {...services} production connectionRevision={revision}
        collectionReturnHash={returnHash} onSessionRoute={hash => setEmbeddedRoute({ source: route.fullPath, hash })} />
        : <LegacyLingnet {...services} sessionReturnHash={mode === 'primary' && !forceLegacy && lastSession && lastSession.generation === generation
          ? lastSession.hash : undefined} />}
    </Suspense>
  </div>
}
