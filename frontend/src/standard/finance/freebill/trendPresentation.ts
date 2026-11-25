import type {
  FreebillMonthlyTrendItem,
  FreebillStandardDirection,
  FreebillStandardNature,
  FreebillTrendGranularity,
} from '@/api/freebill'

export interface FreebillTrendView {
  target: HTMLDivElement
  items: FreebillMonthlyTrendItem[]
  granularity: FreebillTrendGranularity
  nature: FreebillStandardNature
}

export const FREEBILL_TREND_NATURES: FreebillStandardNature[] = ['常规', '借贷', '理财', '转账', '流水']
export const FREEBILL_TREND_GRANULARITIES: Array<{ label: string; value: FreebillTrendGranularity }> = [
  { label: '日', value: 'day' },
  { label: '周', value: 'week' },
  { label: '月', value: 'month' },
  { label: '年', value: 'year' },
]
export const FREEBILL_TREND_UNIT_LABELS: Record<FreebillTrendGranularity, string> = {
  day: '天',
  week: '周',
  month: '月',
  year: '年',
}

export const FREEBILL_NATURE_DIRECTION_COLORS: Record<FreebillStandardNature, Record<FreebillStandardDirection, string>> = {
  常规: { 支出: '#f8cbc5', 收支: '#cbd5e1', 收入: '#df8a82' },
  借贷: { 支出: '#f4dba5', 收支: '#cbd5e1', 收入: '#d49a48' },
  理财: { 支出: '#d7cbf2', 收支: '#cbd5e1', 收入: '#9b85cf' },
  转账: { 支出: '#a9ded8', 收支: '#cbd5e1', 收入: '#62aaa2' },
  流水: { 支出: '#d7dee8', 收支: '#c5ceda', 收入: '#d7dee8' },
}

export function formatSignificantUnitNumber(value: number, significantDigits = 4) {
  if (!Number.isFinite(value)) return '0'
  const normalized = Object.is(value, -0) ? 0 : value
  const sign = normalized < 0 ? '-' : ''
  const absValue = Math.abs(normalized)
  if (absValue >= 100000000) {
    return `${sign}${formatSignificantDigits(absValue / 100000000, significantDigits)}亿`
  }
  if (absValue >= 10000) {
    return `${sign}${formatSignificantDigits(absValue / 10000, significantDigits)}万`
  }
  return `${sign}${formatSignificantDigits(absValue, significantDigits, false)}`
}

function formatSignificantDigits(value: number, significantDigits: number, useGrouping = true) {
  if (!Number.isFinite(value) || value === 0) return '0'
  const decimalDigits = Math.max(0, significantDigits - Math.floor(Math.log10(Math.abs(value))) - 1)
  return value.toLocaleString(undefined, {
    useGrouping,
    minimumFractionDigits: 0,
    maximumFractionDigits: decimalDigits,
  })
}

export function formatTrendPeriod(value: string | null | undefined, granularity: FreebillTrendGranularity) {
  const text = (value || '').trim()
  if (!text) return '-'
  if (granularity === 'year') return text.slice(0, 4)
  if (granularity === 'month') return text.slice(0, 7)
  return text.slice(0, 10).replace(/-/g, '/')
}

function buildTrendAxisLabel(current: string, previous: string, index: number, granularity: FreebillTrendGranularity) {
  if (current === '-') return current
  if (granularity === 'year') return current
  if (isTrendAxisAnchor(current, previous, index, granularity)) return current
  if (granularity === 'month') {
    return current.slice(5, 7)
  }
  if (granularity === 'day' && current.slice(0, 7) === previous.slice(0, 7)) {
    return current.slice(8, 10)
  }
  return current.slice(5, 10)
}

function isTrendAxisAnchor(current: string, previous: string, index: number, granularity: FreebillTrendGranularity) {
  if (current === '-') return false
  if (index === 0 || !previous || previous === '-') return true
  if (granularity === 'month') {
    return current.slice(0, 4) !== previous.slice(0, 4)
  }
  if (granularity === 'day' || granularity === 'week') {
    return current.slice(0, 7) !== previous.slice(0, 7)
  }
  return false
}

export function getTrendPeriods(items: FreebillMonthlyTrendItem[], granularity: FreebillTrendGranularity) {
  return items.map((item, index) => {
    const fullPeriod = formatTrendPeriod(item.month, granularity)
    const previousFullPeriod = index > 0 ? formatTrendPeriod(items[index - 1]?.month, granularity) : ''
    const axisAnchor = isTrendAxisAnchor(fullPeriod, previousFullPeriod, index, granularity)
    return {
      ...item,
      fullPeriod,
      axisAnchor,
      axisLabel: buildTrendAxisLabel(fullPeriod, previousFullPeriod, index, granularity),
    }
  })
}
