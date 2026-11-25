import React, { useState } from 'react'
import {
  customTarget, isIntraday, mainPeriods, morePeriods, watchTargets, type Market, type MarketQuery, type Period, type Target,
} from './tradeModel'

export function TargetControls({ target, watch, selectWatch, preview }: {
  target: Target; watch: Target; selectWatch: (target: Target) => void; preview: (target: Target) => void
}) {
  const [market, setMarket] = useState<Market>('SH')
  const [symbol, setSymbol] = useState('')
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  return <header className="trade-workbench-toolbar">
    <div className="trade-actions">
      <h1>股票操作建议</h1>
      <strong>{target.name}</strong><span>{target.market}.{target.symbol} · {target.key === 'custom' ? '临时标的' : '自选'}</span>
      {target.key === 'custom' && <button type="button" onClick={() => selectWatch(watch)}>返回自选</button>}
    </div>
    <div className="trade-actions">
      <label>当前标的 <select aria-label="观察标的" value={watch.key} onChange={event => {
        const next = watchTargets.find(item => item.key === event.currentTarget.value)
        if (next) selectWatch(next)
      }}>
        {watchTargets.map(item => <option key={item.key} value={item.key}>{item.label}</option>)}
      </select></label>
      <form className="trade-actions" onSubmit={event => {
        event.preventDefault()
        const next = customTarget(market, symbol, name)
        if (!next) { setError('先输入股票或 ETF 代码'); return }
        setError('')
        setMarket(next.market)
        setSymbol(next.symbol)
        preview(next)
      }}>
        <label>临时标的 <select aria-label="临时标的市场" value={market} onChange={event => setMarket(event.currentTarget.value as Market)}>
          <option value="SH">沪</option><option value="SZ">深</option><option value="HK">港</option>
        </select></label>
        <input aria-label="代码" className="trade-symbol" value={symbol} placeholder="代码" onChange={event => setSymbol(event.currentTarget.value)} />
        <input aria-label="名称可选" className="trade-symbol" value={name} placeholder="名称可选" onChange={event => setName(event.currentTarget.value)} />
        <button type="submit">查看</button>
      </form>
    </div>
    {error && <p role="alert">{error}</p>}
  </header>
}

export function ChartControls({ form, loading, scoring, setPeriod, setAdjust, setDate, applyRange, refresh, updateScore }: {
  form: MarketQuery; loading: boolean; scoring: boolean; setPeriod: (period: Period) => void; setAdjust: (adjust: string) => void
  setDate: (key: 'startDate' | 'endDate', date: string) => void; applyRange: (full: boolean) => void
  refresh: (fill: boolean) => void; updateScore: () => void
}) {
  const intraday = isIntraday(form.period)
  return <div className="trade-actions">
    <div role="group" className="trade-actions" aria-label="行情周期">
      {mainPeriods.map(([key, label]) => <button key={key} type="button" aria-pressed={form.period === key}
        onClick={() => setPeriod(key)}>{label}</button>)}
    </div>
    <select aria-label="更多周期" value={morePeriods.some(([key]) => key === form.period) ? form.period : ''}
      onChange={event => { if (event.currentTarget.value) setPeriod(event.currentTarget.value as Period) }}>
      <option value="" disabled>更多</option>{morePeriods.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select>
    {!intraday && <>
      <select aria-label="复权类型" value={form.adjust} onChange={event => setAdjust(event.currentTarget.value)}>
        <option value="">不复权</option><option value="qfq">前复权</option><option value="hfq">后复权</option>
      </select>
      <label>开始 <input aria-label="开始日期" type="date" value={form.startDate} onChange={event => setDate('startDate', event.currentTarget.value)} /></label>
      <label>结束 <input aria-label="结束日期" type="date" value={form.endDate} onChange={event => setDate('endDate', event.currentTarget.value)} /></label>
      <button type="button" onClick={() => applyRange(false)}>最近区间</button>
      <button type="button" onClick={() => applyRange(true)}>完整历史</button>
    </>}
    <button type="button" disabled={scoring} onClick={updateScore}>{scoring ? '正在更新评分' : '更新评分'}</button>
    <button type="button" disabled={loading} onClick={() => refresh(false)}>{intraday ? '加载分时' : '加载行情'}</button>
    {intraday && <button type="button" disabled={loading} onClick={() => refresh(true)}>补分时</button>}
  </div>
}
