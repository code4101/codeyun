import React, { useState, useSyncExternalStore } from 'react'
import { fetchCodexSetupStatus, switchCodexSetup, type CodexSetupStatus } from '@/api/codexSetup'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { formatClock, QuotaPanels } from './QuotaPanels'
import { useQuotaSnapshots } from './useQuotaSnapshots'
import './quota.css'

const fallbackProviders = [
  { id: 'openai', label: 'OpenAI' }, { id: 'deepseek', label: 'DeepSeek' },
]
const quotaSection: Record<string, string> = {
  openai: 'quota-codex', opencode: 'quota-opencode', deepseek: 'quota-deepseek',
}

export default function ResetCodex({ account }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  if (!session.token || !session.user?.is_superuser) return null
  return <QuotaWorkspace key={account.getGeneration()} />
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
    <h1>本机 AI 模型与额度</h1>
    <div className="codex-quota-actions">
      <label>模型供应商 <select aria-label="模型供应商" value={provider} disabled={action.busy}
        onChange={event => selectProvider(event.currentTarget.value)}>
        {providers.map(item => <option value={item.id} key={item.id}>{item.label}</option>)}
      </select></label>
      <button type="button" disabled={!status || action.busy} onClick={applyProvider}>
        {action.busy ? '切换中…' : reapply ? '重新应用当前供应商' : '切换 Codex 模型供应商'}
      </button>
      {provider === 'deepseek' && <a href="https://api-docs.deepseek.com/zh-cn/quick_start/agent_integrations/codex"
        target="_blank" rel="noopener noreferrer">DeepSeek 配置文档</a>}
    </div>
    {setup.error && <p role="alert">{setup.error}{' '}<button type="button" onClick={setup.retry}>重试</button></p>}
    {action.error && <p role="alert">{action.error}</p>}
    {action.notice && <p role="status">{action.notice}</p>}
    {provider === 'opencode' && status && !status.opencode_proxy_running &&
      <p>OpenCode 代理未运行，请先在「集群 / 运行」里启动 opencode-proxy 服务。</p>}
    <div className="codex-quota-actions">
      <button type="button" disabled={refreshing} onClick={refresh}>{refreshing ? '采集中…' : '刷新'}</button>
      <small>{Number.isFinite(latest) ? `最近采集 ${formatClock(new Date(latest).toISOString())}` : '尚未采集'}
        {' · 常规额度每个整点采集，OriginCoder 每天采集'}</small>
    </div>
    <QuotaPanels snapshots={snapshots} now={Date.now()} />
  </main>
}
