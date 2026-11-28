import React, { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { AccessDialog } from '@/features/access/components/AccessDialog'
import type { ReactRouteLocation, ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { lingnetGroups, lingnetTabFromHash } from './lingnetNavigation'
import type { BrowserHandoffChoice, BrowserHandoffReview, BrowserHandoffState } from './legacyBrowserOutbox'
import './lingnetRoute.css'

const LegacyLingnet = lazy(() => import('./route'))
const Lingnet2 = lazy(() => import('./preview'))

type ReleaseMode = 'off' | 'enabled' | 'primary'
type SessionStatus = 'available' | 'unavailable' | 'retrying'
const connectionTimeout = 12_000
type RetainedRoute = { generation: number; route: ReactRouteLocation; returnHash?: string }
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
    generation: number; mode: ReleaseMode; revision: string; acceptingHandoff: boolean; nativeNodeTransport: boolean
  }>()
  const [releaseError, setReleaseError] = useState<number>()
  const [sessionCheck, setSessionCheck] = useState<{ key: string; path: string; generation: number; status: SessionStatus }>()
  const { route, account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const [lastSession, setLastSession] = useState<{ generation: number; hash: string }>()
  const [embeddedRoute, setEmbeddedRoute] = useState<{ source: string; hash: string }>()
  const [headerActions, setHeaderActions] = useState<HTMLDivElement | null>(null)
  const nativeRoute = useRef<RetainedRoute>(undefined)
  const hostRoute = useRef<RetainedRoute>(undefined)
  const [handoff, setHandoff] = useState<BrowserHandoffState>()
  const [sending, setSending] = useState<string>()
  const [confirming, setConfirming] = useState<{ generation: number; choice: BrowserHandoffChoice }>()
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
        const nativeNodeTransport = mode === 'primary' && data?.nativeNodeTransport === true
        if (!controller.signal.aborted) {
          setReleaseError(undefined)
          setRelease(previous => previous?.generation === generation && previous.mode === mode &&
            previous.revision === revision && previous.acceptingHandoff === acceptingHandoff &&
            previous.nativeNodeTransport === nativeNodeTransport ? previous :
            { generation, mode, revision, acceptingHandoff, nativeNodeTransport })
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

  const mode = activeRelease?.mode
  const nativeDevice = secondary || !!activeRelease?.nativeNodeTransport
  const sessionStatus = sessionCheck?.generation === generation && sessionCheck.path === target &&
    (sessionCheck.key === sessionCheckKey || sessionCheck.status === 'available') ? sessionCheck.status : undefined
  const waitingForSession = !!sessionCheckKey && (!sessionStatus || sessionStatus === 'retrying')
  const sessionAvailable = sessionStatus === 'available'
  const hosted = !!mode && mode !== 'off' && !forceLegacy && (secondary || mode === 'primary')
  const requestedTab = lingnetTabFromHash(route.hash)
  const hostTab = hosted && (requestedTab === 'skills' || requestedTab === 'memory' || requestedTab === 'combos' ||
    requestedTab === 'node' && !nativeDevice) ? requestedTab : undefined
  const useLingnet2 = hosted && !hostTab && !isLegacyDraft && (secondary || (!target || sessionAvailable) &&
    (!route.hash || collectionRoute || (nativeDevice && route.hash === '#node') || /^#sessions(?:\/|$)/.test(route.hash)))
  const showHeader = useLingnet2 || !!hostTab
  const currentHash = embeddedRoute?.source === route.fullPath ? embeddedRoute.hash : route.hash
  const returnHash = lastSession?.generation === generation ? lastSession.hash : undefined
  const onSession = /^#sessions(?:\/|$)/.test(currentHash)
  const sessionHash = onSession ? currentHash : returnHash || '#sessions'
  const activeTab = hostTab ?? (currentHash === '#node' ? 'node' : lingnetTabFromHash(currentHash) === 'collection' ? 'collection' : 'sessions')
  const inScope = (saved: RetainedRoute | undefined) => saved?.generation === generation && saved.route.path === route.path ? saved : undefined
  const keptNative = inScope(nativeRoute.current)
  const keepNative = hosted && (!!hostTab || waitingForSession && route.hash === returnHash)
  const preview = useLingnet2 ? { route, returnHash } : keepNative ? keptNative : undefined
  const panel = hostTab ? route : hosted ? inScope(hostRoute.current)?.route : undefined
  useLayoutEffect(() => {
    if (useLingnet2) {
      nativeRoute.current = { generation, route, returnHash }
      if (onSession && returnHash !== sessionHash) setLastSession({ generation, hash: sessionHash })
    }
    if (hostTab) hostRoute.current = { generation, route }
    if (!hosted) { nativeRoute.current = undefined; hostRoute.current = undefined }
  }, [generation, hosted, hostTab, onSession, returnHash, route, sessionHash, useLingnet2])
  const legacyHref = '/cluster/lingnet?lingnet=legacy' + currentHash
  const reviewCount = handoff ? handoff.review.length + handoff.unowned : 0
  const retry = confirming?.generation === generation && handoff?.review.some(row =>
    row.choice?.id === confirming.choice.id && row.choice.snapshot === confirming.choice.snapshot &&
    row.choice.permission === confirming.choice.permission && row.choice.review === 'retry') ? confirming.choice : undefined
  async function continueDelivery(choice: BrowserHandoffChoice) {
    if (sending || !recoverHandoff.current) return
    setSending(choice.id)
    try { await recoverHandoff.current(choice) } finally { setSending(undefined) }
  }
  if (!activeRelease) return <p role="status">{releaseError === generation ? '灵网暂时无法连接，正在重试' : '正在连接灵网'}</p>
  if (secondary && mode === 'off') return <p>灵网二代未启用。<a href={legacyHref}>打开灵网</a></p>
  return <div className="lingnet-route-surface">
    {showHeader && <header className="lingnet-route-header">
      <nav aria-label="灵网主导航">
        {lingnetGroups.map((group, index) => <React.Fragment key={group[0].key}>
          {index > 0 && <span className="lingnet-route-separator" aria-hidden="true" />}
          {group.map(({ key, label, hint }) => {
            const active = key === activeTab
            const href = compatibilityHref({ path: route.path,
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
      <div ref={setHeaderActions} className="lingnet-route-actions" />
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
            {row.session && <a href={'/cluster/lingnet#sessions/' + row.session} onClick={event => {
              if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
              event.preventDefault()
              event.currentTarget.closest('details')?.removeAttribute('open')
              services.navigation.push('/cluster/lingnet#sessions/' + row.session)
            }}>打开原会话</a>}
            {row.choice && <button type="button" disabled={!!sending} onClick={() => {
              if (!row.choice) return
              if (row.choice.review === 'retry') setConfirming({ generation, choice: row.choice })
              else void continueDelivery(row.choice)
            }}>
              {sending === row.id ? '正在处理…' : row.choice.review === 'retry' ? '核对投递结果'
                : row.choice.permission === 'read-only' ? '使用只读权限接续' : '使用运行器默认权限接续'}
            </button>}
          </section>)}
        </div>
      </details>}
      <a href={legacyHref}>旧版会话</a>
    </header>}
    {showHeader && acceptsHandoff && retry && <AccessDialog title="核对旧消息投递结果" closeLabel="关闭确认窗口"
      onClose={() => setConfirming(undefined)} actions={<>
        <button type="button" autoFocus onClick={() => setConfirming(undefined)}>取消</button>
        <button type="button" onClick={() => {
          setConfirming(undefined)
          void continueDelivery({ ...retry, review: 'delivered' })
        }}>确认已发出，移除记录</button>
        <button type="button" className="access-dialog-primary" onClick={() => {
          setConfirming(undefined)
          void continueDelivery(retry)
        }}>确认未发出，重试</button>
      </>}>
      <p>请先查看原会话记录。已发出可移除此浏览器的待发记录，未发出可在二代重试。</p>
      {retry.permission && <p>重试使用{retry.permission === 'read-only' ? '只读权限' : '运行器默认权限'}。</p>}
    </AccessDialog>}
    <div className="lingnet-route-surface lingnet-route-content">
      {waitingForSession && <p role="status">{sessionStatus === 'retrying' ? '灵网暂时无法连接，正在重试' : '正在连接灵网'}</p>}
      {preview && <div className="lingnet-route-surface lingnet-route-slot" inert={!useLingnet2}>
        <Suspense fallback={<p role="status">正在加载灵网</p>}>
          <Lingnet2 key={generation} {...services} route={preview.route} production active={useLingnet2}
            connectionRevision={activeRelease.revision} collectionReturnHash={preview.returnHash} onSessionRoute={hash => {
              setEmbeddedRoute({ source: preview.route.fullPath, hash })
              setLastSession({ generation, hash })
              if (useLingnet2 && route.hash !== hash) {
                const href = compatibilityHref({ path: route.path, query: route.query, hash })
                if (services.navigation.replaceCurrent) services.navigation.replaceCurrent(route.fullPath, href)
                else services.navigation.replace(href)
              }
            }} />
        </Suspense>
      </div>}
      {panel && <div className="lingnet-route-surface lingnet-route-slot" inert={!hostTab}>
        <Suspense fallback={<p role="status">正在加载灵网</p>}>
          <LegacyLingnet {...services} route={panel} hostedPanel={{ visible: !!hostTab, actions: headerActions }} />
        </Suspense>
      </div>}
      {!showHeader && !waitingForSession && <Suspense fallback={<p role="status">正在加载灵网</p>}>
        <LegacyLingnet {...services} sessionReturnHash={hosted ? returnHash : undefined} />
      </Suspense>}
    </div>
  </div>
}
