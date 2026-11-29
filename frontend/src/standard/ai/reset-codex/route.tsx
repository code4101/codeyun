import React, { lazy, Suspense, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { formatClock, QuotaPanels } from './QuotaPanels'
import { useQuotaSnapshots } from './useQuotaSnapshots'
import './quota.css'

const LegacyQuotaView = lazy(() => import('./LegacyQuotaView'))

export default function ResetCodex({ account, route, navigation }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  if (!session.token || !session.user?.is_superuser) return null
  const legacy = route.query.quotaView === 'vue'
  const next = new URL(route.fullPath, window.location.origin)
  if (legacy) next.searchParams.delete('quotaView')
  else next.searchParams.set('quotaView', 'vue')
  const destination = next.pathname + next.search + next.hash

  return <>
    <div className="codex-quota-version">
      <a href={navigation.resolve(destination)} onClick={event => {
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
        event.preventDefault()
        navigation.push(destination)
      }}>{legacy ? '切换到新版 React' : '切换到旧版 Vue'}</a>
    </div>
    {legacy ? <Suspense fallback={<p role="status">正在加载旧版…</p>}>
      <LegacyQuotaView key={account.getGeneration()} />
    </Suspense> : <QuotaWorkspace key={account.getGeneration()} />}
  </>
}

function QuotaWorkspace() {
  const { snapshots, refreshing, refresh } = useQuotaSnapshots()
  const quotaTimes = [snapshots.codex?.value?.observed_at, snapshots.openai?.value?.observed_at,
    snapshots.opencode?.value?.observed_at, snapshots.deepseek?.value?.observed_at]
  const latest = Math.max(...quotaTimes.map(value => Date.parse(value ?? '')).filter(Number.isFinite))

  return <main className="codex-quota-page">
    <div className="codex-quota-page-head">
      <h1>本机 AI 模型与额度</h1>
    </div>
    <div className="codex-quota-actions codex-quota-observed">
      <button className="codex-quota-refresh" type="button" disabled={refreshing} onClick={refresh}>{refreshing ? '采集中…' : '刷新'}</button>
      <small>{Number.isFinite(latest) ? `最近采集 ${formatClock(new Date(latest).toISOString())}` : '尚未采集'}
        {' · 常规额度每个整点采集，OriginCoder 每天采集'}</small>
    </div>
    <QuotaPanels snapshots={snapshots} now={Date.now()} />
  </main>
}
