import React, { useEffect, useRef, useState } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'

type PreviewBridge = { update: (token: string | null) => Promise<void>; dispose: () => Promise<void> }
type PreviewModule = {
  createHostPreview: (publish: (src: string, message: string) => void, hash: string) => PreviewBridge
}

export default function LingnetPreview({ account, route }: ReactRouteServices) {
  const initialHash = useRef(route.hash)
  const [frame, setFrame] = useState({ src: '', message: '' })
  useEffect(() => {
    let stopped = false
    let bridge: PreviewBridge | undefined
    let token = account.getSnapshot().token
    const update = () => {
      void bridge?.update(token).catch(() => {
        if (!stopped) setFrame({ src: '', message: '灵网二代预演服务不可用' })
      })
    }
    const unsubscribe = account.subscribe(() => {
      const next = account.getSnapshot().token
      if (next === token) return
      token = next
      setFrame({ src: '', message: '' })
      update()
    })
    const moduleUrl = '/cluster/lingnet-preview/host-preview.js'
    void import(/* @vite-ignore */ moduleUrl).then((module: PreviewModule) => {
      if (stopped) return
      bridge = module.createHostPreview((src, message) => { if (!stopped) setFrame({ src, message }) }, initialHash.current)
      update()
    }).catch(() => { if (!stopped) setFrame({ src: '', message: '灵网二代预演服务不可用' }) })
    return () => { stopped = true; unsubscribe(); void bridge?.dispose().catch(() => {}) }
  }, [account])

  return <div style={{ display: 'flex', flex: 1, height: '100%', minHeight: 0 }}>
    {frame.src ? <iframe src={frame.src} title="灵网二代隔离预演" style={{ flex: 1, width: '100%', border: 0 }} />
      : frame.message ? <p role="alert">{frame.message}</p>
        : <p role="status">正在连接灵网二代隔离预演</p>}
  </div>
}
