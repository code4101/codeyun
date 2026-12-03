import React, { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import type { ResourceSession } from './LingnetHostedResources'

const HostedResources = lazy(() => import('./LingnetHostedResources'))

type PreviewBridge = { update: (token: string | null) => Promise<void>; dispose: () => Promise<void> }
type PreviewModule = {
  createHostPreview: (publish: (src: string, message: string) => void, hash: string) => PreviewBridge
}

export default function LingnetPreview({ account, route, production = false, active = true, connectionRevision = '', collectionReturnHash, onSessionRoute }:
  ReactRouteServices & { production?: boolean; active?: boolean; connectionRevision?: string; collectionReturnHash?: string; onSessionRoute?(hash: string): void }) {
  const refreshConnection = useRef<() => void>(undefined)
  const iframe = useRef<HTMLIFrameElement>(null)
  const [frame, setFrame] = useState({ src: '', hash: '', message: '' })
  const [resources, setResources] = useState<ResourceSession>()
  const title = production ? '灵网二代' : '灵网二代隔离预演'
  const collection = route.hash === '#collection' || route.hash === '#feedback'
  const returnSession = collectionReturnHash?.startsWith('#sessions/') && !collectionReturnHash.includes('/draft/')
    ? collectionReturnHash.slice('#sessions'.length) : ''
  const sessionHash = collection ? '#collection' + returnSession : route.hash === '#node' ? '#node' + returnSession
    : route.hash.startsWith('#sessions/') ? route.hash : production ? '#sessions' : ''
  const frameRoute = useRef(sessionHash)
  frameRoute.current = sessionHash
  function followParentRoute() {
    if (!active || !production || !frame.src) return
    const location = iframe.current?.contentWindow?.location
    const destination = new URL(frame.src + sessionHash, window.location.origin)
    try {
      if (location && location.origin === destination.origin && location.pathname === destination.pathname &&
          location.search === destination.search && location.hash !== destination.hash) location.replace(destination.href)
    } catch { /* Wait for the same-origin frame document to finish loading. */ }
  }
  useLayoutEffect(followParentRoute, [active, frame.src, production, sessionHash])
  const routeListener = useRef(onSessionRoute)
  useEffect(() => { routeListener.current = onSessionRoute }, [onSessionRoute])
  useEffect(() => {
    let stopped = false
    let bridge: PreviewBridge | undefined
    let retryTimer: number | undefined
    let retryDelay = 1000
    let attempted = false
    let token = account.getSnapshot().token
    const generation = account.getGeneration()
    const update = (reconnect = false) => {
      void bridge?.update(token).then(() => {
        if (!stopped && reconnect) iframe.current?.contentWindow?.postMessage({ type: 'lingnet2:reconnect' }, window.location.origin)
      }).catch(() => {
        if (!stopped) setFrame({ src: '', hash: '', message: `${title}服务不可用` })
      })
    }
    refreshConnection.current = () => update(true)
    const unsubscribe = account.subscribe(() => {
      const next = account.getSnapshot().token
      if (next === token) return
      token = next
      if (generation !== account.getGeneration()) setResources(undefined)
      setFrame({ src: '', hash: '', message: '' })
      update()
    })
    const moduleUrl = production ? '/api/lingnet2/host-preview.js' : '/cluster/lingnet-preview/host-preview.js'
    async function connect() {
      // The document can cache a failed module load. Retry with a fresh module URL.
      const url = attempted ? `${moduleUrl}?reconnect=${Date.now()}` : moduleUrl
      attempted = true
      try {
        const module: PreviewModule = await import(/* @vite-ignore */ url)
        if (stopped) return
        bridge = module.createHostPreview((src, message) => {
          if (!stopped) setFrame(previous => previous.src === src && previous.message === message ? previous :
            { src, hash: frameRoute.current, message })
        }, '')
        update()
      } catch {
        if (stopped) return
        setFrame({ src: '', hash: '', message: `${title}暂时无法连接，正在重试` })
        retryTimer = window.setTimeout(connect, retryDelay)
        retryDelay = Math.min(retryDelay * 2, 15_000)
      }
    }
    void connect()
    return () => {
      stopped = true
      window.clearTimeout(retryTimer)
      refreshConnection.current = undefined
      unsubscribe()
      void bridge?.dispose().catch(() => {})
    }
  }, [account, production, title])
  useEffect(() => { refreshConnection.current?.() }, [connectionRevision])
  useEffect(() => {
    if (!production) return
    const currentPath = window.location.pathname
    const followFrame = (event: MessageEvent) => {
      if (event.origin !== window.location.origin || event.source !== iframe.current?.contentWindow ||
          window.location.pathname !== currentPath) return
      if (event.data?.type === 'lingnet2:reconnect-request') {
        refreshConnection.current?.()
        return
      }
      if (event.data?.type === 'lingnet2:session-resources') {
        if (!active) return
        const { ai, id } = event.data
        if (!account.getSnapshot().user?.is_superuser || (ai !== 'codex' && ai !== 'claude-code') ||
            typeof id !== 'string' || !/^[\w.-]{1,200}$/.test(id) || id === '.' || id === '..') return
        setResources(previous => previous ?? { ai, id })
        return
      }
      if (event.data?.type !== 'lingnet2:route') return
      const hash = event.data.hash
      if (typeof hash !== 'string' || !/^#sessions(?:\/(?:codex|claude-code|dsh)\/(?:[\w.-]+|draft\/legacy-browser-[\w-]+)|\/device\/[a-zA-Z0-9][\w.-]{0,99})?$/.test(hash)) return
      routeListener.current?.(hash)
    }
    window.addEventListener('message', followFrame)
    return () => window.removeEventListener('message', followFrame)
  }, [account, active, production])

  return <div style={{ display: 'flex', flex: 1, height: '100%', minHeight: 0 }}>
    {frame.src ? <iframe ref={iframe} src={frame.src + (production ? frame.hash : sessionHash)} title={title}
      onLoad={followParentRoute} style={{ flex: 1, width: '100%', border: 0 }} />
      : frame.message ? <p role="alert">{frame.message}</p>
        : <p role="status">正在连接{title}</p>}
    {active && resources && <Suspense fallback={<p role="status">正在打开工程资源…</p>}>
      <HostedResources session={resources} account={account} close={() => setResources(undefined)} />
    </Suspense>}
  </div>
}
