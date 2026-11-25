import React, { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { exportEastmoneyQlibDataset, fetchEastmoneyQlibAnalysis, fetchEastmoneyTradeReport, fetchEastmoneyTradeWorkbench } from '@/api/eastmoney'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ChartControls, TargetControls } from './MarketControls'
import { TradeReport } from './TradeReport'
import { initialQuery, periodLabel, preferenceKey, readPreferences, recentStart, workbenchParams, type MarketQuery, type Target } from './tradeModel'
import { useMarketChart } from './useMarketChart'
import './trade.css'

const MarketChart = lazy(() => import('./MarketChart'))

export default function EastmoneyTrade({ account }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return session.token ? <TradeWorkspace key={account.getGeneration()} /> : null
}

function TradeWorkspace() {
  const [preferences] = useState(readPreferences)
  const [form, setForm] = useState(() => initialQuery(preferences))
  const [query, setQuery] = useState(form)
  const [watch, setWatch] = useState(form.target)
  const [scored, setScored] = useState<{ target: Target } | null>(null)
  const latest = useRef(form.target)
  useLayoutEffect(() => { latest.current = form.target }, [form.target])
  const chart = useMarketChart(query)
  const report = useCatalogResource(fetchEastmoneyTradeReport)
  const score = useCatalogAction()
  const readWorkbench = useCallback((signal: AbortSignal) => fetchEastmoneyTradeWorkbench({
    ...workbenchParams(form.target, preferences), refresh: scored?.target === form.target, _ts: Date.now(),
  }, signal), [form.target, preferences, scored])
  const workbench = useCatalogResource(readWorkbench)

  useEffect(() => {
    if (form.target.key === 'custom') return
    try {
      localStorage.setItem(preferenceKey, JSON.stringify({
        ...preferences, targetKey: form.target.key, period: form.period,
        adjust: form.adjust, startDate: form.startDate, endDate: form.endDate,
      }))
    } catch { /* optional browser preferences */ }
  }, [form, preferences])

  function load(next: MarketQuery) {
    setForm(next)
    setQuery({ ...next, refresh: false })
  }

  function loadTarget(target: Target) {
    setScored(null)
    load({ ...form, target, startDate: recentStart(form.period, target.startDate), endDate: '' })
  }

  function updateScore() {
    void score.run(async signal => {
      const exported = await exportEastmoneyQlibDataset({ refresh: true }, signal)
      signal.throwIfAborted()
      const target = latest.current
      await fetchEastmoneyQlibAnalysis({
        market: target.market, symbol: target.symbol, name: target.name, start_date: target.startDate, refresh: true,
      }, signal)
      signal.throwIfAborted()
      setScored({ target: latest.current })
      const failed = exported.items.length - exported.exported_count
      return `Qlib CSV 已导出 ${exported.exported_count} 个标的${failed > 0 ? `，${failed} 个标的失败` : ''}`
    })
  }

  const label = `${query.target.name} · ${periodLabel(query.period)}`
  return <main className="trade-workbench-page">
    <TargetControls target={form.target} watch={watch} selectWatch={target => { setWatch(target); loadTarget(target) }}
      preview={loadTarget} />
    <section className="trade-market-section">
      <header className="trade-actions"><h2>行情图</h2><strong>{label}</strong></header>
      <ChartControls form={form} loading={chart.loading} scoring={score.busy}
        setPeriod={period => load({ ...form, period, startDate: recentStart(period, form.target.startDate), endDate: '' })}
        setAdjust={adjust => load({ ...form, adjust })}
        setDate={(key, value) => setForm(current => ({ ...current, [key]: value }))}
        applyRange={full => load({ ...form, startDate: full ? form.target.startDate : recentStart(form.period, form.target.startDate), endDate: '' })}
        refresh={fill => setQuery({ ...form, refresh: fill })} updateScore={updateScore} />
      {chart.loading && <p role="status">正在读取行情</p>}
      {chart.error && <p role="alert">{chart.error}{' '}<button type="button" onClick={() => setQuery({ ...query })}>重试</button></p>}
      {chart.data?.notice && <p>{chart.data.notice}</p>}
      {score.error && <p role="alert">{score.error}</p>}
      {score.notice && <p role="status">{score.notice}</p>}
      {chart.data && chart.data.rows.length > 0 ? <Suspense fallback={<p role="status">正在加载行情图</p>}>
        <MarketChart data={chart.data} period={query.period} label={label} />
      </Suspense> : !chart.loading && !chart.error && !chart.data?.notice && <p>暂无行情数据</p>}
    </section>
    <TradeReport report={report.data} workbench={workbench.data} reportState={report} workbenchState={workbench} />
  </main>
}
