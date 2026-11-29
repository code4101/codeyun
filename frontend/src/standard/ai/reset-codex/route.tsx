import React, { lazy, Suspense, useState, useSyncExternalStore } from 'react'
import { fetchCodexSetupStatus, switchCodexSetup, type CodexSetupStatus } from '@/api/codexSetup'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { formatClock, QuotaPanels } from './QuotaPanels'
import { useQuotaSnapshots } from './useQuotaSnapshots'
import './quota.css'

const LegacyQuotaView = lazy(() => import('./LegacyQuotaView'))

const fallbackProviders = [
  { id: 'openai', label: 'OpenAI' }, { id: 'deepseek', label: 'DeepSeek' },
]
const quotaSection: Record<string, string> = {
  openai: 'quota-codex', opencode: 'quota-opencode', deepseek: 'quota-deepseek',
}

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
  const setup = useCatalogResource(fetchCodexSetupStatus)
  const [applied, setApplied] = useState<CodexSetupStatus | null>(null)
  const [chosen, setChosen] = useState<string | null>(null)
  const action = useCatalogAction()
  const { snapshots, refreshing, refresh } = useQuotaSnapshots()
  const status = applied ?? setup.data
  const providers = status?.providers?.length ? status.providers : fallbackProviders
  const provider = chosen ?? status?.provider ?? providers[0].id
  const reapply = provider === status?.provider
  const quotaTimes = [snapshots.codex?.value?.observed_at, snapshots.openai?.value?.observed_at,
    snapshots.opencode?.value?.observed_at, snapshots.deepseek?.value?.observed_at]
  const latest = Math.max(...quotaTimes.map(value => Date.parse(value ?? '')).filter(Number.isFinite))

  function selectProvider(value: string) {
    setChosen(value)
    if (quotaSection[value]) document.getElementById(quotaSection[value])?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  function applyProvider() {
    if (!status || action.busy) return
    const name = providers.find(item => item.id === provider)?.label ?? provider
    const prompt = reapply ? `重新应用「${name}」？会重新写入本机配置并重启 Codex。`
      : `切换到「${name}」？会自动关闭并重新打开 Codex，模型在 Codex 内切换。`
    if (!window.confirm(prompt)) return
    void action.run(async signal => {
      const result = await switchCodexSetup(provider, undefined, undefined, signal)
      if (!result.ok) throw new Error(result.message || '切换失败')
      if (!signal.aborted) {
        setApplied(result.status)
        setChosen(null)
      }
      const notice = result.notice?.replace(/^已还原为 OpenAI 默认配置：/, '')
      return [result.message, notice].filter(Boolean).join(' · ')
    })
  }

  return <main className="codex-quota-page">
    <div className="codex-quota-page-head">
      <h1>本机 AI 模型与额度</h1>
      {action.busy && <span role="status" className="codex-quota-busy">切换中…</span>}
    </div>
    <div className="codex-quota-actions codex-quota-picker">
      <button className="codex-quota-apply" type="button" disabled={!status || action.busy} onClick={applyProvider}>
        {reapply ? '重新应用当前供应商' : '切换 Codex 模型供应商'}
      </button>
      <select aria-label="模型供应商" value={provider} disabled={action.busy}
        onChange={event => selectProvider(event.currentTarget.value)}>
        {providers.map(item => <option value={item.id} key={item.id}>{item.label}</option>)}
      </select>
      {provider === 'deepseek' && <a href="https://api-docs.deepseek.com/zh-cn/quick_start/agent_integrations/codex"
        className="codex-quota-help" target="_blank" rel="noopener noreferrer" aria-label="DeepSeek 配置文档"
        title="查看 DeepSeek 官方文档">?</a>}
    </div>
    {setup.error && <p role="alert">{setup.error}{' '}<button type="button" onClick={setup.retry}>重试</button></p>}
    {action.error && <p role="alert">{action.error}</p>}
    {action.notice && <p role="status">{action.notice}</p>}
    <div className="codex-quota-actions codex-quota-observed">
      <button className="codex-quota-refresh" type="button" disabled={refreshing} onClick={refresh}>{refreshing ? '采集中…' : '刷新'}</button>
      <small>{Number.isFinite(latest) ? `最近采集 ${formatClock(new Date(latest).toISOString())}` : '尚未采集'}
        {' · 常规额度每个整点采集，OriginCoder 每天采集'}</small>
    </div>
    {provider === 'opencode' && status && !status.opencode_proxy_running &&
      <p className="codex-quota-hint">OpenCode 代理未运行，请先在「集群 / 运行」里启动 opencode-proxy 服务。</p>}
    <QuotaPanels snapshots={snapshots} now={Date.now()} />
  </main>
}
