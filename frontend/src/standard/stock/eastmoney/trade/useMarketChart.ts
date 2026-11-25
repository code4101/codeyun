import { useEffect, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import {
  fetchEastmoneyAkshareHistory, fetchEastmoneyAkshareIntraday,
  type EastmoneyAkshareHistoryItem, type EastmoneyAkshareIntradayItem,
} from '@/api/eastmoney'
import { intradayParams, isIntraday, marketClosed, periodLabel, type MarketQuery } from './tradeModel'

export type MarketChartData =
  | { kind: 'intraday'; rows: EastmoneyAkshareIntradayItem[]; notice: string }
  | { kind: 'history'; rows: EastmoneyAkshareHistoryItem[]; notice: string }

async function read(query: MarketQuery, refresh: boolean, signal: AbortSignal): Promise<MarketChartData> {
  const { period, target, adjust, startDate, endDate } = query
  const instrument = { market: target.market, symbol: target.symbol, name: target.name }
  if (!isIntraday(period)) {
    const result = await fetchEastmoneyAkshareHistory({
      ...instrument, period, adjust, start_date: startDate.slice(0, 10), end_date: endDate.slice(0, 10), refresh: false,
    }, signal)
    return { kind: 'history', rows: result.items ?? [], notice: result.error ?? '' }
  }
  const result = await fetchEastmoneyAkshareIntraday({ ...instrument, ...intradayParams(period), refresh }, signal)
  const rows = result.items ?? []
  const label = periodLabel(period)
  const closed = marketClosed(target.market)
  const displayDate = result.display_trade_date || result.trade_date
  const targetDate = result.target_trade_date || result.trade_date
  let notice = result.error || ''
  if (!notice && rows.length && (closed || result.provider === 'market-data')) {
    notice = `当前休市或未开盘，显示${displayDate ? ` ${displayDate} 的` : '最近交易日的'}${label}数据`
  } else if (!rows.length) {
    if (notice) notice = `${label}${notice.includes('本地暂无') || notice.includes('补分时失败') ? '' : refresh ? '补分时失败：' : '获取失败：'}${notice}`
    else if (closed) notice = `${label}本地暂无${targetDate ? ` ${targetDate} ` : ''}已持久化数据`
    else notice = `${label}暂无数据`
  }
  return { kind: 'intraday', rows, notice }
}

export function useMarketChart(query: MarketQuery) {
  const [snapshot, setSnapshot] = useState<{ query: MarketQuery; data: MarketChartData | null; error: string } | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let timer: number | undefined
    let last: MarketChartData | null = null
    async function load(refresh: boolean) {
      try {
        const data = await read(query, refresh, signal)
        if (signal.aborted) return
        last = data
        setSnapshot({ query, data, error: '' })
      } catch (error) {
        if (!signal.aborted) setSnapshot({ query, data: last, error: errorMessage(error) })
      } finally {
        if (!signal.aborted && last?.kind === 'intraday' && last.rows.length) {
          timer = window.setTimeout(() => void load(false), 60_000)
        }
      }
    }
    void load(Boolean(query.refresh))
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [query])
  return snapshot?.query === query ? { ...snapshot, loading: false } : { data: null, error: '', loading: true }
}
