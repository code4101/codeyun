import React, { useEffect, useRef, useState } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'

type PreviewBridge = { update: (token: string | null) => Promise<void>; dispose: () => Promise<void> }
type PreviewModule = {
  createHostPreview: (publish: (src: string, message: string) => void, hash: string) => PreviewBridge
}

export default function LingnetPreview({ account, route, production = false, connectionRevision = '' }:
  ReactRouteServices & { production?: boolean; connectionRevision?: string }) {
  const refreshConnection = useRef<() => void>(undefined)
  const iframe = useRef<HTMLIFrameElement>(null)
  const [frame, setFrame] = useState({ src: '', message: '' })
  const title = production ? '灵网二代' : '灵网二代隔离预演'
  const sessionHash = route.hash.startsWith('#sessions/') ? route.hash : ''
  useEffect(() => {
    let stopped = false
    let bridge: PreviewBridge | undefined
    let token = account.getSnapshot().token
    const update = (reconnect = false) => {
      void bridge?.update(token).then(() => {
        if (!stopped && reconnect) iframe.current?.contentWindow?.postMessage({ type: 'lingnet2:reconnect' }, window.location.origin)
      }).catch(() => {
        if (!stopped) setFrame({ src: '', message: `${title}服务不可用` })
      })
    }
    refreshConnection.current = () => update(true)
    const unsubscribe = account.subscribe(() => {
      const next = account.getSnapshot().token
      if (next === token) return
      token = next
      setFrame({ src: '', message: '' })
      update()
    })
    const moduleUrl = production ? '/api/lingnet2/host-preview.js' : '/cluster/lingnet-preview/host-preview.js'
    void import(/* @vite-ignore */ moduleUrl).then((module: PreviewModule) => {
      if (stopped) return
      bridge = module.createHostPreview((src, message) => { if (!stopped) setFrame({ src, message }) }, '')
      update()
    }).catch(() => { if (!stopped) setFrame({ src: '', message: `${title}服务不可用` }) })
    return () => { stopped = true; refreshConnection.current = undefined; unsubscribe(); void bridge?.dispose().catch(() => {}) }
  }, [account, production, title])
  useEffect(() => { refreshConnection.current?.() }, [connectionRevision])
  useEffect(() => {
    if (!production) return
    const currentPath = window.location.pathname
    const followFrame = (event: MessageEvent) => {
      if (event.origin !== window.location.origin || event.source !== iframe.current?.contentWindow ||
          window.location.pathname !== currentPath || event.data?.type !== 'lingnet2:route') return
      const hash = event.data.hash
      if (typeof hash !== 'string' || !/^#sessions(?:\/(?:codex|claude-code|dsh)\/[\w.-]+)?$/.test(hash)) return
      if (window.location.hash !== hash) {
        window.history.replaceState(window.history.state, '', window.location.pathname + window.location.search + hash)
      }
    }
    window.addEventListener('message', followFrame)
    return () => window.removeEventListener('message', followFrame)
  }, [production])

  return <div style={{ display: 'flex', flex: 1, height: '100%', minHeight: 0 }}>
    {frame.src ? <iframe ref={iframe} src={frame.src + sessionHash} title={title} style={{ flex: 1, width: '100%', border: 0 }} />
      : frame.message ? <p role="alert">{frame.message}</p>
        : <p role="status">正在连接{title}</p>}
  </div>
}
