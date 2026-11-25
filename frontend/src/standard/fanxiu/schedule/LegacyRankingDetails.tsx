import React, { useEffect, useRef, useState } from 'react'
import type { Component } from 'vue'
import type { FanxiuExchangeActivitySnapshot } from '@/api/fanxiu/activities'
import type { ReactRouteServices } from '@/router/reactRoute'
import { rankingError } from './rankingError'

export type RankingActivityLoader = () => Promise<{ default: Component }>

/** The React panel owns selection. Individual activity details can be migrated independently. */
export function LegacyRankingDetails({ load, account, snapshot, details }: {
  load: RankingActivityLoader
  account: ReactRouteServices['account']
  snapshot: FanxiuExchangeActivitySnapshot | null
  details?: Readonly<Record<string, string>>
}) {
  const host = useRef<HTMLDivElement>(null)
  const [status, setStatus] = useState({ loading: true, error: '' })

  useEffect(() => {
    const target = host.current
    if (!target) return
    let cancelled = false
    let dispose: (() => void) | undefined
    setStatus({ loading: true, error: '' })
    void Promise.all([import('./mountRankingActivity'), load()]).then(([adapter, page]) => {
      if (cancelled) return
      dispose = adapter.mountRankingActivity(target, account, page.default, {
        ...details, initialSnapshot: snapshot ?? undefined,
      })
      setStatus({ loading: false, error: '' })
    }).catch(error => {
      if (!cancelled) setStatus({ loading: false, error: rankingError(error, '加载活动详情失败') })
    })
    return () => {
      cancelled = true
      dispose?.()
    }
  }, [load, account, snapshot, details])

  return <div aria-busy={status.loading}>
    {status.loading && <p role="status">正在加载活动详情…</p>}
    {status.error && <p role="alert">{status.error}</p>}
    <div ref={host} />
  </div>
}
