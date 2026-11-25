import { formatChineseCompactNumber } from '@/utils/numberFormat'
import type { EastmoneyTradeWorkbench, EastmoneyTradeAdviceAction } from '@/api/eastmoney'

export const preferenceKey = 'codeyun.eastmoney.tradeWorkbench.preferences'

export type Market = 'SH' | 'SZ' | 'HK'
export type Target = { key: string; label: string; market: Market; symbol: string; name: string; startDate: string }
export const watchTargets: Target[] = [
  { key: 'robot_etf', label: 'SH.562500 机器人ETF华夏', market: 'SH', symbol: '562500', name: '机器人ETF华夏', startDate: '2024-01-01' },
  { key: 'robot_ph', label: 'SZ.159278 机器人PH', market: 'SZ', symbol: '159278', name: '机器人PH', startDate: '1990-01-01' },
  { key: 'kingsoft_cloud', label: 'HK.03896 金山云', market: 'HK', symbol: '03896', name: '金山云', startDate: '1990-01-01' },
  { key: 'xiaomi', label: 'HK.01810 小米集团', market: 'HK', symbol: '01810', name: '小米集团', startDate: '1990-01-01' },
]
export const mainPeriods = [
  ['intraday', '分时'], ['five_day', '五日'], ['daily', '日K'], ['weekly', '周K'], ['monthly', '月K'],
] as const
export const morePeriods = [
  ['minute_1', '1分钟'], ['minute_5', '5分钟'], ['minute_15', '15分钟'], ['minute_30', '30分钟'],
  ['minute_60', '60分钟'], ['minute_120', '120分钟'], ['quarterly', '季K'], ['yearly', '年K'],
] as const
export type Period = (typeof mainPeriods[number] | typeof morePeriods[number])[0]
export type MarketQuery = { target: Target; period: Period; adjust: string; startDate: string; endDate: string; refresh?: boolean }
type Inputs = { holdingQuantity?: number; holdingCostPrice?: number; holdingCurrentPrice?: number; accountTotalAsset?: number; accountCashAvailable?: number }
type Preferences = Inputs & { targetKey?: string; period?: Period; adjust?: string; startDate?: string; endDate?: string }
const legacyDates = new Set(['2025-08-12', '2020-05-08', '2018-07-09'])
const periods = [...mainPeriods, ...morePeriods]

export function periodLabel(period: Period) {
  return periods.find(([key]) => key === period)?.[1] ?? period
}

export function readPreferences(): Preferences {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(preferenceKey) || '{}')
    return value && typeof value === 'object' ? value as Preferences : {}
  } catch {
    return {}
  }
}

export function initialQuery(preference: Preferences): MarketQuery {
  const target = watchTargets.find(item => item.key === preference.targetKey) ?? watchTargets[0]
  const period = periods.some(([key]) => key === preference.period) ? preference.period! : 'intraday'
  const saved = preference.startDate
  return {
    target, period, adjust: ['qfq', 'hfq'].includes(preference.adjust ?? '') ? preference.adjust! : '',
    startDate: saved && !legacyDates.has(saved) && saved !== target.startDate ? saved : recentStart(period, target.startDate),
    endDate: preference.endDate || '',
  }
}

export function recentStart(period: Period, fallback: string) {
  const years = ({ daily: 1, weekly: 3, monthly: 10, quarterly: 20 } as Partial<Record<Period, number>>)[period]
  if (!years) return fallback
  const date = new Date()
  date.setFullYear(date.getFullYear() - years)
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function customTarget(market: Market, raw: string, name: string): Target | null {
  const text = raw.trim().toUpperCase()
  const prefix = text.match(/^(SH|SZ|HK)[\s.:-]*(.+)$/)
  const resolved = prefix ? prefix[1] as Market : market
  const code = (prefix?.[2] ?? text).replace(/[^0-9A-Z]/g, '')
  if (!code) return null
  const symbol = /^\d+$/.test(code) ? code.padStart(resolved === 'HK' ? 5 : 6, '0') : code
  const label = name.trim() || `${resolved}.${symbol}`
  return { key: 'custom', label, market: resolved, symbol, name: label, startDate: '1990-01-01' }
}

export function isIntraday(period: Period) {
  return period === 'intraday' || period === 'five_day' || period.startsWith('minute_')
}

export function intradayParams(period: Period) {
  return { period: period.startsWith('minute_') ? period.slice(7) : '1', day_count: period === 'five_day' ? 5 : 1 }
}

export function marketClosed(market: Market, date = new Date()) {
  const minutes = date.getHours() * 60 + date.getMinutes()
  const day = date.getDay()
  return day === 0 || day === 6 || (market === 'HK' ? minutes < 570 || minutes > 975 : minutes < 555 || minutes > 915)
}

const positive = (value: number | undefined) => typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : undefined
export function workbenchParams(target: Target, preference: Inputs) {
  return {
    candidate_pool: 'watchlist', holding_limit: 12, candidate_limit: 6, screen_limit: 20,
    focus_market: target.market, focus_symbol: target.symbol, focus_name: target.name,
    focus_quantity: positive(preference.holdingQuantity), focus_cost_price: positive(preference.holdingCostPrice),
    focus_current_price: positive(preference.holdingCurrentPrice), total_asset: positive(preference.accountTotalAsset),
    cash_available: positive(preference.accountCashAvailable),
  }
}

function percent(value: number | null | undefined) {
  return value != null && Number.isFinite(value) ? `${value.toFixed(0)}%` : '未设'
}

export function accountText(workbench?: EastmoneyTradeWorkbench | null) {
  const value = workbench?.account
  if (!value) return '等待账户资金约束'
  const cash = (amount: number | null | undefined) => amount != null && Number.isFinite(amount) ? formatChineseCompactNumber(amount) : '—'
  return `总资产 ${cash(value.total_asset)} · 可用现金 ${cash(value.cash_available)} · 单票上限 ${percent(value.max_single_position_percent)} · 首仓不超过现金 ${percent(value.first_lot_cash_percent)} / 资产 ${percent(value.first_lot_asset_percent)}`
}

const priority: Partial<Record<EastmoneyTradeAdviceAction, number>> = {
  risk_reduce: 100, sell_plan: 90, buy: 80, hold: 60, buy_watch: 40,
}
export function orderedHoldings(workbench?: EastmoneyTradeWorkbench | null) {
  return [...(workbench?.holdings ?? [])].sort((left, right) =>
    (priority[right.action] ?? 10) - (priority[left.action] ?? 10) ||
    (right.strategy_score ?? 0) - (left.strategy_score ?? 0),
  )
}
