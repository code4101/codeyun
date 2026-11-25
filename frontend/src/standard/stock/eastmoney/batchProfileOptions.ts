import { CustomChart, type CustomSeriesOption } from 'echarts/charts'
import { DataZoomComponent, GridComponent, type DataZoomComponentOption, type GridComponentOption } from 'echarts/components'
import { graphic, use } from 'echarts/core'
import type { ComposeOption } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { getBatchCurrentPriceLabel, getBatchQuoteSourceLabel, type BatchLotView, type BatchMatchView, type BatchProfileModel } from './batchProfileModel'
import {
  formatCompactQuantity, formatHoldingDuration, formatPercentValue, formatPerShareCostValue,
  formatPriceValue, formatQuantity, formatSignedMoneyValue, formatSignedPriceDelta, formatSmartMoneyNumber,
  formatTradeDateMinute,
} from './batchProfileFormat'

use([CustomChart, DataZoomComponent, GridComponent, CanvasRenderer])

type BatchChartOption = ComposeOption<CustomSeriesOption | GridComponentOption | DataZoomComponentOption>

type BatchChartKind = 'held' | 'sold' | 'profit' | 'loss' | 'fee' | 'current'

type BatchChartPayload = {
  kind: BatchChartKind
  lot?: BatchLotView
  match?: BatchMatchView
  segmentQty: number
  yStart: number
  yEnd: number
  currentPrice?: number | null
  currentPriceSource?: BatchProfileModel['currentPriceSource']
  currentPriceUpdatedAt?: string
}

export type BatchChartDataItem = {
  id: string
  name: string
  value: [number, number, number, number, number, number]
  itemStyle: {
    color: string
    borderColor?: string
    borderWidth?: number
  }
  payload: BatchChartPayload
}

type BatchTooltipTone = 'default' | 'profit' | 'loss'

type BatchTooltipDetail = {
  title: string
  lines: Array<{
    label: string
    value: string
    tone?: BatchTooltipTone
  }>
}

function getBatchChartKindCode(kind: BatchChartKind) {
  return {
    held: 1,
    sold: 2,
    profit: 3,
    loss: 4,
    fee: 5,
    current: 6,
  }[kind]
}

function getBatchChartHoverFill(kindCode: number) {
  if (kindCode === getBatchChartKindCode('held')) return 'rgba(37,99,235,0.62)'
  if (kindCode === getBatchChartKindCode('sold')) return 'rgba(100,116,139,0.5)'
  if (kindCode === getBatchChartKindCode('profit')) return 'rgba(239,68,68,0.4)'
  if (kindCode === getBatchChartKindCode('loss')) return 'rgba(34,197,94,0.4)'
  if (kindCode === getBatchChartKindCode('fee')) return 'rgba(234,179,8,0.76)'
  return 'rgba(15,23,42,0.88)'
}

function getBatchChartHoverStroke(kindCode: number) {
  if (kindCode === getBatchChartKindCode('held')) return '#1d4ed8'
  if (kindCode === getBatchChartKindCode('sold')) return '#334155'
  if (kindCode === getBatchChartKindCode('profit')) return '#dc2626'
  if (kindCode === getBatchChartKindCode('loss')) return '#16a34a'
  if (kindCode === getBatchChartKindCode('fee')) return '#ca8a04'
  return '#0f172a'
}

function formatBatchChartKeyNumber(value: number) {
  return Number.isFinite(value) ? value.toFixed(6) : ''
}

function getBatchChartItemKey(
  kind: BatchChartKind,
  xStart: number,
  xEnd: number,
  yStart: number,
  yEnd: number,
  payload: Omit<BatchChartPayload, 'kind' | 'yStart' | 'yEnd'>,
) {
  return [
    kind,
    payload.lot?.id ?? '',
    payload.match?.id ?? '',
    formatBatchChartKeyNumber(payload.segmentQty),
    formatBatchChartKeyNumber(xStart),
    formatBatchChartKeyNumber(xEnd),
    formatBatchChartKeyNumber(yStart),
    formatBatchChartKeyNumber(yEnd),
  ].join('|')
}

