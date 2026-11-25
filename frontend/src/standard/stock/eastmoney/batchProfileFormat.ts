// Formatting shared by the sync summary and batch profile.

export function formatDate(value: Date) {
  const year = value.getFullYear()
  const month = String(value.getMonth() + 1).padStart(2, '0')
  const day = String(value.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function formatTime(value: number | null | undefined) {
  return value ? new Date(value * 1000).toLocaleString() : ''
}

export function parseMoneyValue(value: unknown) {
  const text = String(value ?? '').trim()
  if (!text || text === '-') return Number.NaN
  const multiplier = text.includes('万') ? 10000 : 1
  const normalized = text.replace(/,/g, '').replace(/，/g, '').replace(/[^\d.+-]/g, '')
  if (!normalized || normalized === '-' || normalized === '+') return Number.NaN
  return Number(normalized) * multiplier
}

export function formatSmartMoney(value: unknown) {
  const text = String(value ?? '').trim()
  const numberValue = parseMoneyValue(text)
  if (!Number.isFinite(numberValue)) return text
  return formatSmartMoneyNumber(numberValue)
}

export function formatSmartMoneyNumber(value: number) {
  if (!Number.isFinite(value)) return ''
  const normalizedValue = Object.is(value, -0) ? 0 : value
  const sign = normalizedValue < 0 ? '-' : ''
  const absValue = Math.abs(normalizedValue)
  if (absValue < 100) return `${sign}${absValue.toFixed(2)}`
  if (absValue < 10000) return `${sign}${absValue.toFixed(0)}`
  return `${sign}${(absValue / 10000).toFixed(2)}万`
}

export function parseNumericValue(value: unknown) {
  const text = String(value ?? '').trim()
  if (!text || text === '-' || text === '--') return Number.NaN
  const normalized = text.replace(/,/g, '').replace(/，/g, '').replace(/[^\d.+-]/g, '')
  return normalized ? Number(normalized) : Number.NaN
}

export function formatQuantity(value: number) {
  if (!Number.isFinite(value)) return ''
  return formatCompactQuantity(value)
}

export function formatCompactQuantity(value: number, forceWan = false) {
  if (!Number.isFinite(value)) return ''
  const roundedValue = Math.round(value)
  const sign = roundedValue < 0 ? '-' : ''
  const absValue = Math.abs(roundedValue)
  if (absValue === 0) return '0'
  if (forceWan || absValue >= 10000) {
    const scaledValue = absValue / 10000
    const fractionDigits = scaledValue < 10 ? 2 : scaledValue < 100 ? 1 : 0
    const text = scaledValue
      .toFixed(fractionDigits)
      .replace(/0+$/, '')
      .replace(/\.$/, '')
    return `${sign}${text}万`
  }
  return `${sign}${absValue}`
}

export function formatPriceValue(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return '--'
  if (Math.abs(value) >= 100) return value.toFixed(2)
  return value.toFixed(3).replace(/0+$/, '').replace(/\.$/, '')
}

export function formatPerShareCostValue(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return '--'
  const absValue = Math.abs(value)
  if (absValue > 0 && absValue < 0.001) {
    return value.toFixed(6).replace(/0+$/, '').replace(/\.$/, '')
  }
  if (absValue > 0 && absValue < 0.01) {
    return value.toFixed(5).replace(/0+$/, '').replace(/\.$/, '')
  }
  return formatPriceValue(value)
}

function formatTradeMinute(value: string) {
  const text = String(value || '').trim()
  if (!text) return ''
  const match = text.match(/^(\d{1,2}):(\d{2})/)
  return match ? `${match[1].padStart(2, '0')}:${match[2]}` : text
}

export function formatTradeDateMinute(date: string, time: string) {
  const normalizedDate = String(date || '').trim().replace(/-/g, '/')
  const normalizedTime = formatTradeMinute(time)
  return [normalizedDate, normalizedTime].filter(Boolean).join(' ')
}

export function formatSignedPriceDelta(value: number) {
  if (!Number.isFinite(value)) return ''
  const sign = value >= 0 ? '+' : ''
  return `${sign}${formatPriceValue(value)}`
}

export function formatPercentValue(value: number) {
  if (!Number.isFinite(value)) return ''
  return `${value >= 0 ? '+' : ''}${value.toFixed(2)}%`
}

export function formatSignedMoneyValue(value: number) {
  if (!Number.isFinite(value)) return ''
  return `${value >= 0 ? '+' : ''}${formatSmartMoneyNumber(value)}`
}

function parseTradeDateTime(date: string, time: string) {
  const text = `${String(date || '').trim()}T${formatTradeMinute(time) || '00:00'}:00`
  const value = new Date(text)
  return Number.isNaN(value.getTime()) ? null : value
}

export function formatHoldingDuration(buyDate: string, buyTime: string, sellDate: string, sellTime: string) {
  const start = parseTradeDateTime(buyDate, buyTime)
  const end = parseTradeDateTime(sellDate, sellTime)
  if (!start || !end) return ''
  const days = Math.max(0, Math.floor((end.getTime() - start.getTime()) / 86400000))
  return days === 0 ? '当日' : `${days}天`
}
