import React, { lazy, Suspense, useEffect, useId, useMemo, useRef, useState } from 'react'
import { balanceWindowToChart, percentWindowToChart, quotaView } from '@lingnet/quota/view'
import { fetchQuotaCardLayout, saveQuotaCardLayout, type CodexQuotaWindow } from '@/api/codexSetup'
import { useControlledSortable } from '@/utils/useControlledSortable'
import type { LineChartData } from './chartTypes'
import { opencodeMonthlyChart } from './opencodePaces'
import type { useQuotaSnapshots } from './useQuotaSnapshots'

const QuotaLineChart = lazy(() => import('./QuotaLineChart'))
const HahaModelDailyChart = lazy(() => import('./HahaModelDailyChart'))
const beijingClock = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
})
const titles = {
  openai: 'OpenAI', codex: 'Codex 账号额度', openaiApi: 'OpenAI API', origin: 'OriginCoder 余额',
  opencode: 'OpenCode Go', deepseek: 'DeepSeek 余额', hahamodel: 'HahaModel 余额',
}
const QUOTA_CARDS = ['openai', 'origin', 'opencode', 'deepseek', 'hahamodel'] as const
type QuotaCardId = typeof QUOTA_CARDS[number]

function normalizeCardOrder(value: unknown): QuotaCardId[] {
  const order: QuotaCardId[] = []
  for (const item of Array.isArray(value) ? value : []) {
    if (typeof item === 'string' && (QUOTA_CARDS as readonly string[]).includes(item)
      && !order.includes(item as QuotaCardId)) order.push(item as QuotaCardId)
  }
  return [...order, ...QUOTA_CARDS.filter(item => !order.includes(item))]
}