function createBatchChartItem(
  name: string,
  kind: BatchChartKind,
  xStart: number,
  xEnd: number,
  yStart: number,
  yEnd: number,
  itemStyle: BatchChartDataItem['itemStyle'],
  payload: Omit<BatchChartPayload, 'kind' | 'yStart' | 'yEnd'>,
): BatchChartDataItem {
  const id = getBatchChartItemKey(kind, xStart, xEnd, yStart, yEnd, payload)
  return {
    id,
    name,
    value: [xStart, xEnd, yStart, yEnd, getBatchChartKindCode(kind), 0],
    itemStyle,
    payload: {
      ...payload,
      kind,
      yStart,
      yEnd,
    },
  }
}

export function buildBatchChartData(profile: BatchProfileModel): BatchChartDataItem[] {
  const items: BatchChartDataItem[] = []
  const lotById = new Map(profile.lots.map((lot) => [lot.id, lot]))
  const matchedQtyByLot = new Map<string, number>()
  for (const match of profile.matches) {
    matchedQtyByLot.set(match.lotId, (matchedQtyByLot.get(match.lotId) ?? 0) + match.qty)
  }
  for (const lot of profile.lots) {
    const remainingQty = Math.max(0, lot.remainingQty)
    const soldQty = Math.max(0, lot.originalQty - remainingQty)
    const matchedSoldQty = matchedQtyByLot.get(lot.id) ?? 0
    if (remainingQty > 0.000001) {
      items.push(createBatchChartItem(
        '持仓',
        'held',
        lot.xQty,
        lot.xQty + remainingQty,
        0,
        lot.price,
        { color: lot.synthetic ? 'rgba(100,116,139,0.34)' : 'rgba(37,99,235,0.38)' },
        {
          lot,
          segmentQty: remainingQty,
          currentPrice: profile.currentPrice,
          currentPriceSource: profile.currentPriceSource,
          currentPriceUpdatedAt: profile.currentPriceUpdatedAt,
        },
      ))
    }
    if (soldQty - matchedSoldQty > 0.000001) {
      const unmatchedSoldQty = soldQty - matchedSoldQty
      items.push(createBatchChartItem(
        '已卖',
        'sold',
        lot.xQty + remainingQty,
        lot.xQty + remainingQty + unmatchedSoldQty,
        0,
        lot.price,
        { color: 'rgba(148,163,184,0.34)' },
        {
          lot,
          segmentQty: unmatchedSoldQty,
          currentPrice: profile.currentPrice,
          currentPriceSource: profile.currentPriceSource,
          currentPriceUpdatedAt: profile.currentPriceUpdatedAt,
        },
      ))
    }
  }
  for (const match of profile.matches.slice().sort((left, right) => left.xQty - right.xQty)) {
    const lot = lotById.get(match.lotId)
    items.push(createBatchChartItem(
      '已卖',
      'sold',
      match.xQty,
      match.xQty + match.qty,
      0,
      lot?.price ?? match.buyPrice,
      {
        color: 'rgba(148,163,184,0.34)',
        borderColor: 'rgba(255,255,255,0.82)',
        borderWidth: 1,
      },
      {
        lot,
        match,
        segmentQty: match.qty,
        currentPrice: profile.currentPrice,
        currentPriceSource: profile.currentPriceSource,
        currentPriceUpdatedAt: profile.currentPriceUpdatedAt,
      },
    ))
  }
  for (const match of profile.matches) {
    const kind: BatchChartKind = match.positive ? 'profit' : 'loss'
    const low = Math.min(match.buyPrice, match.netSellPrice)
    const high = Math.max(match.buyPrice, match.netSellPrice)
    items.push(createBatchChartItem(
      match.positive ? '盈利' : '亏损',
      kind,
      match.xQty,
      match.xQty + match.qty,
      low,
      high,
      {
        color: match.positive ? 'rgba(239,68,68,0.2)' : 'rgba(34,197,94,0.2)',
        borderColor: match.positive ? 'rgba(220,38,38,0.92)' : 'rgba(22,163,74,0.92)',
        borderWidth: 1,
      },
      { match, segmentQty: match.qty },
    ))
    if (match.fee > 0.000001 && match.sellPrice > match.netSellPrice) {
      items.push(createBatchChartItem(
        '费用',
        'fee',
        match.xQty,
        match.xQty + match.qty,
        match.netSellPrice,
        match.sellPrice,
        {
          color: 'rgba(234,179,8,0.5)',
          borderColor: 'rgba(202,138,4,0.86)',
          borderWidth: 1,
        },
        { match, segmentQty: match.qty },
      ))
    }
  }
  if (profile.currentPrice != null) {
    items.push(createBatchChartItem(
      '现价',
      'current',
      0,
      profile.totalOriginalQty,
      profile.currentPrice,
      profile.currentPrice,
      { color: '#111827' },
      {
        segmentQty: 0,
        currentPrice: profile.currentPrice,
        currentPriceSource: profile.currentPriceSource,
        currentPriceUpdatedAt: profile.currentPriceUpdatedAt,
      },
    ))
  }
  return items
}

