import type { EastmoneyMarketQuote, EastmoneyPositionRecord, EastmoneyTradeRecord } from '@/api/eastmoney'
import { formatDate, formatTime, parseNumericValue } from './batchProfileFormat'

type BatchSecurityOption = {
  key: string
  market: string
  code: string
  name: string
  hasPosition: boolean
  pnlValue: number
}

type BatchLot = {
  id: string
  market: string
  code: string
  name: string
  buyDate: string
  buyTime: string
  price: number
  originalQty: number
  remainingQty: number
  synthetic: boolean
}

type BatchMatch = {
  id: string
  lotId: string
  buyDate: string
  buyTime: string
  sellDate: string
  sellTime: string
  qty: number
  buyPrice: number
  sellPrice: number
  netSellPrice: number
  fee: number
  pnl: number
}

export type BatchLotView = BatchLot & {
  xQty: number
}

export type BatchMatchView = BatchMatch & {
  xQty: number
  positive: boolean
}

export type BatchProfileModel = {
  key: string
  market: string
  code: string
  name: string
  lots: BatchLotView[]
  matches: BatchMatchView[]
  totalOriginalQty: number
  totalRemainingQty: number
  totalSoldQty: number
  realizedPnl: number
  chartMaxPrice: number
  currentPrice: number | null
  currentPriceSource: 'akshare' | 'market' | 'position' | ''
  currentPriceUpdatedAt: string
}

const DEFAULT_BATCH_SECURITY_CODE = '159278'
const DEFAULT_BATCH_SECURITY_NAME = '机器人PH'

function normalizeSecurityCode(value: string) {
  return String(value || '').trim().toUpperCase().replace(/[^0-9A-Z]/g, '')
}

function normalizeSecurityMarket(market: string, code: string) {
  const normalizedMarket = String(market || '').trim().toUpperCase()
  const normalizedCode = normalizeSecurityCode(code)
  if (normalizedMarket === 'HK' || normalizedMarket === 'HKG') return 'HK'
  if (normalizedMarket === 'SH' || normalizedMarket === 'SSE') return 'SH'
  if (normalizedMarket === 'SZ' || normalizedMarket === 'SZSE') return 'SZ'
  if (normalizedCode.length === 5) return 'HK'
  if (/^[569]/.test(normalizedCode)) return 'SH'
  return 'SZ'
}

function normalizeSecuritySymbol(market: string, code: string) {
  const normalizedCode = normalizeSecurityCode(code)
  if (!normalizedCode) return ''
  const normalizedMarket = normalizeSecurityMarket(market, normalizedCode)
  return normalizedMarket === 'HK' ? normalizedCode.padStart(5, '0') : normalizedCode.padStart(6, '0')
}

function createSecurityKey(market: string, code: string) {
  const normalizedMarket = normalizeSecurityMarket(market, code)
  const symbol = normalizeSecuritySymbol(normalizedMarket, code)
  return symbol ? `${normalizedMarket}:${symbol}` : ''
}

function getTradeQuantity(record: EastmoneyTradeRecord) {
  const numeric = Number(record.quantity_value)
  if (Number.isFinite(numeric) && numeric !== 0) return Math.abs(numeric)
  return Math.abs(parseNumericValue(record.quantity))
}

function getTradePrice(record: EastmoneyTradeRecord) {
  const numeric = Number(record.price_value)
  if (Number.isFinite(numeric) && numeric > 0) return numeric
  return parseNumericValue(record.price)
}

function getTradeFee(record: EastmoneyTradeRecord) {
  const directFee = Number(record.fee_value)
  if (Number.isFinite(directFee) && directFee > 0) return Math.abs(directFee)
  const componentValues = [
    record.commission_value,
    record.stamp_tax_value,
    record.transfer_fee_value,
    record.other_fee_value,
  ]
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value) && value > 0)
  if (componentValues.length) {
    return componentValues.reduce((sum, value) => sum + Math.abs(value), 0)
  }
  return Math.abs(parseNumericValue(record.fee))
}

function isBuyTrade(record: EastmoneyTradeRecord) {
  return record.direction.includes('买')
}

function isSellTrade(record: EastmoneyTradeRecord) {
  return record.direction.includes('卖')
}

