import type {
  EastmoneyCalculatorItem, EastmoneyCalculatorTarget, EastmoneyCalculatorTrade, EastmoneyCalculatorWorkspace,
  EastmoneyTradeRecord,
} from '@/api/eastmoney'
import { formatCompactSignificant } from '@/utils/numberFormat'
import { summaryRate, summarizeTrades } from '../history/historyModel'

export const legacyKey = 'notes.eastmoney.priceCalculators.v1'
export const multipliers = [80, 85, 90, 95, 100, 105, 110, 115, 120] as const
export type Quote = { price: number; updateTime: string; fetchedAt: number }

export function createId() {
  return globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`
}

export function targetKey(target: Pick<EastmoneyCalculatorTarget, 'market' | 'symbol'>) {
  return `${target.market}.${target.symbol}`
}

type LegacyCalculator = {
  id?: string; label?: string; basePrice?: string
  trades?: Array<Partial<EastmoneyCalculatorTrade>>
}

export function legacyCalculators(raw: string | null, workspace: EastmoneyCalculatorWorkspace): EastmoneyCalculatorItem[] {
  let stored: unknown
  try { stored = raw ? JSON.parse(raw) : [] } catch { return [] }
  if (!Array.isArray(stored)) return []
  const result = new Map<string, EastmoneyCalculatorItem>()
  for (const old of stored as LegacyCalculator[]) {
    const label = old?.label
    if (typeof label !== 'string') continue
    const key = label.includes('小米') ? 'HK.01810' : label.includes('金山云') ? 'HK.03896' : label.includes('机器人') ? 'SZ.159278' : ''
    const target = workspace.targets.find(item => targetKey(item) === key)
    if (!target) continue
    const trades = Array.isArray(old.trades) ? old.trades.flatMap((trade): EastmoneyCalculatorTrade[] => {
      if (!trade || typeof trade.time !== 'string' || typeof trade.price !== 'string' || typeof trade.quantity !== 'string') return []
      return [{
        id: typeof trade.id === 'string' && trade.id ? trade.id : createId(),
        time: trade.time, price: trade.price, quantity: trade.quantity,
        source_record_id: typeof trade.source_record_id === 'string' ? trade.source_record_id : '',
      }]
    }) : []
    const previous = result.get(key)
    result.set(key, {
      ...target, id: previous?.id ?? (typeof old.id === 'string' && old.id ? old.id : createId()),
      base_price: previous?.base_price ?? (typeof old.basePrice === 'string' ? old.basePrice : ''),
      trades: mergeTrades(previous?.trades ?? workspace.history_by_target[key] ?? [], trades),
    })
  }
  return [...result.values()]
}

function mergeTrades(imported: EastmoneyCalculatorTrade[], manual: EastmoneyCalculatorTrade[]) {
  const sources = new Set(imported.map(trade => trade.source_record_id).filter(Boolean))
  const valueKey = (trade: EastmoneyCalculatorTrade) => `${trade.time}|${trade.price}|${trade.quantity}`
  const values = new Set(imported.map(valueKey))
  const ids = new Set(imported.map(trade => trade.id))
  const result = [...imported]
  for (const trade of manual) {
    if (sources.has(trade.source_record_id) || values.has(valueKey(trade)) || ids.has(trade.id)) continue
    ids.add(trade.id)
    result.push(trade)
  }
  return result.sort((a, b) => b.time.localeCompare(a.time))
}

export function parsePrice(value: string) {
  const match = value.trim().match(/^(\d+)(?:\.(\d*))?$/)
  return match ? { decimals: match[2]?.length ?? 0, scaledValue: BigInt(`${match[1]}${match[2] ?? ''}`) } : null
}

export function formatScaledPrice(base: ReturnType<typeof parsePrice>, multiplier: number) {
  if (!base) return '—'
  const rounded = (base.scaledValue * BigInt(multiplier) + 50n) / 100n
  if (base.decimals === 0) return rounded.toString()
  const scale = 10n ** BigInt(base.decimals)
  return `${rounded / scale}.${(rounded % scale).toString().padStart(base.decimals, '0')}`
}

export function priceMarker(item: EastmoneyCalculatorItem, quote?: Quote, rate?: number | null) {
  const base = Number(item.base_price)
  if (!quote || !Number.isFinite(base) || base <= 0) return null
  const ratio = quote.price / base
  const position = Math.min(1, Math.max(0, (ratio - .8) / .4))
  const isFund = (item.market === 'SZ' && /^(15|16)/.test(item.symbol)) || (item.market === 'SH' && /^(50|51|52|56|58)/.test(item.symbol))
  const decimals = isFund ? 3 : 2
  const tick = 10 ** -decimals
  const rawFeeGap = rate ? quote.price * rate : 0
  const feeGap = rawFeeGap > 0 ? Math.ceil(rawFeeGap / tick - 1e-12) * tick : 0
  const tooltip = `行情时间：${quote.updateTime || '未知'}`
  return {
    left: `${5.5 + position * 89}%`, price: quote.price.toFixed(decimals),
    boundary: ratio < .8 ? 'left' : ratio > 1.2 ? 'right' : undefined,
    title: rate ? `${tooltip}\n来回手续费价差：${quote.price} × ${formatCompactSignificant(rate * 100, 4)}%` : tooltip,
    feeGap: feeGap > 0 ? feeGap.toFixed(decimals) : '',
  }
}

export function indexHistory(rows: EastmoneyTradeRecord[]) {
  const trades = new Map<string, EastmoneyTradeRecord[]>()
  for (const trade of rows) {
    if (!trade.security_code) continue
    const key = targetKey({ market: trade.market, symbol: trade.security_code })
    if (!trades.has(key)) trades.set(key, [])
    trades.get(key)?.push(trade)
  }
  // The server provides newest-first trade pages.
  return { trades, rates: new Map(summarizeTrades(rows).map(row => [
    targetKey({ market: row.market, symbol: row.securityCode }), summaryRate(row),
  ] as const)) }
}