type RenderItem = NonNullable<CustomSeriesOption['renderItem']>

function renderBatchChartItem(
  params: Parameters<RenderItem>[0],
  api: Parameters<RenderItem>[1],
  currentPriceSource: BatchProfileModel['currentPriceSource'],
): ReturnType<RenderItem> {
  const kindCode = Number(api.value(4))
  const xStart = Number(api.value(0))
  const xEnd = Number(api.value(1))
  const yStart = Number(api.value(2))
  const yEnd = Number(api.value(3))
  const selected = Number(api.value(5)) === 1
  const coordSys = params.coordSys as typeof params.coordSys & { x: number; y: number; width: number; height: number }
  const start = api.coord([xStart, yStart])
  const end = api.coord([xEnd, yEnd])
  const x = Math.min(start[0], end[0])
  const y = Math.min(start[1], end[1])
  const width = Math.max(1, Math.abs(end[0] - start[0]))
  const height = kindCode === getBatchChartKindCode('current')
    ? 2
    : Math.max(2, Math.abs(start[1] - end[1]))

  if (kindCode === getBatchChartKindCode('current')) {
    const lineY = start[1] - 1
    const label = getBatchCurrentPriceLabel(currentPriceSource)
    return {
      type: 'group',
      children: [
        {
          type: 'rect',
          shape: {
            x: coordSys.x,
            y: lineY,
            width: coordSys.width,
            height,
          },
          style: {
            fill: '#111827',
          },
          silent: true,
        },
        {
          type: 'text',
          style: {
            x: coordSys.x + coordSys.width - 6,
            y: lineY - 4,
            text: `${label} ${formatPriceValue(yStart)}`,
            align: 'right',
            verticalAlign: 'bottom',
            fill: '#fff',
            backgroundColor: 'rgba(17,24,39,0.86)',
            borderRadius: 4,
            padding: [2, 6],
            fontSize: 11,
          },
          silent: true,
        },
      ],
    }
  }

  const shape = graphic.clipRectByRect(
    {
      x,
      y: yEnd === yStart ? y - 1 : y,
      width,
      height,
    },
    {
      x: coordSys.x,
      y: coordSys.y,
      width: coordSys.width,
      height: coordSys.height,
    },
  )
  if (!shape) return null
  const rectItem = {
    type: 'rect' as const,
    shape,
    cursor: 'pointer',
    z2: kindCode >= getBatchChartKindCode('profit') ? 6 : 2,
    style: api.style(),
    emphasis: {
      z2: 24,
      style: {
        fill: getBatchChartHoverFill(kindCode),
        stroke: getBatchChartHoverStroke(kindCode),
        lineWidth: 2,
        opacity: 1,
        shadowBlur: 14,
        shadowColor: 'rgba(15,23,42,0.28)',
        shadowOffsetY: 1,
      },
    },
  }
  if (!selected) return rectItem
  return {
    type: 'group',
    children: [
      rectItem,
      {
        type: 'rect',
        shape,
        silent: true,
        z2: 42,
        style: {
          fill: 'transparent',
          stroke: getBatchChartHoverStroke(kindCode),
          lineWidth: 2.5,
          shadowBlur: 8,
          shadowColor: 'rgba(15,23,42,0.32)',
          shadowOffsetY: 1,
        },
      },
    ],
  }
}