function getTradeDateTime(record: EastmoneyTradeRecord) {
  return `${record.trade_date || record.occurrence_date || ''} ${record.trade_time || record.occurrence_time || ''}`.trim()
}

function dedupeBatchPositions(positions: EastmoneyPositionRecord[]) {
  const map = new Map<string, EastmoneyPositionRecord>()
  for (const position of positions) {
    const key = createSecurityKey(position.market, position.security_code)
    if (!key) continue
    const current = map.get(key)
    if (!current) {
      map.set(key, position)
      continue
    }
    const currentCost = parseNumericValue(current.cost_price)
    const nextCost = parseNumericValue(position.cost_price)
    const currentPnl = parseNumericValue(current.pnl)
    const nextPnl = parseNumericValue(position.pnl)
    if (
      (!Number.isFinite(currentCost) && Number.isFinite(nextCost))
      || (!Number.isFinite(currentPnl) && Number.isFinite(nextPnl))
      || (current.source !== 'normal_position' && position.source === 'normal_position')
    ) {
      map.set(key, position)
    }
  }
  return [...map.values()]
}

export function buildBatchSecurityOptions(
  records: EastmoneyTradeRecord[],
  positions: EastmoneyPositionRecord[],
): BatchSecurityOption[] {
  const map = new Map<string, BatchSecurityOption>()
  for (const position of dedupeBatchPositions(positions)) {
    const key = createSecurityKey(position.market, position.security_code)
    if (!key) continue
    map.set(key, {
      key,
      market: normalizeSecurityMarket(position.market, position.security_code),
      code: normalizeSecuritySymbol(position.market, position.security_code),
      name: position.security_name || position.security_code,
      hasPosition: true,
      pnlValue: parseNumericValue(position.pnl),
    })
  }
  for (const record of records) {
    const key = createSecurityKey(record.market, record.security_code)
    if (!key) continue
    if (!map.has(key)) {
      map.set(key, {
        key,
        market: normalizeSecurityMarket(record.market, record.security_code),
        code: normalizeSecuritySymbol(record.market, record.security_code),
        name: record.security_name || record.security_code,
        hasPosition: false,
        pnlValue: 0,
      })
    }
  }
  return [...map.values()].sort((left, right) => {
    if (left.hasPosition !== right.hasPosition) return left.hasPosition ? -1 : 1
    const leftPnl = Number.isFinite(left.pnlValue) ? left.pnlValue : 0
    const rightPnl = Number.isFinite(right.pnlValue) ? right.pnlValue : 0
    if (left.hasPosition && leftPnl !== rightPnl) return leftPnl - rightPnl
    return `${left.market}${left.code}`.localeCompare(`${right.market}${right.code}`)
  })
}

export function getDefaultBatchSecurityKey(options: BatchSecurityOption[]) {
  const preferred = options.find((option) => {
    return option.code === DEFAULT_BATCH_SECURITY_CODE
      || option.name.includes(DEFAULT_BATCH_SECURITY_NAME)
  })
  return preferred?.key || options[0]?.key || ''
}

function getBatchPositionByKey(key: string, positions: EastmoneyPositionRecord[]) {
  return dedupeBatchPositions(positions).find((position) => createSecurityKey(position.market, position.security_code) === key) ?? null
}

function getBatchQuoteByKey(key: string, quotes: EastmoneyMarketQuote[]) {
  return quotes.find((quote) => createSecurityKey(quote.market, quote.symbol) === key) ?? null
}

function normalizeQuoteUpdateTime(quote: EastmoneyMarketQuote | null) {
  const updateTime = String(quote?.update_time || '').trim()
  if (updateTime) return updateTime.replace(/-/g, '/')
  return quote?.fetched_at ? formatTime(quote.fetched_at) : ''
}

export function getBatchCurrentPriceLabel(source: BatchProfileModel['currentPriceSource'] | undefined) {
  return isMarketQuoteSource(source) ? '现价' : '快照价'
}

export function isMarketQuoteSource(source: BatchProfileModel['currentPriceSource'] | undefined) {
  return source === 'akshare' || source === 'market'
}