function normalizeHidden(value: unknown): QuotaCardId[] {
  const items = Array.isArray(value) ? value : []
  return QUOTA_CARDS.filter(item => items.includes(item))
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

function wholeNumber(value: number) {
  return Math.trunc(value).toLocaleString('en-US')
}

function formatUsd(value: number) {
  return `$${wholeNumber(value)}`
}

function parseMoney(value?: string) {
  const match = (value ?? '').replace(/,/g, '').match(/-?\d+(?:\.\d+)?/)
  return match ? Number(match[0]) : null
}

function formatCny(value: string) {
  const amount = parseMoney(value)
  return amount == null ? `¥${value}` : `¥${wholeNumber(amount)}`
}

const ACTUAL_LINE_COLOR = '#22c55e'
const DEFAULT_PACE_COLOR = '#94a3b8'
type ChartPaceNote = { label: string; color: string; durationMs: number }
type ChartNotes = { actual?: string; paces: ChartPaceNote[]; resetAt?: string }
type TooltipLine = { text: string; color?: string }

function pacePeriod(minutes?: number) {
  if (!minutes || minutes === 10080) return '每周'
  if (minutes === 43200) return '每月'
  if (minutes === 300) return '5 小时'
  if (minutes % 1440 === 0) return `${minutes / 1440} 天`
  if (minutes % 60 === 0) return `${minutes / 60} 小时`
  return `${minutes} 分钟`
}

function chartNotes(chart: LineChartData | null): ChartNotes {
  const paces = new Map<string, ChartPaceNote>()
  for (const pace of chart?.paces ?? []) {
    if (!paces.has(pace.label)) paces.set(pace.label, {
      label: pace.label,
      color: pace.color || DEFAULT_PACE_COLOR,
      durationMs: Date.parse(pace.endAt) - Date.parse(pace.startAt),
    })
  }
  return { actual: chart?.actualLabel,
    paces: [...paces.values()].sort((left, right) => right.durationMs - left.durationMs),
    resetAt: chart?.resetAt }
}

function tooltipLines(lines: TooltipLine[]) {
  return <>{lines.map((line, index) => <span key={index} className="codex-quota-tooltip-line"
    style={line.color ? { color: line.color } : undefined}>{line.text}</span>)}</>
}

function notesLines(notes: ChartNotes, resetAt?: string): TooltipLine[] {
  const lines: TooltipLine[] = []
  const reset = resetAt || notes.resetAt
  if (reset) lines.push({ text: `重置 ${formatClock(reset)}` })
  if (notes.actual) lines.push({ text: notes.actual, color: ACTUAL_LINE_COLOR })
  for (const pace of notes.paces) lines.push({ text: pace.label, color: pace.color })
  return lines
}

function notesTooltip(notes: ChartNotes, resetAt?: string) {
  return tooltipLines(notesLines(notes, resetAt))
}

function Chart({ data, label }: { data: LineChartData | null; label: string }) {
  return data && <Suspense fallback={<p role="status">正在加载走势图</p>}>
    <QuotaLineChart data={data} label={`${label}走势图`} />
  </Suspense>
}

function External({ href, className, children }: { href: string; className?: string; children: React.ReactNode }) {
  return <a href={href} className={className} target="_blank" rel="noopener noreferrer">{children}</a>
}

function QuotaHint({ text, label, className, dataLevel, children }: {
  text: React.ReactNode; label: string; className: string; dataLevel?: string; children: React.ReactNode
}) {
  const id = useId()
  const [visible, setVisible] = useState(false)
  return <span className="codex-quota-tooltip" onMouseLeave={() => setVisible(false)}>
    <button type="button" className={className} data-level={dataLevel} aria-label={label} aria-describedby={visible ? id : undefined}
      onMouseEnter={() => setVisible(true)} onFocus={() => setVisible(true)} onClick={() => setVisible(true)}
      onBlur={() => setVisible(false)} onKeyDown={event => { if (event.key === 'Escape') setVisible(false) }}>
      {children}
    </button>
    {visible && <span id={id} role="tooltip" className="codex-quota-tooltip-text">{text}</span>}
  </span>
}

function QuotaHeader({ title, href, error, hasData, configuring, visible, onVisibleChange, children }: {
  title: string; href: string; error?: string; hasData?: boolean; configuring: boolean
  visible: boolean; onVisibleChange(visible: boolean): void; children?: React.ReactNode
}) {
  return <header className="codex-quota-heading">
    {configuring && <span className="codex-quota-grip" aria-hidden="true" title="按住拖动调整卡片顺序">⠿</span>}
    <h2><External href={href}>{title}</External></h2>
    <div className="codex-quota-heading-actions">
      {error && <QuotaHint text={error} label={error} className={`codex-quota-status-dot ${hasData ? 'is-warning' : ''}`}>
        <span aria-hidden="true" />
      </QuotaHint>}
      {children}
      {configuring && <label className="codex-quota-visible" title="在页面中显示这张卡片">
        <input type="checkbox" checked={visible} aria-label={`显示 ${title}`}
          onChange={event => onVisibleChange(event.target.checked)} />
        <span>显示</span>
      </label>}
    </div>
  </header>
}

function Windows({ windows, stale = false, lastSuccess, notes }: {
  windows: CodexQuotaWindow[]; stale?: boolean; lastSuccess?: string; notes: ChartNotes
}) {
  return <div className="codex-quota-values">
    {windows.map(window => {
      const level = stale ? 'stale' : window.remaining_percent < 10 ? 'low' : window.remaining_percent < 30 ? 'warn' : undefined
      const valueLabel = [window.label, `${window.remaining_percent}%`].filter(Boolean).join(' ')
      return <QuotaHint key={window.label} text={notesTooltip(notes, window.reset_at)}
        label={valueLabel} className="codex-quota-value" dataLevel={level}>
        {window.label && <span className="codex-quota-window">{window.label}</span>}
        {window.remaining_percent}%
      </QuotaHint>
    })}
    {stale && lastSuccess && <span className="codex-quota-value" data-level="stale">数据停在 {formatStamp(lastSuccess)}</span>}
  </div>
}

export function QuotaPanels({ snapshots, now }: {
  snapshots: ReturnType<typeof useQuotaSnapshots>['snapshots']; now: number
}) {
  const codex = snapshots.codex?.value
  const openai = snapshots.openai?.value
  const origin = snapshots.origin?.value
  const originAmount = parseMoney(origin?.text)
  const originBalance = origin?.text
    ? `${originAmount != null ? formatUsd(originAmount) : origin.text}${origin.total_budget != null ? ` / ${formatUsd(origin.total_budget)}` : ''}`
    : undefined
  const opencode = snapshots.opencode?.value
  const deepseek = snapshots.deepseek?.value
  const haha = snapshots.hahamodel?.value
  const codexError = snapshots.codex?.error || codex?.error
  const openaiError = snapshots.openai?.error || openai?.error
  const originError = snapshots.origin?.error || origin?.error
  const deepseekError = snapshots.deepseek?.error || deepseek?.error
  const hahaError = haha?.available && haha.stale ? '历史快照' : snapshots.hahamodel?.error || haha?.error
  const lastOpenCodeAt = opencode?.last_success_at || opencode?.observed_at || ''
  const successAt = Date.parse(lastOpenCodeAt)
  const stale = Number.isFinite(successAt) && (Date.parse(opencode?.last_error_at ?? '') > successAt || now - successAt > 2 * 60 * 60 * 1000)
  const opencodeError = snapshots.opencode?.error || opencode?.error
    || (stale ? opencode?.last_error || '最近两小时没有采集成功' : '')
  const codexGraph = useMemo(() => {
    const chart = percentWindowToChart(codex?.general_window)
    if (!chart) return null
    const label = `${pacePeriod(codex?.general_window?.period_minutes)}匀速消耗基准`
    return { ...chart, actualLabel: '实际额度', paces: chart.paces?.map(pace => ({ ...pace, label })) }
  }, [codex])
  const openaiGraph = useMemo(() => {
    if (!openai) return null
    const chart = quotaView({ resource: 'openai', provider: 'openai', label: titles.openaiApi, data: openai }).chart
    if (!chart) return null
    return { ...chart, actualLabel: '实际额度',
      paces: chart.paces?.map(pace => ({ ...pace, label: '每月匀速消耗基准' })) }
  }, [openai])
  const opencodeGraph = useMemo(() => opencodeMonthlyChart(opencode), [opencode])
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
    const previous = window.previous_points ?? []
    const points = [
      ...previous,
      ...(previous.length && window.points.length ? [{ at: window.window_start, value: null }] : []),
      ...window.points,
    ]
    return {
      ...chart, windowStart: new Date(start - week).toISOString(),
      points,
      windowEnd: new Date(end + day).toISOString(), actualLabel: '理论预算',
      unit: '$', max: Math.max(allowance, ...points.map(point => point.value ?? 0)),
      resetAt: window.window_end,
      paces: weeklyPaces,
    }
  }, [origin])
  const codexNotes = chartNotes(codexGraph)
  const openaiNotes = chartNotes(openaiGraph)
  const originNotes = chartNotes(originGraph)
  const opencodeNotes = chartNotes(opencodeGraph)
  const [order, setOrder] = useState<QuotaCardId[]>(() => [...QUOTA_CARDS])
  const [hidden, setHidden] = useState<QuotaCardId[]>([])
  const [configuring, setConfiguring] = useState(false)
  const [orderError, setOrderError] = useState('')
  const gridRef = useRef<HTMLDivElement>(null)
  const hahaVisible = !!haha?.available
  const availableOrder = order.filter(id => id !== 'hahamodel' || hahaVisible)
  const displayOrder = availableOrder.filter(id => !hidden.includes(id))
  const renderedOrder = configuring ? availableOrder : displayOrder

  useEffect(() => {
    const controller = new AbortController()
    fetchQuotaCardLayout(controller.signal)
      .then(value => {
        if (controller.signal.aborted) return
        setOrder(normalizeCardOrder(value.order))
        setHidden(normalizeHidden(value.hidden))
      })
      .catch(() => { /* The default order keeps the page usable without the preference service. */ })
    return () => controller.abort()
  }, [])

  const moveCard = (from: number, to: number) => setOrder(current => {
    const shown = current.filter(id => id !== 'hahamodel' || hahaVisible)
    if (from === to || from < 0 || to < 0 || from >= shown.length || to >= shown.length) return current
    const nextShown = [...shown]
    const [moved] = nextShown.splice(from, 1)
    nextShown.splice(to, 0, moved)
    const next = [...nextShown, ...current.filter(id => !nextShown.includes(id))]
    void saveQuotaCardLayout({ order: next, hidden })
      .then(() => setOrderError(''))
      .catch(() => setOrderError('卡片布局保存失败，刷新后会恢复上次保存的布局'))
    return next
  })
  const toggleVisible = (id: QuotaCardId, visible: boolean) => {
    const nextHidden = visible
      ? hidden.filter(item => item !== id)
      : QUOTA_CARDS.filter(item => item === id || hidden.includes(item))
    setHidden(nextHidden)
    void saveQuotaCardLayout({ order, hidden: nextHidden })
      .then(() => setOrderError(''))
      .catch(() => setOrderError('卡片布局保存失败，刷新后会恢复上次保存的布局'))
  }
  useControlledSortable(gridRef, configuring && availableOrder.length > 1,
    '[data-quota-card]', moveCard, 'is-dragging', '.codex-quota-grip')

  const openaiBalance = openai?.balance == null ? '—' : formatUsd(openai.balance)
  const openaiCreditLines: TooltipLine[] = openai ? [
    ...notesLines(openaiNotes),
    { text: `每月参考额度 ${formatUsd(openai.monthly_allowance)}；余额以官方账单实测为准` },
    ...(openai.grant_amount != null
      ? [{ text: `本月发放 ${formatUsd(openai.grant_amount)}${openai.grant_amount < openai.monthly_allowance ? '（按天折算）' : ''}` }]
      : []),
    ...(openai.observed_at ? [{ text: `采集于 ${beijingTime(openai.observed_at)}` }] : []),
  ] : []
  const openaiCreditDetails = tooltipLines(openaiCreditLines)
  const openaiSubjectError = [codexError, openaiError].filter(Boolean).join('\n')
  const hahaBalance = haha?.balance == null ? '—' : formatUsd(haha.balance)
  const hahaLines: TooltipLine[] = haha?.observed_at ? [{
    text: haha.stale ? `数据停在 ${formatStamp(haha.observed_at)}` : `采集于 ${formatStamp(haha.observed_at)}`,
  }] : []
  const hahaDaily = !!haha?.available && (!!haha.daily_usage?.length || !!haha.codehub_errors?.length)

  const cards: Record<QuotaCardId, React.ReactNode> = {
    openai: <section className="codex-quota-panel" data-quota-card="openai" id="quota-openai">
      <QuotaHeader title={titles.openai} href="https://chatgpt.com/codex/cloud/settings/analytics#usage"
        error={openaiSubjectError} hasData={!!codex?.groups.length || !!openai?.available}
        configuring={configuring} visible={!hidden.includes('openai')}
        onVisibleChange={visible => toggleVisible('openai', visible)}>
        <External href="https://status.openai.com/" className="codex-quota-status-link">OpenAI 状态 ↗</External>
      </QuotaHeader>
      <div className="codex-quota-columns">
        <div className="codex-quota-subsection" id="quota-codex">
          <h3 className="codex-quota-subheading">
            <External href="https://chatgpt.com/codex/cloud/settings/analytics#usage">{titles.codex}</External>
          </h3>
          {codex?.groups.length ? <div className="codex-quota-rows">{codex.groups.map(group => <div key={group.id} className="codex-quota-row">
            <span>余额</span><Windows windows={group.windows} notes={codexNotes} />
          </div>)}</div> : <p>{codexError || (snapshots.codex ? '暂无余额数据' : '正在读取余额')}</p>}
          <Chart data={codexGraph} label={titles.codex} />
        </div>
        <div className="codex-quota-subsection" id="quota-openai-api">
          <h3 className="codex-quota-subheading">
            <External href="https://platform.openai.com/settings/organization/billing/overview">{titles.openaiApi}</External>
          </h3>
          {openai?.available ? <div className="codex-quota-rows"><div className="codex-quota-row">
            <span>余额</span>
            <QuotaHint text={openaiCreditDetails} label={`余额 ${openaiBalance}`} className="codex-quota-balance">
              {openaiBalance}
            </QuotaHint>
          </div></div> : <p>{openaiError || (snapshots.openai ? '暂无余额数据' : '正在读取余额')}</p>}
          <Chart data={openaiGraph} label={titles.openaiApi} />
        </div>
      </div>
    </section>,
    origin: <section className="codex-quota-panel" data-quota-card="origin">
      <QuotaHeader title={titles.origin} href="https://origincoder.com/keys" error={originError} hasData={!!origin?.text}
        configuring={configuring} visible={!hidden.includes('origin')}
        onVisibleChange={visible => toggleVisible('origin', visible)} />
      {(origin?.text || origin?.weekly_allowance != null) && <div className="codex-quota-rows">
        {origin?.text && <div className="codex-quota-row">
          <span>余额</span>
          <QuotaHint text={notesTooltip(originNotes)} label={`余额 ${originBalance}`} className="codex-quota-value">
            {originBalance}
          </QuotaHint>
        </div>}
        {origin?.weekly_allowance != null && <div className="codex-quota-row">
          <span>每周理论预算</span><span className="codex-quota-value">{formatUsd(origin.weekly_allowance)}</span>
        </div>}
      </div>}
      {(originError || !origin?.text) && <p>{originError || (snapshots.origin ? '尚未采集' : '正在读取余额')}</p>}
      <Chart data={originGraph} label={titles.origin} />
    </section>,
    opencode: <section className="codex-quota-panel" data-quota-card="opencode" id="quota-opencode">
      <QuotaHeader title={titles.opencode} href="https://opencode.ai/zh/go" error={opencodeError} hasData={!!opencode?.windows.length}
        configuring={configuring} visible={!hidden.includes('opencode')}
        onVisibleChange={visible => toggleVisible('opencode', visible)} />
      {opencode?.windows.length ? <div className="codex-quota-rows"><div className="codex-quota-row">
        <span>余额</span><Windows windows={opencode.windows} stale={stale}
          lastSuccess={lastOpenCodeAt} notes={opencodeNotes} />
      </div></div> : <p>{opencodeError || (snapshots.opencode ? '未找到 OpenCode Go 凭证' : '正在读取余额')}</p>}
      <Chart data={opencodeGraph} label={titles.opencode} />
    </section>,
    deepseek: <section className="codex-quota-panel" data-quota-card="deepseek" id="quota-deepseek">
      <QuotaHeader title={titles.deepseek} href="https://platform.deepseek.com/usage" error={deepseekError} hasData={!!deepseek?.balances.length}
        configuring={configuring} visible={!hidden.includes('deepseek')}
        onVisibleChange={visible => toggleVisible('deepseek', visible)} />
      {deepseek?.balances.length ? <div className="codex-quota-rows">{deepseek.balances.map(item => <div className="codex-quota-row" key={item.currency}>
        <span>余额</span><span className="codex-quota-value">{formatCny(item.total_balance)}</span>
      </div>)}</div> : <p>{deepseekError || (snapshots.deepseek ? '未找到可用的 DeepSeek API Key' : '正在读取余额')}</p>}
      <Chart data={deepseekGraph} label={titles.deepseek} />
    </section>,
    hahamodel: <section className="codex-quota-panel" data-quota-card="hahamodel" id="quota-hahamodel">
      <QuotaHeader title={titles.hahamodel} href="https://hahamodel.com/profile" error={hahaError} hasData={!!haha?.available}
        configuring={configuring} visible={!hidden.includes('hahamodel')}
        onVisibleChange={visible => toggleVisible('hahamodel', visible)} />
      {haha?.available ? <div className="codex-quota-rows">
        {haha.balance != null && <div className="codex-quota-row">
          <span>余额</span>
          <QuotaHint text={tooltipLines(hahaLines)} label={`余额 ${hahaBalance}`} className="codex-quota-value">
            {hahaBalance}
          </QuotaHint>
        </div>}
        <div className="codex-quota-row">
          <span>累计已用</span><span className="codex-quota-value">{formatUsd(haha.used_total)}</span>
        </div>
      </div> : <p>{hahaError || (snapshots.hahamodel ? '尚未采集' : '正在读取余额')}</p>}
      {hahaDaily && <Suspense fallback={<p role="status">正在加载走势图</p>}>
        <HahaModelDailyChart days={haha.daily_usage ?? []} codehubErrors={haha.codehub_errors ?? []}
          label={`${titles.hahamodel}消耗图`} />
      </Suspense>}
    </section>,
  }

  return <>
    <div className="codex-quota-toolbar">
      <button type="button" className="codex-quota-config-button" aria-pressed={configuring}
        onClick={() => setConfiguring(current => !current)}>
        {configuring ? '完成' : '自定义'}
      </button>
    </div>
    {orderError && <p className="codex-quota-order-error" role="status">{orderError}</p>}
    {!configuring && displayOrder.length === 0 && <p className="codex-quota-empty">未选择展示卡片</p>}
    <div className={configuring ? 'codex-quota-grid is-configuring' : 'codex-quota-grid'} ref={gridRef}>
      {renderedOrder.map(id => <React.Fragment key={id}>{cards[id]}</React.Fragment>)}
    </div>
  </>
}
