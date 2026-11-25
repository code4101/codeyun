import type { EastmoneyTradeRecord } from '@/api/eastmoney'
import { formatCompactSignificant } from '@/utils/numberFormat'

export type SummarySortKey = 'security' | 'market' | 'buyAmount' | 'sellAmount' | 'totalFee' | 'feeRate'
export type SummarySort = { key: SummarySortKey; direction: 'ascending' | 'descending' }

export interface SecuritySummaryRow {
  key: string
  market: string
  securityCode: string
  securityName: string
  currency: string
  buyAmount: number
  sellAmount: number
  buyAmountInCny: number
  sellAmountInCny: number
  totalFee: number
  turnoverInCny: number
  missingSettlementRate: boolean
  latestTradeTime: string
}

export function displayText(value: string | null | undefined): string {
  return String(value ?? '').trim() || '—'
}

export function displayNumber(value: number | null, fallback = ''): string {
  if (value == null || !Number.isFinite(value)) return displayText(fallback)
  const sign = value < 0 ? '-' : ''
  const amount = Math.abs(value)
  if (amount >= 1e8) return `${sign}${formatCompactSignificant(amount / 1e8, 4)}亿`
  if (amount >= 1e4) return `${sign}${formatCompactSignificant(amount / 1e4, 4)}万`
  return `${sign}${formatCompactSignificant(amount, 4)}`
}

export function displayTime(row: EastmoneyTradeRecord): string {
  return [row.trade_date, row.trade_time].filter(Boolean).join(' ') || '—'
}

const markets: Record<string, string> = { HK: '港股', SH: '沪市', SZ: '深市' }
export function marketText(market: string): string {
  return markets[market] || displayText(market)
}

export function amountCurrency(row: EastmoneyTradeRecord): string {
  if (row.market === 'HK') return '港币'
  return row.currency && row.currency !== '-' ? row.currency : '人民币'
}

function amountInCny(row: EastmoneyTradeRecord): number | null {
  const amount = row.amount_value
  if (amount == null || !Number.isFinite(amount) || amount <= 0) return null
  if (row.market !== 'HK') return amount
  const rate = Number(row.raw_json?.['结算汇率'])
  return Number.isFinite(rate) && rate > 0 ? amount * rate : null
}

export function displayFeeRate(row: EastmoneyTradeRecord): string {
  const amount = amountInCny(row)
  return row.fee_value == null || !Number.isFinite(row.fee_value) || !amount
    ? '—' : `${formatCompactSignificant((row.fee_value / amount) * 100, 4)}%`
}

export function summaryRate(row: SecuritySummaryRow): number | null {
  return row.turnoverInCny > 0 && !row.missingSettlementRate ? (row.totalFee / row.turnoverInCny) * 2 : null
}

export function displaySummaryFeeRate(row: SecuritySummaryRow): string {
  const rate = summaryRate(row)
  return rate == null ? '—' : `${formatCompactSignificant(rate * 100, 4)}%`
}

export function regulationFee(row: EastmoneyTradeRecord): string {
  const raw = row.raw_json?.['交易规费'] ?? ''
  const numeric = Number(raw)
  return raw && Number.isFinite(numeric) ? displayNumber(numeric) : displayText(raw)
}

export function summarizeTrades(rows: EastmoneyTradeRecord[]): SecuritySummaryRow[] {
  const groups = new Map<string, SecuritySummaryRow>()
  for (const row of rows) {
    if (!row.security_code) continue
    const key = `${row.market}:${row.security_code}`
    let group = groups.get(key)
    if (!group) {
      group = {
        key, market: row.market, securityCode: row.security_code, securityName: row.security_name,
        currency: amountCurrency(row), buyAmount: 0, sellAmount: 0, buyAmountInCny: 0, sellAmountInCny: 0,
        totalFee: 0, turnoverInCny: 0, missingSettlementRate: false,
        latestTradeTime: [row.trade_date, row.trade_time].filter(Boolean).join(' '),
      }
      groups.set(key, group)
    }
    if (row.fee_value != null && Number.isFinite(row.fee_value)) group.totalFee += row.fee_value
    if (row.amount_value == null || !Number.isFinite(row.amount_value) || row.amount_value <= 0) continue
    const converted = amountInCny(row)
    if (converted == null) group.missingSettlementRate = true
    if (row.direction.includes('买')) {
      group.buyAmount += row.amount_value
      group.buyAmountInCny += converted ?? 0
    }
    if (row.direction.includes('卖')) {
      group.sellAmount += row.amount_value
      group.sellAmountInCny += converted ?? 0
    }
    group.turnoverInCny += converted ?? 0
  }
  return [...groups.values()]
}

export function sortSummary(rows: SecuritySummaryRow[], sort: SummarySort) {
  function valueFor(row: SecuritySummaryRow): number | string {
    switch (sort.key) {
      case 'security': return row.securityName
      case 'market': return marketText(row.market)
      case 'buyAmount': return row.buyAmountInCny
      case 'sellAmount': return row.sellAmountInCny
      case 'totalFee': return row.totalFee
      case 'feeRate': return summaryRate(row) ?? Number.NEGATIVE_INFINITY
    }
  }
  return [...rows].sort((left, right) => {
    const a = valueFor(left)
    const b = valueFor(right)
    const order = typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b), 'zh-CN')
    const securityTie = sort.key === 'security' ? left.securityCode.localeCompare(right.securityCode) : 0
    return (order || securityTie) * (sort.direction === 'ascending' ? 1 : -1) ||
      right.latestTradeTime.localeCompare(left.latestTradeTime) || left.key.localeCompare(right.key)
  })
}

export function securityOptions(rows: EastmoneyTradeRecord[]) {
  const options = new Map<string, string>()
  for (const row of rows) if (row.security_code) options.set(row.security_code, row.security_name)
  return [...options].map(([code, name]) => ({ code, name })).sort((a, b) =>
    a.name.localeCompare(b.name, 'zh-CN') || a.code.localeCompare(b.code),
  )
}
