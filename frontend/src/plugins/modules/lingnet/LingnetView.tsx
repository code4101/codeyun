import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { lingnetCanonicalLocation, lingnetRouteFromHash } from './route.ts'

type PreviewBridge = { update: (token: string | null) => Promise<void>; dispose: () => Promise<void> }
type PreviewModule = {
  createHostPreview: (publish: (src: string, message: string) => void, hash: string) => PreviewBridge
}

async function loadBridge(suffix: string): Promise<PreviewModule> {
  const bridge = await import(/* @vite-ignore */ `/lingnet/host-preview.js${suffix}`)
  if (typeof bridge.createHostPreview !== 'function') throw new Error('灵网连接模块暂不可用')
  return bridge as PreviewModule
}

/** The LingNet workspace is its own native app; the host only carries identity and routes. */
export default function LingnetView({ account, route, navigation }: ReactRouteServices) {
  const iframe = useRef<HTMLIFrameElement>(null)
  const requestedHash = lingnetRouteFromHash(route.hash)
  // A conversation id in the host address is only an entry command. Keep it locally
  // until the frame confirms the route, then remove it from the host address.
  const [entryHash, setEntryHash] = useState(() => requestedHash ?? '#sessions')
  const [frame, setFrame] = useState({ src: '', hash: '', message: '' })
  const sessionHash = entryHash
  const frameRoute = useRef(sessionHash)
  frameRoute.current = sessionHash
  const latestRoute = useRef({ fullPath: route.fullPath, hash: route.hash, navigation })
  latestRoute.current = { fullPath: route.fullPath, hash: route.hash, navigation }

  useEffect(() => {
    // Clearing the host hash after the first entry leaves requestedHash empty;
    // only a new explicit deep link should replace the frame's current location.
    if (requestedHash && requestedHash !== entryHash) setEntryHash(requestedHash)
  }, [requestedHash, entryHash])

  useLayoutEffect(() => {
    const location = iframe.current?.contentWindow?.location
    const destination = new URL(frame.src + sessionHash, window.location.origin)
    try {
      if (location && location.origin === destination.origin && location.pathname === destination.pathname &&
          location.search === destination.search && location.hash !== destination.hash) location.replace(destination.href)
    } catch { /* Wait for the same-origin frame document to finish loading. */ }
  }, [frame.src, sessionHash])

  useEffect(() => {
    // The iframe navigates in-place; keep its src attribute current so a later
    // tab restore reloads the same conversation instead of the entry route.
    setFrame(previous => previous.src && previous.hash !== sessionHash ? { ...previous, hash: sessionHash } : previous)
  }, [sessionHash])

  useEffect(() => {
    const follow = (event: MessageEvent) => {
      const hash = lingnetRouteFromHash(event.data?.hash)
      if (!hash || event.origin !== window.location.origin || event.source !== iframe.current?.contentWindow ||
          event.data?.type !== 'lingnet:route') return
      const current = latestRoute.current
      if (current.hash) current.navigation.replace(lingnetCanonicalLocation(current.fullPath))
    }
    window.addEventListener('message', follow)
    return () => window.removeEventListener('message', follow)
  }, [])

  useEffect(() => {
    let stopped = false
    let bridge: PreviewBridge | undefined
    let retryTimer: number | undefined
    let retryDelay = 1000
    let attempted = false
    let token = account.getSnapshot().token
    const update = () => {
      void bridge?.update(token).then(() => {
        if (!stopped) iframe.current?.contentWindow?.postMessage({ type: 'lingnet:reconnect' }, window.location.origin)
      }).catch(() => {
        if (!stopped) setFrame({ src: '', hash: '', message: '灵网服务不可用' })
      })
    }
    const reconnect = (event: MessageEvent) => {
      if (token && event.origin === window.location.origin && iframe.current?.contentWindow === event.source &&
          event.data?.type === 'lingnet:reconnect-request') update()
    }
    window.addEventListener('message', reconnect)
    const unsubscribe = account.subscribe(() => {
      const next = account.getSnapshot().token
      if (next === token) return
      token = next
      setFrame({ src: '', hash: '', message: '' })
      update()
    })
    async function connect() {
      // The document can cache a failed module load. Retry with a fresh module URL.
      const suffix = attempted ? `?reconnect=${Date.now()}` : ''
      attempted = true
      try {
        const module = await loadBridge(suffix)
        if (stopped) return
        bridge = module.createHostPreview((src, message) => {
          if (!stopped) setFrame(previous => previous.src === src && previous.message === message ? previous :
            { src, hash: frameRoute.current, message })
        }, '')
        update()
      } catch {
        if (stopped) return
        setFrame({ src: '', hash: '', message: '灵网暂时无法连接，正在重试' })
        retryTimer = window.setTimeout(connect, retryDelay)
        retryDelay = Math.min(retryDelay * 2, 15_000)
      }
    }
    void connect()
    return () => {
      stopped = true
      window.removeEventListener('message', reconnect)
      window.clearTimeout(retryTimer)
      unsubscribe()
      void bridge?.dispose().catch(() => {})
    }
  }, [account])

  return <div style={{ display: 'flex', flex: 1, height: '100%', minHeight: 0 }}>
    {frame.src ? <iframe ref={iframe} src={frame.src + frame.hash} title="灵网"
      style={{ flex: 1, width: '100%', border: 0 }} />
      : frame.message ? <p role="alert">{frame.message}</p>
        : <p role="status">正在连接灵网</p>}
  </div>
}