function getBatchTooltipTitle(kind: BatchChartKind, hasMatch: boolean) {
  return {
    held: '持仓批次',
    sold: hasMatch ? '已卖片段' : '已卖批次',
    profit: '价差增值',
    loss: '价差损失',
    fee: '费用分摊',
    current: '当前价格',
  }[kind]
}

function getBatchTooltipLineTone(value: number): BatchTooltipTone {
  if (!Number.isFinite(value) || value === 0) return 'default'
  return value > 0 ? 'profit' : 'loss'
}

export function buildBatchTooltipDetail(item: BatchChartDataItem, profile: BatchProfileModel): BatchTooltipDetail {
  const payload = item.payload
  const match = payload.match
  const lot = payload.lot ?? (
    match ? profile.lots.find((candidateLot) => candidateLot.id === match.lotId) : undefined
  )
  const lines: BatchTooltipDetail['lines'] = []

  if (payload.kind === 'current') {
    lines.push({ label: getBatchCurrentPriceLabel(payload.currentPriceSource), value: formatPriceValue(payload.currentPrice) })
    if (payload.currentPriceUpdatedAt) {
      lines.push({ label: '更新时间', value: payload.currentPriceUpdatedAt })
    }
    return {
      title: getBatchTooltipTitle(payload.kind, false),
      lines,
    }
  }

  if (match && (payload.kind === 'profit' || payload.kind === 'loss')) {
    const netDelta = match.netSellPrice - match.buyPrice
    const netRatio = match.buyPrice > 0 ? (netDelta / match.buyPrice) * 100 : Number.NaN
    const tone = getBatchTooltipLineTone(netDelta)
    lines.push({ label: '买入价格', value: formatPriceValue(match.buyPrice) })
    lines.push({ label: '扣费净卖价', value: formatPriceValue(match.netSellPrice), tone })
    lines.push({
      label: '每股差额',
      value: `${formatSignedPriceDelta(netDelta)}（${formatPercentValue(netRatio)}）`,
      tone,
    })
    lines.push({ label: '数量', value: formatQuantity(match.qty) })
    lines.push({
      label: '净归因盈亏',
      value: formatSignedMoneyValue(match.pnl),
      tone: getBatchTooltipLineTone(match.pnl),
    })
    return {
      title: getBatchTooltipTitle(payload.kind, true),
      lines,
    }
  }

  if (match && payload.kind === 'fee') {
    const feePerShare = match.qty > 0 ? match.fee / match.qty : Number.NaN
    const sellTime = formatTradeDateMinute(match.sellDate, match.sellTime)
    if (sellTime) {
      lines.push({ label: '卖出时间', value: sellTime })
    }
    lines.push({ label: '成交卖价', value: formatPriceValue(match.sellPrice) })
    lines.push({ label: '扣费净价', value: formatPriceValue(match.netSellPrice) })
    lines.push({ label: '每股费用', value: formatPerShareCostValue(feePerShare) })
    lines.push({ label: '数量', value: formatQuantity(match.qty) })
    lines.push({ label: '分摊费用', value: formatSmartMoneyNumber(match.fee) })
    return {
      title: getBatchTooltipTitle(payload.kind, true),
      lines,
    }
  }

  const buyTime = lot
    ? (lot.synthetic ? '持仓快照' : formatTradeDateMinute(lot.buyDate, lot.buyTime))
    : match ? formatTradeDateMinute(match.buyDate, match.buyTime) : ''
  const buyPrice = lot?.price ?? match?.buyPrice
  if (buyTime) {
    lines.push({ label: '买入时间', value: buyTime })
  }
  if (buyPrice != null) {
    lines.push({ label: '买入价格', value: formatPriceValue(buyPrice) })
  }

  if (match) {
    const sellDelta = match.sellPrice - match.buyPrice
    const sellRatio = match.buyPrice > 0 ? (sellDelta / match.buyPrice) * 100 : Number.NaN
    const sellTime = formatTradeDateMinute(match.sellDate, match.sellTime)
    const sellText = `${formatPriceValue(match.sellPrice)}（${formatSignedPriceDelta(sellDelta)}，${formatPercentValue(sellRatio)}）`
    if (sellTime) {
      lines.push({ label: '卖出时间', value: sellTime })
    }
    lines.push({ label: '卖出价格', value: sellText, tone: getBatchTooltipLineTone(sellDelta) })
  }

  const quantityText = lot
    ? `${formatQuantity(payload.segmentQty)} / ${formatQuantity(lot.originalQty)}`
    : formatQuantity(payload.segmentQty)
  lines.push({ label: '数量', value: quantityText })

  if (match) {
    lines.push({
      label: '归因盈亏',
      value: formatSignedMoneyValue(match.pnl),
      tone: getBatchTooltipLineTone(match.pnl),
    })
    if (match.fee > 0.000001) {
      lines.push({ label: '费用', value: formatSmartMoneyNumber(match.fee) })
    }
  } else if (payload.kind === 'held' && lot && payload.currentPrice != null) {
    const floatPnl = (payload.currentPrice - lot.price) * payload.segmentQty
    const floatRatio = lot.price > 0 ? ((payload.currentPrice - lot.price) / lot.price) * 100 : Number.NaN
    lines.push({ label: getBatchCurrentPriceLabel(payload.currentPriceSource), value: formatPriceValue(payload.currentPrice) })
    lines.push({
      label: '浮动盈亏',
      value: `${formatSignedMoneyValue(floatPnl)}（${formatPercentValue(floatRatio)}）`,
      tone: getBatchTooltipLineTone(floatPnl),
    })
  }

  return {
    title: getBatchTooltipTitle(payload.kind, Boolean(match)),
    lines,
  }
}

