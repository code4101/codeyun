import React, { lazy, Suspense, useMemo } from 'react'
import { balanceWindowToChart, percentWindowToChart, quotaView } from '@lingnet/quota/view'
import type { CodexQuotaWindow, OpenCodeUsageResponse } from '@/api/codexSetup'
import type { LineChartData } from './chartTypes'
import { opencodeBaselinePace } from './opencodePaces'
import type { useQuotaSnapshots } from './useQuotaSnapshots'

const QuotaLineChart = lazy(() => import('./QuotaLineChart'))
const beijingClock = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
})
const titles = {
  codex: 'Codex 账号额度', openai: 'OpenAI API', origin: 'OriginCoder 余额',
  opencode: 'OpenCode Go', deepseek: 'DeepSeek 余额',
}

export function formatClock(value: string) {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return value
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getMonth() + 1}/${date.getDate()} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function beijingTime(value: string | number) {
  const date = new Date(value)
  return Number.isFinite(date.getTime()) ? beijingClock.format(date) : String(value)
}

function openCodeChart(value?: OpenCodeUsageResponse): LineChartData | null {
  const histories = value?.window_histories
  const chart = percentWindowToChart(histories?.monthly ?? value?.monthly_window)
  if (!chart?.points.length) return null
  const monthly = (chart.paces ?? []).map(pace => ({
    ...pace, label: '每月', color: '#94a3b8', group: 'monthly',
  }))
  const current = Object.entries(histories ?? {}).flatMap(([id, history]) => {
    const pace = id !== 'monthly' ? opencodeBaselinePace(id, history) : null
    return pace ? [pace] : []
  })
  return { ...chart, actualLabel: '每月实际', paces: [...monthly, ...current] }
}

function Chart({ data, label }: { data: LineChartData | null; label: string }) {
  return data && <Suspense fallback={<p role="status">正在加载走势图</p>}>
    <QuotaLineChart data={data} label={`${label}走势图`} />
  </Suspense>
}

function External({ href, children }: { href: string; children: React.ReactNode }) {
  return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>
}

function QuotaHeader({ title, href, error, hasData, children }: {
  title: string; href: string; error?: string; hasData?: boolean; children?: React.ReactNode
}) {
  return <header className="codex-quota-heading">
    <h2><External href={href}>{title}</External></h2>
    {error && hasData && <details className="codex-quota-warning">
      <summary>采集异常</summary><p>{error}</p>
    </details>}
    {children}
  </header>
}

function Windows({ windows, stale = false }: { windows: CodexQuotaWindow[]; stale?: boolean }) {
  return <div className="codex-quota-values">
    {windows.map(window => <span className="codex-quota-value" key={window.label}
      data-level={stale ? 'stale' : window.remaining_percent < 10 ? 'low' : window.remaining_percent < 30 ? 'warn' : undefined}
      title={window.reset_at ? `重置 ${formatClock(window.reset_at)}` : undefined}>
      {window.label && <span>{window.label}{' '}</span>}
      <strong>剩余 {window.remaining_percent}%</strong>
    </span>)}
  </div>
}