export function getBatchQuoteSourceLabel(source: BatchProfileModel['currentPriceSource'] | undefined) {
  if (source === 'akshare') return 'AKShare现价'
  if (source === 'market') return '行情现价'
  return '现价'
}

export function buildBatchProfileModel(
  key: string,
  options: BatchSecurityOption[],
  records: EastmoneyTradeRecord[],
  positions: EastmoneyPositionRecord[],
  quotes: EastmoneyMarketQuote[],
): BatchProfileModel | null {
  if (!key) return null
  const option = options.find((item) => item.key === key)
  const matchedRecords = records
    .filter((record) => createSecurityKey(record.market, record.security_code) === key)
    .slice()
    .sort((left, right) => getTradeDateTime(left).localeCompare(getTradeDateTime(right)) || left.id.localeCompare(right.id))

  const lots: BatchLot[] = []
  const matches: BatchMatch[] = []
  for (const record of matchedRecords) {
    const qty = getTradeQuantity(record)
    const price = getTradePrice(record)
    if (!Number.isFinite(qty) || qty <= 0 || !Number.isFinite(price) || price <= 0) continue
    if (isBuyTrade(record)) {
      lots.push({
        id: `trade:${record.id}`,
        market: normalizeSecurityMarket(record.market, record.security_code),
        code: normalizeSecuritySymbol(record.market, record.security_code),
        name: record.security_name || option?.name || record.security_code,
        buyDate: record.trade_date || record.occurrence_date || '',
        buyTime: record.trade_time || record.occurrence_time || '',
        price,
        originalQty: qty,
        remainingQty: qty,
        synthetic: false,
      })
      continue
    }
    if (!isSellTrade(record)) continue

    let remainingSellQty = qty
    const sellFee = getTradeFee(record)
    const totalSellFee = Number.isFinite(sellFee) && sellFee > 0 ? sellFee : 0
    const sellDate = record.trade_date || record.occurrence_date || ''
    const sellTime = record.trade_time || record.occurrence_time || ''
    while (remainingSellQty > 0.000001) {
      const lot = lots
        .filter((candidate) => candidate.remainingQty > 0.000001)
        .sort((left, right) => {
          const leftTime = `${left.buyDate || ''} ${left.buyTime || ''}`
          const rightTime = `${right.buyDate || ''} ${right.buyTime || ''}`
          return rightTime.localeCompare(leftTime) || right.id.localeCompare(left.id)
        })[0]
      if (!lot) break
      const matchedQty = Math.min(remainingSellQty, lot.remainingQty)
      const matchedFee = totalSellFee * (matchedQty / qty)
      const feePerShare = matchedQty > 0 ? matchedFee / matchedQty : 0
      lot.remainingQty -= matchedQty
      remainingSellQty -= matchedQty
      matches.push({
        id: `${record.id}:${lot.id}:${matches.length}`,
        lotId: lot.id,
        buyDate: lot.buyDate,
        buyTime: lot.buyTime,
        sellDate,
        sellTime,
        qty: matchedQty,
        buyPrice: lot.price,
        sellPrice: price,
        netSellPrice: price - feePerShare,
        fee: matchedFee,
        pnl: (price - lot.price) * matchedQty - matchedFee,
      })
    }
  }

  const position = getBatchPositionByKey(key, positions)
  const quote = getBatchQuoteByKey(key, quotes)
  const positionQty = position ? Math.abs(parseNumericValue(position.quantity)) : Number.NaN
  const positionCost = position ? parseNumericValue(position.cost_price) : Number.NaN
  const quotePrice = Number(quote?.price)
  const positionCurrentPrice = position ? parseNumericValue(position.current_price) : Number.NaN
  const currentPrice = Number.isFinite(quotePrice) && quotePrice > 0 ? quotePrice : positionCurrentPrice
  const currentPriceSource: BatchProfileModel['currentPriceSource'] = Number.isFinite(quotePrice) && quotePrice > 0
    ? normalizeQuotePriceSource(quote?.provider)
    : Number.isFinite(positionCurrentPrice) && positionCurrentPrice > 0 ? 'position' : ''
  const currentRemainingQty = lots.reduce((sum, lot) => sum + Math.max(0, lot.remainingQty), 0)
  if (
    position
    && Number.isFinite(positionQty)
    && positionQty > currentRemainingQty + 0.000001
    && Number.isFinite(positionCost)
    && positionCost > 0
  ) {
    lots.push({
      id: `position:${key}`,
      market: normalizeSecurityMarket(position.market, position.security_code),
      code: normalizeSecuritySymbol(position.market, position.security_code),
      name: position.security_name || option?.name || position.security_code,
      buyDate: position.captured_at ? formatDate(new Date(position.captured_at * 1000)) : '持仓快照',
      buyTime: '',
      price: positionCost,
      originalQty: positionQty - currentRemainingQty,
      remainingQty: positionQty - currentRemainingQty,
      synthetic: true,
    })
  }

  if (!lots.length) return null
  return layoutBatchProfile({
    key,
    market: option?.market || lots[0].market,
    code: option?.code || lots[0].code,
    name: option?.name || lots[0].name,
    lots,
    matches,
    currentPrice: Number.isFinite(currentPrice) && currentPrice > 0 ? currentPrice : null,
    currentPriceSource,
    currentPriceUpdatedAt: isMarketQuoteSource(currentPriceSource)
      ? normalizeQuoteUpdateTime(quote)
      : position?.captured_at ? formatTime(position.captured_at) : '',
  })
}