export function buildBatchChartOption(profile: BatchProfileModel, data: BatchChartDataItem[]): BatchChartOption {
  const showSlider = data.length > 28
  return {
    animationDuration: 160,
    grid: {
      top: 8,
      right: 12,
      bottom: showSlider ? 36 : 24,
      left: 52,
      containLabel: false,
    },
    xAxis: {
      type: 'value',
      min: 0,
      max: Math.max(1, profile.totalOriginalQty),
      axisLabel: {
        color: '#64748b',
        fontSize: 11,
        formatter: (value: number) => formatCompactQuantity(value, profile.totalOriginalQty >= 10000),
      },
      axisLine: {
        lineStyle: {
          color: '#cbd5e1',
        },
      },
      axisTick: {
        show: false,
      },
      splitLine: {
        show: false,
      },
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: profile.chartMaxPrice,
      axisLabel: {
        color: '#64748b',
        fontSize: 11,
        formatter: (value: number) => formatPriceValue(value),
      },
      axisLine: {
        show: false,
      },
      axisTick: {
        show: false,
      },
      splitLine: {
        lineStyle: {
          color: 'rgba(148,163,184,0.18)',
          type: 'dashed',
        },
      },
    },
    dataZoom: showSlider
      ? [
          { type: 'inside', xAxisIndex: 0, filterMode: 'none' },
          {
            type: 'slider',
            xAxisIndex: 0,
            height: 14,
            bottom: 4,
            brushSelect: false,
            filterMode: 'none',
          },
        ]
      : [
          { type: 'inside', xAxisIndex: 0, filterMode: 'none' },
        ],
    series: [
      {
        type: 'custom',
        name: '批次剖面',
        renderItem: (params, api) => renderBatchChartItem(params, api, profile.currentPriceSource),
        data,
        encode: {
          x: [0, 1],
          y: [2, 3],
        },
        emphasis: {
          itemStyle: {
            shadowBlur: 14,
            shadowColor: 'rgba(15,23,42,0.28)',
          },
        },
      },
    ],
  }
}