export function QuotaPanels({ snapshots, now }: {
  snapshots: ReturnType<typeof useQuotaSnapshots>['snapshots']; now: number
}) {
  const codex = snapshots.codex?.value
  const openai = snapshots.openai?.value
  const origin = snapshots.origin?.value
  const opencode = snapshots.opencode?.value
  const deepseek = snapshots.deepseek?.value
  const codexError = snapshots.codex?.error || codex?.error
  const openaiError = snapshots.openai?.error || openai?.error
  const originError = snapshots.origin?.error || origin?.error
  const deepseekError = snapshots.deepseek?.error || deepseek?.error
  const lastOpenCodeAt = opencode?.last_success_at || opencode?.observed_at || ''
  const successAt = Date.parse(lastOpenCodeAt)
  const stale = Number.isFinite(successAt) && (Date.parse(opencode?.last_error_at ?? '') > successAt || now - successAt > 2 * 60 * 60 * 1000)
  const opencodeError = snapshots.opencode?.error || opencode?.error
    || (stale ? opencode?.last_error || '最近两小时没有采集成功，点击「刷新」查看原因' : '')
  const codexGraph = useMemo(() => percentWindowToChart(codex?.general_window), [codex])
  const openaiGraph = useMemo(() => openai ? quotaView({
    resource: 'openai', provider: 'openai', label: titles.openai, data: openai,
  }).chart : null, [openai])
  const opencodeGraph = useMemo(() => openCodeChart(opencode), [opencode])
  const deepseekGraph = useMemo(() => balanceWindowToChart(deepseek?.total_window), [deepseek])

  return <>
    <div className="codex-quota-pair">
      <section className="codex-quota-panel" id="quota-codex">
        <QuotaHeader title={titles.codex} href="https://chatgpt.com/codex/cloud/settings/analytics#usage"
          error={codexError} hasData={!!codex?.groups.length}>
          <External href="https://status.openai.com/">OpenAI 状态 ↗</External>
        </QuotaHeader>
        {codex?.groups.length ? codex.groups.map(group => <div key={group.id} className="codex-quota-row">
          <span>{group.name}</span><Windows windows={group.windows} />
        </div>) : <p>{codexError || (snapshots.codex ? '点击「刷新」读取实时额度' : '正在读取额度')}</p>}
        <Chart data={codexGraph} label={titles.codex} />
      </section>
      <section className="codex-quota-panel">
        <QuotaHeader title={titles.openai} href="https://platform.openai.com/settings/organization/billing/overview"
          error={openaiError} hasData={openai?.available} />
        {openai?.available ? <details className="codex-quota-details">
          <summary>API 余额 {openai.balance == null ? '—' : `$${openai.balance.toFixed(2)}`}</summary>
          <div>月度参考额度 ${openai.monthly_allowance}，余额以官方账单实测为准。</div>
          {openai.grant_amount != null && <div>本期发放 ${openai.grant_amount.toFixed(2)}
            {openai.grant_amount < openai.monthly_allowance ? '（按天折算）' : ''}</div>}
          {openai.window_end && <div>参考周期结束 {beijingTime(openai.window_end)}（北京时间）</div>}
          {openai.observed_at && <div>采集于 {beijingTime(openai.observed_at)}</div>}
        </details> : <p>{openaiError || (snapshots.openai ? '暂无余额数据' : '正在读取余额')}</p>}
        <Chart data={openaiGraph} label={titles.openai} />
      </section>
    </div>
    <section className="codex-quota-panel">
      <QuotaHeader title={titles.origin} href="https://origincoder.com/keys" error={originError} hasData={!!origin?.text} />
      {origin?.text && <div className="codex-quota-row">美元钱包 <strong>{origin.text}</strong></div>}
      <p>每天 00:00（北京时间）自动检查{origin?.observed_at ? ` · 上次成功 ${beijingTime(origin.observed_at * 1000)}` : ''}</p>
      {!origin?.text && <p>{originError || (snapshots.origin ? '尚未采集' : '正在读取余额')}</p>}
    </section>
    <section className="codex-quota-panel" id="quota-opencode">
      <QuotaHeader title={titles.opencode} href="https://opencode.ai/zh/go" error={opencodeError} hasData={!!opencode?.windows.length} />
      {opencode?.windows.length ? <>
        <div className="codex-quota-row">套餐余额 <Windows windows={opencode.windows} stale={stale} /></div>
        {stale && <p>数据停在 {formatClock(lastOpenCodeAt)}</p>}
      </> : <p>{opencodeError || (snapshots.opencode ? '未找到 OpenCode Go 凭证' : '正在读取套餐余额')}</p>}
      {opencodeGraph && <p>虚线为整周期匀速基准：每月 100%、每周 50%、5 小时 20%。</p>}
      <Chart data={opencodeGraph} label={titles.opencode} />
    </section>
    <section className="codex-quota-panel" id="quota-deepseek">
      <QuotaHeader title={titles.deepseek} href="https://platform.deepseek.com/usage" error={deepseekError} hasData={!!deepseek?.balances.length} />
      {deepseek?.balances.length ? deepseek.balances.map(item => <div className="codex-quota-row" key={item.currency}>
        <span>总余额{item.currency ? `（${item.currency}）` : ''}</span><strong>¥{item.total_balance}</strong>
      </div>) : <p>{deepseekError || (snapshots.deepseek ? '未找到可用的 DeepSeek API Key' : '正在读取余额')}</p>}
      <Chart data={deepseekGraph} label={titles.deepseek} />
    </section>
  </>
}
