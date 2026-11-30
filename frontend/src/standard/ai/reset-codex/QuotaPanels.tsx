import React, { lazy, Suspense, useEffect, useId, useMemo, useRef, useState } from 'react'
import { balanceWindowToChart, percentWindowToChart, quotaView } from '@lingnet/quota/view'
import { fetchQuotaCardOrder, saveQuotaCardOrder, type CodexQuotaWindow } from '@/api/codexSetup'
import { useControlledSortable } from '@/utils/useControlledSortable'
import type { LineChartData } from './chartTypes'
import { opencodeMonthlyChart } from './opencodePaces'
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
const QUOTA_CARDS = ['codex', 'openai', 'origin', 'opencode', 'deepseek'] as const
type QuotaCardId = typeof QUOTA_CARDS[number]

function normalizeCardOrder(value: unknown): QuotaCardId[] {
  const order: QuotaCardId[] = []
  for (const item of Array.isArray(value) ? value : []) {
    if (typeof item === 'string' && (QUOTA_CARDS as readonly string[]).includes(item)
      && !order.includes(item as QuotaCardId)) order.push(item as QuotaCardId)
  }
  return [...order, ...QUOTA_CARDS.filter(item => !order.includes(item))]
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

function formatStamp(value: string) {
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return value
  const pad = (input: number) => String(input).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function Chart({ data, label }: { data: LineChartData | null; label: string }) {
  return data && <Suspense fallback={<p role="status">正在加载走势图</p>}>
    <QuotaLineChart data={data} label={`${label}走势图`} />
  </Suspense>
}

function External({ href, className, children }: { href: string; className?: string; children: React.ReactNode }) {
  return <a href={href} className={className} target="_blank" rel="noopener noreferrer">{children}</a>
}

function QuotaHint({ text, label, className, children }: {
  text: string; label: string; className: string; children: React.ReactNode
}) {
  const id = useId()
  const [visible, setVisible] = useState(false)
  return <span className="codex-quota-tooltip" onMouseLeave={() => setVisible(false)}>
    <button type="button" className={className} aria-label={label} aria-describedby={visible ? id : undefined}
      onMouseEnter={() => setVisible(true)} onFocus={() => setVisible(true)} onClick={() => setVisible(true)}
      onBlur={() => setVisible(false)} onKeyDown={event => { if (event.key === 'Escape') setVisible(false) }}>
      {children}
    </button>
    {visible && <span id={id} role="tooltip" className="codex-quota-tooltip-text">{text}</span>}
  </span>
}

function QuotaHeader({ title, href, error, hasData, children }: {
  title: string; href: string; error?: string; hasData?: boolean; children?: React.ReactNode
}) {
  return <header className="codex-quota-heading">
    <span className="codex-quota-grip" aria-hidden="true" title="按住拖动调整卡片顺序">⠿</span>
    <h2><External href={href}>{title}</External></h2>
    {error && <QuotaHint text={error} label={error} className={`codex-quota-status-dot ${hasData ? 'is-warning' : ''}`}>
      <span aria-hidden="true" />
    </QuotaHint>}
    {children}
  </header>
}

function Windows({ windows, stale = false, lastSuccess }: { windows: CodexQuotaWindow[]; stale?: boolean; lastSuccess?: string }) {
  return <div className="codex-quota-values">
    {windows.map(window => <span className="codex-quota-value" key={window.label}
      data-level={stale ? 'stale' : window.remaining_percent < 10 ? 'low' : window.remaining_percent < 30 ? 'warn' : undefined}
      title={window.reset_at ? `重置 ${formatClock(window.reset_at)}` : undefined}>
      {window.label && <span className="codex-quota-window">{window.label}</span>}
      {window.remaining_percent}%
    </span>)}
    {stale && lastSuccess && <span className="codex-quota-value" data-level="stale">数据停在 {formatStamp(lastSuccess)}</span>}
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
  const opencodeGraph = useMemo(() => opencodeMonthlyChart(opencode), [opencode])
  const opencodePaceSummary = useMemo(() => (opencodeGraph?.paces ?? [])
    .map(pace => `${pace.label.replace(/（.*$/, '')} ${Math.round(pace.startValue - pace.endValue)}%`)
    .join('、'), [opencodeGraph])
  const deepseekGraph = useMemo(() => balanceWindowToChart(deepseek?.total_window), [deepseek])
  const originGraph = useMemo<LineChartData | null>(() => {
    const window = origin?.weekly_window
    const allowance = origin?.weekly_allowance
    const chart = balanceWindowToChart(window)
    if (!chart || !window || allowance == null || allowance <= 0) return null
    const start = Date.parse(window.window_start)
    const end = Date.parse(window.window_end)
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return null
    // Match the Codex general chart: two weekly cycles plus one day of padding
    // on the right, with the axis rounded outward like the Codex window.
    const week = 7 * 24 * 60 * 60 * 1000
    const day = 24 * 60 * 60 * 1000
    const weeklyPaces = [0, 1].map(index => {
      const paceStart = start - week + index * week
      return { startAt: new Date(paceStart).toISOString(),
        endAt: new Date(paceStart + week).toISOString(),
        startValue: allowance, endValue: 0, label: '每周匀速消耗基准' }
    })
    return {
      ...chart, windowStart: new Date(start - week).toISOString(),
      windowEnd: new Date(end + day).toISOString(), actualLabel: '理论预算',
      unit: '$', max: Math.max(allowance, ...chart.points.map(point => point.value ?? 0)),
      resetAt: window.window_end,
      paces: weeklyPaces,
    }
  }, [origin])
  const [order, setOrder] = useState<QuotaCardId[]>(() => [...QUOTA_CARDS])
  const [orderError, setOrderError] = useState('')
  const gridRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    fetchQuotaCardOrder(controller.signal)
      .then(value => { if (!controller.signal.aborted) setOrder(normalizeCardOrder(value)) })
      .catch(() => { /* The default order keeps the page usable without the preference service. */ })
    return () => controller.abort()
  }, [])

  const moveCard = (from: number, to: number) => setOrder(current => {
    if (from === to || from < 0 || to < 0 || from >= current.length || to >= current.length) return current
    const next = [...current]
    const [moved] = next.splice(from, 1)
    next.splice(to, 0, moved)
    void saveQuotaCardOrder(next)
      .then(() => setOrderError(''))
      .catch(() => setOrderError('卡片顺序保存失败，刷新后会恢复上次保存的顺序'))
    return next
  })
  useControlledSortable(gridRef, order.length > 1, '[data-quota-card]', moveCard, 'is-dragging', '.codex-quota-grip')

  const openaiBalance = openai?.balance == null ? '—' : `$${openai.balance.toFixed(2)}`
  const openaiCreditDetails = openai ? [
    `月度参考额度 $${openai.monthly_allowance}；余额以官方账单实测为准`,
    openai.grant_amount != null
      ? `本期发放 $${openai.grant_amount.toFixed(2)}${openai.grant_amount < openai.monthly_allowance ? '（按天折算）' : ''}` : '',
    openai.window_end ? `参考周期结束 ${beijingTime(openai.window_end)}（北京时间）` : '',
    openai.observed_at ? `采集于 ${beijingTime(openai.observed_at)}` : '',
  ].filter(Boolean).join('；') : ''

  const cards: Record<QuotaCardId, React.ReactNode> = {
    codex: <section className="codex-quota-panel" data-quota-card="codex" id="quota-codex">
        <QuotaHeader title={titles.codex} href="https://chatgpt.com/codex/cloud/settings/analytics#usage"
          error={codexError} hasData={!!codex?.groups.length}>
          <External href="https://status.openai.com/" className="codex-quota-status-link">OpenAI 状态 ↗</External>
        </QuotaHeader>
        {codex?.groups.length ? <div className="codex-quota-rows">{codex.groups.map(group => <div key={group.id} className="codex-quota-row">
          <span>{group.name}</span><Windows windows={group.windows} />
        </div>)}</div> : <p>{codexError || (snapshots.codex ? '暂无额度数据' : '正在读取额度')}</p>}
        <Chart data={codexGraph} label={titles.codex} />
      </section>,
    openai: <section className="codex-quota-panel" data-quota-card="openai">
        <QuotaHeader title={titles.openai} href="https://platform.openai.com/settings/organization/billing/overview"
          error={openaiError} hasData={openai?.available} />
        {openai?.available ? <div className="codex-quota-rows"><div className="codex-quota-row">
          <span>API 余额</span>
          <QuotaHint text={openaiCreditDetails} label={`API 余额 ${openaiBalance}`} className="codex-quota-balance">
            {openaiBalance}
          </QuotaHint>
        </div></div> : <p>{openaiError || (snapshots.openai ? '暂无余额数据' : '正在读取余额')}</p>}
        <Chart data={openaiGraph} label={titles.openai} />
      </section>,
    origin: <section className="codex-quota-panel" data-quota-card="origin">
      <QuotaHeader title={titles.origin} href="https://origincoder.com/keys" error={originError} hasData={!!origin?.text} />
      {(origin?.text || origin?.weekly_allowance != null) && <div className="codex-quota-rows">
        {origin?.text && <div className="codex-quota-row">
          <span>总余额（USD）</span><span className="codex-quota-value">{origin.text}</span>
        </div>}
        {origin?.weekly_allowance != null && <div className="codex-quota-row">
          <span>每周理论预算</span><span className="codex-quota-value">${origin.weekly_allowance.toFixed(2)}</span>
        </div>}
      </div>}
      {(originError || !origin?.text) && <p>{originError || (snapshots.origin ? '尚未采集' : '正在读取余额')}</p>}
      <Chart data={originGraph} label={titles.origin} />
    </section>,
    opencode: <section className="codex-quota-panel" data-quota-card="opencode" id="quota-opencode">
      <QuotaHeader title={titles.opencode} href="https://opencode.ai/zh/go" error={opencodeError} hasData={!!opencode?.windows.length} />
      {opencode?.windows.length ? <div className="codex-quota-rows"><div className="codex-quota-row">
        <span>套餐余额</span><Windows windows={opencode.windows} stale={stale} lastSuccess={lastOpenCodeAt} />
      </div></div> : <p>{opencodeError || (snapshots.opencode ? '未找到 OpenCode Go 凭证' : '正在读取套餐余额')}</p>}
      {opencodeGraph && <p>绿线为每月额度；虚线从各自周期开始时的绿线高度起，向下走 {
        opencodePaceSummary || '各周期额度'} 的匀速消耗基准。</p>}
      <Chart data={opencodeGraph} label={titles.opencode} />
    </section>,
    deepseek: <section className="codex-quota-panel" data-quota-card="deepseek" id="quota-deepseek">
      <QuotaHeader title={titles.deepseek} href="https://platform.deepseek.com/usage" error={deepseekError} hasData={!!deepseek?.balances.length} />
      {deepseek?.balances.length ? <div className="codex-quota-rows">{deepseek.balances.map(item => <div className="codex-quota-row" key={item.currency}>
        <span>总余额{item.currency ? `（${item.currency}）` : ''}</span><span className="codex-quota-value">¥{item.total_balance}</span>
      </div>)}</div> : <p>{deepseekError || (snapshots.deepseek ? '未找到可用的 DeepSeek API Key' : '正在读取余额')}</p>}
      <Chart data={deepseekGraph} label={titles.deepseek} />
    </section>,
  }

  return <>
    {orderError && <p className="codex-quota-order-error" role="status">{orderError}</p>}
    <div className="codex-quota-grid" ref={gridRef}>
      {order.map(id => <React.Fragment key={id}>{cards[id]}</React.Fragment>)}
    </div>
  </>
}
