import React, { lazy, Suspense, useEffect, useState, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { lingnetGroups } from './lingnetNavigation'
import type { BrowserHandoffState } from './legacyBrowserOutbox'
import './lingnetRoute.css'

const LegacyLingnet = lazy(() => import('./route'))
const Lingnet2 = lazy(() => import('./preview'))

type ReleaseMode = 'off' | 'enabled' | 'primary'

export default function LingnetProduction(services: ReactRouteServices) {
  const [release, setRelease] = useState<{
    generation: number; mode: ReleaseMode; checkedSession: string | null; sessionAvailable: boolean; revision: string; acceptingHandoff: boolean
  }>()
  const { route, account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const [lastSession, setLastSession] = useState<{ generation: number; hash: string }>()
  const [embeddedRoute, setEmbeddedRoute] = useState<{ source: string; hash: string }>()
  const [handoff, setHandoff] = useState<BrowserHandoffState>()
  const secondary = route.path === '/cluster/lingnet2'
  const forceLegacy = new URLSearchParams(route.fullPath.split('#', 1)[0].split('?')[1]).get('lingnet') === 'legacy'
  const collectionRoute = route.hash === '#collection' || route.hash === '#feedback'
  const session = /^#sessions\/(codex|claude-code|dsh)\/([a-zA-Z0-9_.-]+)$/.exec(route.hash)
  const isLegacyDraft = /^#sessions\/(codex|claude-code|dsh)\/new\/[\w-]+$/.test(route.hash)
  const sessionPath = session ? `/api/lingnet2/api/sessions/${session[1]}/${encodeURIComponent(session[2])}` : null
  const target = forceLegacy || secondary ? null : sessionPath

  useEffect(() => {
    const controller = new AbortController()
    let checked: { mode: ReleaseMode; revision: string; acceptingHandoff: boolean } | undefined
    let checking = false
    async function checkRelease() {
      if (checking || controller.signal.aborted) return
      checking = true
      try {
        const response = await fetch('/api/lingnet-host/release', { cache: 'no-store', signal: controller.signal })
        if (!response.ok) throw new Error('暂时无法确认灵网入口')
        const data = await response.json()
        const mode = data?.mode === 'primary' ? 'primary' : data?.mode === 'enabled' ? 'enabled' : 'off'
        const revision = typeof data?.revision === 'string' ? data.revision : ''
        const acceptingHandoff = mode === 'primary' && !!revision && data?.acceptingHandoff === true
        if (checked?.mode === mode && checked.revision === revision && checked.acceptingHandoff === acceptingHandoff) return
        const checkedSession = mode === 'primary' ? target : null
        let available = false
        const token = account.getSnapshot().token
        if (checkedSession && token) {
          const result = await fetch(checkedSession, { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store',
            signal: controller.signal })
          void result.body?.cancel()
          if (result.status >= 500) throw new Error('灵网会话暂不可用')
          available = result.ok
        }
        if (!controller.signal.aborted) {
          checked = { mode, revision, acceptingHandoff }
          setRelease({ generation, mode, checkedSession, sessionAvailable: available, revision, acceptingHandoff })
        }
      } catch {
        if (!controller.signal.aborted && !checked) setRelease({
          generation, mode: 'off', checkedSession: null, sessionAvailable: false, revision: '', acceptingHandoff: false,
        })
      } finally {
        checking = false
      }
    }
    const checkVisible = () => { if (!document.hidden) void checkRelease() }
    void checkRelease()
    const poll = window.setInterval(checkVisible, 5000)
    document.addEventListener('visibilitychange', checkVisible)
    return () => {
      controller.abort()
      window.clearInterval(poll)
      document.removeEventListener('visibilitychange', checkVisible)
    }
  }, [account, forceLegacy, generation, route.hash, secondary, target])

  const acceptsHandoff = release?.generation === generation && release.acceptingHandoff
  useEffect(() => {
    setHandoff(undefined)
    if (!acceptsHandoff) return
    const active = new AbortController()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) active.abort() })
    let processing = false
    async function recover() {
      const { token, user } = account.getSnapshot()
      if (active.signal.aborted || processing || !token || !user || !navigator.onLine) return
      processing = true
      try {
        const { handoffLegacyBrowserOutbox, transferredDraft } = await import('./legacyBrowserOutbox')
        const state = await handoffLegacyBrowserOutbox(String(user.id), token, active.signal)
        if (!active.signal.aborted) {
          setHandoff(state)
          const draft = /^#sessions\/(codex|claude-code|dsh)\/new\/([\w-]+)$/.exec(window.location.hash)
          const sessionId = draft && transferredDraft(String(user.id), draft[1], draft[2])
          if (sessionId) {
            const hash = `#sessions/${draft[1]}/${sessionId}`
            services.navigation.replace(compatibilityHref({ path: route.path, query: route.query, hash }))
          }
        }
      } catch {
        // Keep the original queue available when browser storage is inaccessible.
        if (!active.signal.aborted) setHandoff({ waiting: 0, review: 1 })
      } finally { processing = false }
    }
    void recover()
    const poll = window.setInterval(() => void recover(), 5000)
    window.addEventListener('online', recover)
    return () => {
      active.abort()
      stop()
      window.removeEventListener('online', recover)
      window.clearInterval(poll)
    }
  }, [account, acceptsHandoff, generation, release?.revision, route.path, route.query, services.navigation])

  if (!release || release.generation !== generation) return <p role="status">正在连接灵网</p>
  const { mode, checkedSession, sessionAvailable } = release
  if (mode === 'primary' && target && target !== checkedSession) return <p role="status">正在连接灵网</p>
  const useLingnet2 = mode !== 'off' && !isLegacyDraft && (secondary || (mode === 'primary' && !forceLegacy && (!target || sessionAvailable) &&
    (!route.hash || collectionRoute || /^#sessions(?:\/|$)/.test(route.hash))))
  const currentHash = embeddedRoute?.source === route.fullPath ? embeddedRoute.hash : route.hash
  const returnHash = lastSession?.generation === generation ? lastSession.hash : undefined
  const collectionActive = currentHash === '#collection' || currentHash === '#feedback'
  const sessionHash = /^#sessions(?:\/|$)/.test(currentHash) ? currentHash : returnHash || '#sessions'
  const legacyHref = '/cluster/lingnet?lingnet=legacy' + currentHash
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
      {acceptsHandoff && handoff && (handoff.waiting > 0 || handoff.review > 0) && <details className="lingnet-handoff">
        <summary>{handoff.review ? `${handoff.review} 条待核对` : `${handoff.waiting} 条接续中`}</summary>
        <div className="lingnet-handoff-details">
          {handoff.waiting > 0 && <p role="status">正在接续 {handoff.waiting} 条待发消息。</p>}
          {handoff.review > 0 && <p role="status">{handoff.review} 条旧版待发消息待核对，原件仍保存在此浏览器。</p>}
          {handoff.review > 0 && <a href={'/cluster/lingnet?lingnet=legacy#sessions' +
            (handoff.review === 1 && handoff.reviewSessions?.length === 1 ? `/${handoff.reviewSessions[0]}` : '')}>查看旧版会话</a>}
        </div>
      </details>}
      <a href={legacyHref}>旧版会话</a>
    </header>}
    <Suspense fallback={<p role="status">正在加载灵网</p>}>
      {useLingnet2 ? <Lingnet2 key={route.hash} {...services} production connectionRevision={release.revision}
        collectionReturnHash={returnHash} onSessionRoute={hash => setEmbeddedRoute({ source: route.fullPath, hash })} />
        : <LegacyLingnet {...services} sessionReturnHash={mode === 'primary' && !forceLegacy && lastSession && lastSession.generation === generation
          ? lastSession.hash : undefined} />}
    </Suspense>
  </div>
}