function normalizeQuotePriceSource(provider: string | undefined): BatchProfileModel['currentPriceSource'] {
  if (provider === 'akshare') return provider
  return 'market'
}

function layoutBatchProfile(input: {
  key: string
  market: string
  code: string
  name: string
  lots: BatchLot[]
  matches: BatchMatch[]
  currentPrice: number | null
  currentPriceSource: BatchProfileModel['currentPriceSource']
  currentPriceUpdatedAt: string
}): BatchProfileModel {
  const sortedLots = input.lots
    .slice()
    .sort((left, right) => {
      const leftTime = `${left.buyDate || ''} ${left.buyTime || ''}`
      const rightTime = `${right.buyDate || ''} ${right.buyTime || ''}`
      return leftTime.localeCompare(rightTime) || left.id.localeCompare(right.id)
    })
  const totalOriginalQty = sortedLots.reduce((sum, lot) => sum + lot.originalQty, 0)
  const totalRemainingQty = sortedLots.reduce((sum, lot) => sum + Math.max(0, lot.remainingQty), 0)
  const maxPrice = Math.max(
    input.currentPrice ?? 0,
    ...sortedLots.map((lot) => lot.price),
    ...input.matches.map((match) => match.sellPrice),
    ...input.matches.map((match) => match.netSellPrice),
    1,
  )
  const chartMaxPrice = maxPrice * 1.12
  let cursorQty = 0
  const lotViews: BatchLotView[] = sortedLots.map((lot) => {
    const view = { ...lot, xQty: cursorQty }
    cursorQty += lot.originalQty
    return view
  })
  const lotViewMap = new Map(lotViews.map((lot) => [lot.id, lot]))
  const consumedQtyByLot = new Map<string, number>()
  const matchViews: BatchMatchView[] = []
  for (const match of input.matches) {
    const lot = lotViewMap.get(match.lotId)
    if (!lot || lot.originalQty <= 0) continue
    const consumedQty = consumedQtyByLot.get(match.lotId) ?? 0
    const xQty = lot.xQty + lot.originalQty - consumedQty - match.qty
    consumedQtyByLot.set(match.lotId, consumedQty + match.qty)
    matchViews.push({
      ...match,
      xQty,
      positive: match.netSellPrice >= match.buyPrice,
    })
  }

  return {
    key: input.key,
    market: input.market,
    code: input.code,
    name: input.name,
    lots: lotViews,
    matches: matchViews,
    totalOriginalQty,
    totalRemainingQty,
    totalSoldQty: input.matches.reduce((sum, match) => sum + match.qty, 0),
    realizedPnl: input.matches.reduce((sum, match) => sum + match.pnl, 0),
    chartMaxPrice,
    currentPrice: input.currentPrice,
    currentPriceSource: input.currentPriceSource,
    currentPriceUpdatedAt: input.currentPriceUpdatedAt,
  }
}
