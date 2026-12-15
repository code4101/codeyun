import React, { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { fetchQuotaCardLayout, saveQuotaCardLayout } from '@/api/codexSetup'
import { formatChineseCompactNumber } from '@/utils/numberFormat'
import { formatUsd } from '@/utils/money'
import { useControlledSortable } from '@/utils/useControlledSortable'
import type { LineChartData } from './chartTypes'
import type { OpenCodeUsageAccount } from '@/lib/lingnet/quota/types'
import {
  buildCodexGraph, buildDeepSeekGraph, buildOpenAiGraph, buildOpenCodeGraph, buildOriginGraph,
  chartNotes, notesLines, resolveCodexWindowKey, type TooltipLine,
} from './quotaGraphs'
import { QuotaHint, Windows, formatStamp, tooltipLines } from './QuotaWindows'
import { hiddenWindowLabels, togglePaceVisibility, withoutHiddenWindowPaces } from './paceVisibility'
import type { useQuotaSnapshots } from './useQuotaSnapshots'

const QuotaLineChart = lazy(() => import('./QuotaLineChart'))
const HahaModelDailyChart = lazy(() => import('./HahaModelDailyChart'))
const titles = {
  openai: 'OpenAI', codex: '账号', openaiApi: 'API', origin: 'OriginCoder',
  opencode: 'OpenCode', deepseek: 'DeepSeek', hahamodel: 'HahaModel',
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

const OPENAI_PARTS = ['openai:codex', 'openai:api'] as const

/** A hidden id is either a whole provider row or one of its columns. */
function isHiddenId(value: string) {
  return (QUOTA_CARDS as readonly string[]).includes(value)
    || (OPENAI_PARTS as readonly string[]).includes(value)
    || value.startsWith('opencode:')
}

function normalizeHidden(value: unknown): string[] {
  const items = Array.isArray(value) ? value : []
  return [...new Set(items.filter((item): item is string =>
    typeof item === 'string' && isHiddenId(item)))]
}

function wholeNumber(value: number) {
  // Project convention: no thousands separators; use 万/亿 units with four
  // significant digits when the amount reaches those thresholds.
  return formatChineseCompactNumber(Math.trunc(value))
}

function parseMoney(value?: string) {
  const match = (value ?? '').replace(/,/g, '').match(/-?\d+(?:\.\d+)?/)
  return match ? Number(match[0]) : null
}

function formatCny(value: string) {
  const amount = parseMoney(value)
  if (amount == null) return `¥${value}`
  return `${amount < 0 ? '-' : ''}¥${wholeNumber(Math.abs(amount))}`
}

function Chart({ data, label }: { data: LineChartData | null; label: string }) {
  return data && <Suspense fallback={<p role="status">正在加载走势图</p>}>
    <QuotaLineChart data={data} label={`${label}走势图`} />
  </Suspense>
}

function External({ href, className, children }: { href: string; className?: string; children: React.ReactNode }) {
  return <a href={href} className={className} target="_blank" rel="noopener noreferrer">{children}</a>
}

function QuotaStatusHint({ error, hasData }: { error: string; hasData: boolean }) {
  return <span className="codex-quota-status-hint">
    <QuotaHint text={error} label={error} className={`codex-quota-status-dot ${hasData ? 'is-warning' : ''}`}>
      <span aria-hidden="true" />
    </QuotaHint>
  </span>
}

function QuotaHeader({ title, href, error, hasData, visible, onVisibleChange, children }: {
  title: string; href: string; error?: string; hasData?: boolean
  visible?: boolean; onVisibleChange?(visible: boolean): void; children?: React.ReactNode
}) {
  return <header className="codex-quota-heading">
    <div className="codex-quota-heading-main">
      <span className="codex-quota-grip" aria-hidden="true" title="按住拖动调整卡片顺序">⠿</span>
      <h2><External href={href}>{title}</External></h2>
      {error && <QuotaStatusHint error={error} hasData={!!hasData} />}
      <div className="codex-quota-heading-actions">
        {children}
        {onVisibleChange && <label className="codex-quota-visible" title="在页面中显示">
          <input type="checkbox" checked={visible ?? true} aria-label={`显示 ${title}`}
            onChange={event => onVisibleChange(event.target.checked)} />
          <span>显示</span>
        </label>}
      </div>
    </div>
  </header>
}

/** Column-level switch; the row-level switch above still hides the whole panel. */
function SubsectionVisible({ visible, label, onVisibleChange }: {
  visible: boolean
  label: string
  onVisibleChange(visible: boolean): void
}) {
  return <label className="codex-quota-visible" title="在页面中显示">
    <input type="checkbox" checked={visible} aria-label={`显示 ${label}`}
      onChange={event => onVisibleChange(event.target.checked)} />
    <span>显示</span>
  </label>
}

const OPEN_CODE_LOGIN: Record<string, string> = { go1: 'google', go2: 'github' }

function openCodeAccountName(account: OpenCodeUsageAccount, index: number) {
  const suffix = account.label.match(/go\s*(\d+)/i)?.[1]
  const key = `go${suffix ?? index + 1}`
  const login = OPEN_CODE_LOGIN[key]
  return login ? `${key} ${login}` : account.label || 'OpenCode Go'
}

function openCodeAccountId(account: OpenCodeUsageAccount) {
  return `opencode:${account.credential_id || account.label}`
}

/** One OpenCode Go login = one quota branch. Go1 (Google) and Go2 (GitHub)
 *  keep their own windows, histories, stale state and pace toggles. */
function OpenCodeSubsection({ account, name, visible, onVisibleChange,
  hiddenPaces, onTogglePace, now }: {
  account: OpenCodeUsageAccount
  name: string
  visible: boolean
  onVisibleChange(visible: boolean): void
  hiddenPaces: ReadonlySet<string>
  onTogglePace(card: string, label: string): void
  now: number
}) {
  const cardKey = openCodeAccountId(account)
  const graph = useMemo(() => buildOpenCodeGraph(account), [account])
  const notes = chartNotes(graph)
  const lastSuccess = account.last_success_at || account.observed_at || ''
  const successAt = Date.parse(lastSuccess)
  const stale = Number.isFinite(successAt)
    && (Date.parse(account.last_error_at ?? '') > successAt || now - successAt > 2 * 60 * 60 * 1000)
  const error = stale
    ? `${account.last_error || account.error || '最近两小时没有采集成功'}；数据停在 ${formatStamp(lastSuccess)}`
    : account.error || ''
  const hidden = useMemo(() => hiddenWindowLabels(hiddenPaces, cardKey), [hiddenPaces, cardKey])
  const displayGraph = useMemo(() => withoutHiddenWindowPaces(graph, hidden), [graph, hidden])
  const canToggle = (label: string) =>
    !!graph?.paces?.some(pace => pace.showFloor && pace.label.startsWith(label))
  return <div className="codex-quota-subsection" id={`quota-opencode-${account.credential_id || 'default'}`}>
    <div className="codex-quota-subheading">
      <h3><External href="https://opencode.ai/zh/go">{name}</External></h3>
      {error && <QuotaStatusHint error={error} hasData={!!account.windows.length} />}
      <div className="codex-quota-subheading-tail">
        {!!account.windows.length && <Windows windows={account.windows} notes={notes}
          isPaceHidden={label => hidden.has(label)}
          isPaceToggleable={canToggle}
          onTogglePace={label => onTogglePace(cardKey, label)} />}
        <SubsectionVisible visible={visible} label={name} onVisibleChange={onVisibleChange} />
      </div>
    </div>
    {!account.windows.length && <p>{error || '未找到 OpenCode Go 凭证'}</p>}
    <Chart data={displayGraph} label={name} />
  </div>
}

export function QuotaPanels({ snapshots, now }: {
  snapshots: ReturnType<typeof useQuotaSnapshots>['snapshots']; now: number
}) {
  const codex = snapshots.codex?.value
  const [codexWindowKey, setCodexWindowKey] = useState<string | null>(null)
  const openai = snapshots.openai?.value
  const origin = snapshots.origin?.value
  const originAmount = parseMoney(origin?.text)
  const originBalance = origin?.text
    ? originAmount != null
      ? `$${wholeNumber(originAmount)}${origin.total_budget != null ? ` / ${wholeNumber(origin.total_budget)}` : ''}`
      : origin.text
    : undefined
  const opencode = snapshots.opencode?.value
  const opencodeAccounts = opencode?.accounts ?? []
  const deepseek = snapshots.deepseek?.value
  const haha = snapshots.hahamodel?.value
  const codexError = snapshots.codex?.error || codex?.error
  const openaiError = snapshots.openai?.error || openai?.error
  const originError = snapshots.origin?.error || origin?.error
  const deepseekError = snapshots.deepseek?.error || deepseek?.error
  const hahaError = haha?.available && haha.stale ? '历史快照' : snapshots.hahamodel?.error || haha?.error
  const opencodeError = snapshots.opencode?.error || opencode?.error || ''
  const activeCodexWindowKey = useMemo(
    () => resolveCodexWindowKey(codex, codexWindowKey), [codex, codexWindowKey])
  const codexGraph = useMemo(
    () => buildCodexGraph(codex, activeCodexWindowKey), [codex, activeCodexWindowKey])
  const openaiGraph = useMemo(() => buildOpenAiGraph(openai), [openai])
  const deepseekGraph = useMemo(() => buildDeepSeekGraph(deepseek), [deepseek])
  const originGraph = useMemo(() => buildOriginGraph(origin), [origin])
  const codexNotes = chartNotes(codexGraph)
  const openaiNotes = chartNotes(openaiGraph)
  const openaiTooltipLines = notesLines(openaiNotes)
  const originNotes = chartNotes(originGraph)
  const originPaceTone = originNotes.paces[0]?.color
  const originTooltipLines: TooltipLine[] = [
    ...notesLines(originNotes),
    ...(origin?.weekly_allowance != null
      ? [{ text: `每周理论预算 ${formatUsd(origin.weekly_allowance)}`, color: originPaceTone }]
      : []),
  ]
  const [order, setOrder] = useState<QuotaCardId[]>(() => [...QUOTA_CARDS])
  const [hidden, setHidden] = useState<string[]>([])
  const [configuring, setConfiguring] = useState(false)
  const [hiddenPaces, setHiddenPaces] = useState<Set<string>>(() => new Set())
  const [orderError, setOrderError] = useState('')
  const gridRef = useRef<HTMLDivElement>(null)
  const hahaVisible = !!haha?.available
  const availableOrder = order.filter(id => id !== 'hahamodel' || hahaVisible)
  // Every block owns its switch. A row survives only while one of its blocks
  // is visible; hiding the last block hides the row itself.
  const rowBlocks = (id: QuotaCardId): string[] => id === 'openai' ? [...OPENAI_PARTS]
    : id === 'opencode' ? opencodeAccounts.map(openCodeAccountId) : [id]
  const rowVisible = (id: QuotaCardId) => !hidden.includes(id)
    && (rowBlocks(id).length === 0 || rowBlocks(id).some(block => !hidden.includes(block)))
  const blockVisible = (rowId: QuotaCardId, blockId: string) =>
    !hidden.includes(rowId) && !hidden.includes(blockId)
  const displayOrder = availableOrder.filter(rowVisible)
  const renderedOrder = configuring ? availableOrder : displayOrder
  const togglePace = (card: string, label: string) => setHiddenPaces(current =>
    togglePaceVisibility(current, card, label))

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
  const toggleHidden = (id: string, visible: boolean) => {
    const rowId = id.split(':')[0]
    let nextHidden: string[]
    if (!visible) nextHidden = [...new Set([...hidden, id])]
    else if (rowId === id) nextHidden = hidden.filter(item => item !== id)
    else {
      // Re-enabling one block of a legacy row-hidden preference keeps the
      // other blocks hidden instead of revealing the whole row.
      const siblings = rowBlocks(rowId as QuotaCardId)
      nextHidden = hidden.filter(item => item !== id && item !== rowId)
      if (hidden.includes(rowId)) {
        nextHidden = [...nextHidden, ...siblings.filter(block => block !== id
          && !nextHidden.includes(block))]
      }
    }
    setHidden(nextHidden)
    void saveQuotaCardLayout({ order, hidden: nextHidden })
      .then(() => setOrderError(''))
      .catch(() => setOrderError('卡片布局保存失败，刷新后会恢复上次保存的布局'))
  }
  const toggleVisible = (id: QuotaCardId, visible: boolean) => toggleHidden(id, visible)
  useControlledSortable(gridRef, configuring && availableOrder.length > 1,
    '[data-quota-card]', moveCard, 'is-dragging', '.codex-quota-grip')

  const openaiBalance = openai?.balance == null ? '—' : formatUsd(openai.balance)
  const hahaBalance = haha?.balance == null ? '—' : formatUsd(haha.balance)
  const hahaLines: TooltipLine[] = haha?.observed_at ? [{
    text: haha.stale ? `数据停在 ${formatStamp(haha.observed_at)}` : `采集于 ${formatStamp(haha.observed_at)}`,
  }] : []
  const hahaDaily = !!haha?.available && (!!haha.daily_usage?.length || !!haha.codehub_errors?.length)

  const cards: Record<QuotaCardId, React.ReactNode> = {
    openai: <section className="codex-quota-panel" data-quota-card="openai" id="quota-openai">
      <QuotaHeader title={titles.openai} href="https://chatgpt.com/codex/cloud/settings/analytics#usage">
        <External href="https://status.openai.com/" className="codex-quota-status-link">OpenAI 状态 ↗</External>
      </QuotaHeader>
      <div className="codex-quota-columns">
        {(configuring || blockVisible('openai', 'openai:codex')) && <div className="codex-quota-subsection" id="quota-codex">
          <div className="codex-quota-subheading">
            <h3><External href="https://chatgpt.com/codex/cloud/settings/analytics#usage">{titles.codex}</External></h3>
            {codexError && <QuotaStatusHint error={codexError} hasData={!!codex?.groups.length || !!snapshots.codex} />}
            <div className="codex-quota-subheading-tail">
              {!!codex?.groups.length && <div className="codex-quota-values">
                {codex.groups.map(group => <Windows key={group.id}
                  windows={group.windows.map(window => {
                    const minutes = (window as { window_minutes?: number }).window_minutes
                    return { ...window, key: minutes ? `${group.id}:${minutes}` : undefined }
                  })}
                  notes={codexNotes}
                  activeWindowKey={activeCodexWindowKey}
                  onSelectWindow={setCodexWindowKey} />)}
              </div>}
              <SubsectionVisible visible={blockVisible('openai', 'openai:codex')}
                label={titles.codex} onVisibleChange={visible => toggleHidden('openai:codex', visible)} />
            </div>
          </div>
          {!codex?.groups.length && <p>{codexError || (snapshots.codex ? '暂无数据' : '正在读取')}</p>}
          <Chart key={activeCodexWindowKey ?? 'codex'} data={codexGraph} label="Codex 账号额度" />
        </div>}
        {(configuring || blockVisible('openai', 'openai:api')) && <div className="codex-quota-subsection" id="quota-openai-api">
          <div className="codex-quota-subheading">
            <h3><External href="https://platform.openai.com/settings/organization/billing/overview">{titles.openaiApi}</External></h3>
            {openaiError && <QuotaStatusHint error={openaiError} hasData={!!openai?.available || !!snapshots.openai} />}
            <div className="codex-quota-subheading-tail">
              {openai?.available && (openaiTooltipLines.length
                ? <QuotaHint text={tooltipLines(openaiTooltipLines)}
                  label={`${titles.openaiApi} ${openaiBalance}`} className="codex-quota-balance">
                  {openaiBalance}
                </QuotaHint>
                : <span className="codex-quota-balance">{openaiBalance}</span>)}
              <SubsectionVisible visible={blockVisible('openai', 'openai:api')}
                label={titles.openaiApi} onVisibleChange={visible => toggleHidden('openai:api', visible)} />
            </div>
          </div>
          {!openai?.available && <p>{snapshots.openai ? '暂无数据' : '正在读取'}</p>}
          <Chart data={openaiGraph} label="OpenAI API" />
        </div>}
      </div>
    </section>,
    origin: <section className="codex-quota-panel" data-quota-card="origin">
      <QuotaHeader title={titles.origin} href="https://origincoder.com/keys" error={originError} hasData={!!origin?.text}
        visible={!hidden.includes('origin')}
        onVisibleChange={visible => toggleVisible('origin', visible)}>
        {origin?.text && <QuotaHint text={tooltipLines(originTooltipLines)} label={`${titles.origin} ${originBalance}`}
          className="codex-quota-value">
            {originBalance}
        </QuotaHint>}
      </QuotaHeader>
      {(originError || !origin?.text) && <p>{originError || (snapshots.origin ? '尚未采集' : '正在读取')}</p>}
      <Chart data={originGraph} label={titles.origin} />
    </section>,
    opencode: <section className="codex-quota-panel" data-quota-card="opencode" id="quota-opencode">
      <QuotaHeader title={titles.opencode} href="https://opencode.ai/zh/go" hasData={opencodeAccounts.length > 0} />
      {opencodeAccounts.length ? <div className="codex-quota-columns">
        {opencodeAccounts.map((account, index) => {
          const visible = blockVisible('opencode', openCodeAccountId(account))
          if (!configuring && !visible) return null
          return <OpenCodeSubsection key={account.credential_id || account.resource || account.label}
            account={account} name={openCodeAccountName(account, index)}
            visible={visible}
            onVisibleChange={next => toggleHidden(openCodeAccountId(account), next)}
            hiddenPaces={hiddenPaces} onTogglePace={togglePace} now={now} />
        })}
      </div> : <p>{opencodeError || (snapshots.opencode ? '未找到 OpenCode Go 凭证' : '正在读取')}</p>}
    </section>,
    deepseek: <section className="codex-quota-panel" data-quota-card="deepseek" id="quota-deepseek">
      <QuotaHeader title={titles.deepseek} href="https://platform.deepseek.com/usage" error={deepseekError} hasData={!!deepseek?.balances.length}
        visible={!hidden.includes('deepseek')}
        onVisibleChange={visible => toggleVisible('deepseek', visible)}>
        {!!deepseek?.balances.length && <div className="codex-quota-values">
          {deepseek.balances.map(item => <span className="codex-quota-value" key={item.currency}>{formatCny(item.total_balance)}</span>)}
        </div>}
      </QuotaHeader>
      {!deepseek?.balances.length && <p>{deepseekError || (snapshots.deepseek ? '未找到可用的 DeepSeek API Key' : '正在读取')}</p>}
      <Chart data={deepseekGraph} label={titles.deepseek} />
    </section>,
    hahamodel: <section className="codex-quota-panel" data-quota-card="hahamodel" id="quota-hahamodel">
      <QuotaHeader title={titles.hahamodel} href="https://hahamodel.com/profile" error={hahaError} hasData={!!haha?.available}
        visible={!hidden.includes('hahamodel')}
        onVisibleChange={visible => toggleVisible('hahamodel', visible)}>
        {haha?.balance != null && <QuotaHint text={tooltipLines(hahaLines)} label={`${titles.hahamodel} ${hahaBalance}`}
          className="codex-quota-value">
            {hahaBalance}
        </QuotaHint>}
      </QuotaHeader>
      {haha?.available ? <div className="codex-quota-rows">
        <div className="codex-quota-row">
          <span>累计已用</span><span className="codex-quota-value">{formatUsd(haha.used_total)}</span>
        </div>
      </div> : <p>{hahaError || (snapshots.hahamodel ? '尚未采集' : '正在读取')}</p>}
      {hahaDaily && <Suspense fallback={<p role="status">正在加载走势图</p>}>
        <HahaModelDailyChart days={haha.daily_usage ?? []} codehubErrors={haha.codehub_errors ?? []}
          label={`${titles.hahamodel}消耗图`} />
      </Suspense>}
    </section>,
  }

  return <>
    <div className="codex-quota-toolbar">
      <button type="button" className="codex-quota-config-button" aria-pressed={configuring}
        title={configuring ? '完成布局调整' : '拖拽排序，勾选显示或隐藏卡片'}
        onClick={() => setConfiguring(current => !current)}>
        {configuring ? '完成' : '调整布局'}
      </button>
    </div>
    {orderError && <p className="codex-quota-order-error" role="status">{orderError}</p>}
    {!configuring && displayOrder.length === 0 && <p className="codex-quota-empty">未选择展示卡片</p>}
    <div className={configuring ? 'codex-quota-grid is-configuring' : 'codex-quota-grid'} ref={gridRef}>
      {renderedOrder.map(id => <React.Fragment key={id}>{cards[id]}</React.Fragment>)}
    </div>
  </>
}
