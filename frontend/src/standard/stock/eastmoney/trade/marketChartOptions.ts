import { graphic, type EChartsCoreOption } from 'echarts/core'
import type { EastmoneyAkshareHistoryItem, EastmoneyAkshareIntradayItem } from '@/api/eastmoney'
import { formatChineseCompactNumber as compact } from '@/utils/numberFormat'
import type { Period } from './tradeModel'

const escapeHtml = (value: unknown) => String(value ?? '').replace(/[&<>"']/g, ch => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[ch]!)
const formatNumber = (value: number) => Number.isFinite(value) ? value.toLocaleString('zh-CN', {
  minimumFractionDigits: 3, maximumFractionDigits: 3,
}) : '—'
const formatVolume = (value: number) => Number.isFinite(value) ? compact(value) : '—'

function formatChartTooltip(params: unknown) {
  const items = (Array.isArray(params) ? params : [params]).filter(item => item && typeof item === 'object') as {
    axisValueLabel?: string; marker?: string; seriesName?: string; value?: unknown
  }[]
  const title = items[0]?.axisValueLabel ? escapeHtml(items[0].axisValueLabel) : ''
  const rows = items.map(item => {
    let text: string
    if (item.seriesName === 'K线' && Array.isArray(item.value)) {
      const [, open, close, low, high, volume] = item.value.map(Number)
      text = `开 ${formatNumber(open)} 收 ${formatNumber(close)} 低 ${formatNumber(low)} 高 ${formatNumber(high)} 量 ${formatVolume(volume)}`
    } else {
      const numeric = Number(item.value)
      text = Number.isFinite(numeric) ? (item.seriesName === '成交量' ? formatVolume(numeric) : formatNumber(numeric)) : escapeHtml(item.value)
    }
    return `${item.marker ?? ''}${escapeHtml(item.seriesName)} <strong>${text}</strong>`
  })
  return [title, ...rows].filter(Boolean).join('<br>')
}

function formatKlineDateLabel(value: string, period: Period) {
  return period === 'monthly' ? value.slice(0, 7) : period === 'yearly' ? value.slice(0, 4) : value
}

function defaultKlineZoomRange(total: number, period: Period) {
  const visible = ({ daily: 180, weekly: 156, monthly: 120, quarterly: 80, yearly: 40 } as Partial<Record<Period, number>>)[period] ?? total
  return { start: total > visible ? (total - visible) * 100 / total : 0, end: 100 }
}

function averagePriceFromAmountVolume(amount: number | null | undefined, volume: number | null | undefined) {
  return amount == null || volume == null || !Number.isFinite(amount) || !Number.isFinite(volume) || volume === 0
    ? null : amount / (volume * 100)
}

export function historyOption(rows: EastmoneyAkshareHistoryItem[], period: Period): EChartsCoreOption {
  const dates = rows.map((row) => formatKlineDateLabel(row.date, period))
  const maxVolume = Math.max(...rows.map((row) => row.volume ?? 0), 1)
  const zoomRange = defaultKlineZoomRange(rows.length, period)
  const averagePriceData = rows.map((row) => averagePriceFromAmountVolume(row.amount, row.volume))
  const klineData = rows.map((row, index) => [
    index,
    row.open,
    row.close,
    row.low,
    row.high,
    row.volume ?? 0,
  ])
  return {
    animation: false,
    color: ['#d92d20', '#d97706'],
    tooltip: {
      trigger: 'axis',
      formatter: formatChartTooltip,
    },
    legend: {
      top: 0,
      right: 4,
      itemWidth: 12,
      itemHeight: 8,
      textStyle: { color: '#52637a', fontSize: 12 },
    },
    grid: [
      { left: 58, right: 28, top: 36, bottom: 78 },
    ],
    dataZoom: [
      {
        type: 'inside',
        xAxisIndex: [0],
        start: zoomRange.start,
        end: zoomRange.end,
        filterMode: 'filter',
      },
      {
        type: 'slider',
        xAxisIndex: [0],
        start: zoomRange.start,
        end: zoomRange.end,
        filterMode: 'filter',
        height: 24,
        bottom: 20,
        brushSelect: false,
        showDetail: true,
        showDataShadow: false,
        borderColor: '#dce5f0',
        fillerColor: 'rgba(31, 111, 235, 0.12)',
        handleStyle: {
          color: '#ffffff',
          borderColor: '#8aa4c8',
        },
        textStyle: { color: '#607086', fontSize: 11 },
      },
    ],
    xAxis: [
      {
        type: 'category',
        data: dates,
        boundaryGap: true,
        axisTick: { alignWithLabel: true },
        axisLabel: { color: '#607086' },
      },
    ],
    yAxis: [
      { type: 'value', scale: true, axisLabel: { color: '#607086' }, splitLine: { lineStyle: { color: '#edf1f7' } } },
    ],
    series: [
      {
        name: 'K线',
        type: 'custom',
        data: klineData,
        encode: { x: 0, y: [1, 2, 3, 4] },
        renderItem: (params: any, api: any) => {
          const xValue = api.value(0)
          const open = api.value(1)
          const close = api.value(2)
          const low = api.value(3)
          const high = api.value(4)
          const volume = api.value(5)
          const x = api.coord([xValue, close])[0]
          const openY = api.coord([xValue, open])[1]
          const closeY = api.coord([xValue, close])[1]
          const lowY = api.coord([xValue, low])[1]
          const highY = api.coord([xValue, high])[1]
          const categoryWidth = api.size([1, 0])[0]
          const normalized = Math.max(0.12, Math.min(1, volume / maxVolume))
          const width = Math.max(4, categoryWidth * (0.18 + normalized * 0.62))
          const color = close >= open ? '#d92d20' : '#079455'
          const bodyTop = Math.min(openY, closeY)
          const bodyHeight = Math.max(2, Math.abs(closeY - openY))
          const clipRect = params.coordSys
          return {
            type: 'group',
            children: [
              {
                type: 'line',
                shape: { x1: x, y1: highY, x2: x, y2: lowY },
                style: { stroke: color, lineWidth: 1 },
              },
              {
                type: 'rect',
                shape: graphic.clipRectByRect(
                  { x: x - width / 2, y: bodyTop, width, height: bodyHeight },
                  { x: clipRect.x, y: clipRect.y, width: clipRect.width, height: clipRect.height },
                ),
                style: { fill: color, stroke: color },
              },
            ],
          }
        },
      },
      {
        name: '均价',
        type: 'line',
        data: averagePriceData,
        symbol: 'none',
        smooth: true,
        lineStyle: { color: '#d97706', width: 1.5 },
      },
    ],
  }
}

export function intradayOption(rows: EastmoneyAkshareIntradayItem[], period: Period): EChartsCoreOption {
  const showDateInIntradayAxis = period === 'five_day'
  const times = rows.map((row) => {
    const date = row.time.slice(5, 10)
    const time = row.time.slice(11, 16)
    return showDateInIntradayAxis ? `${date} ${time}` : time
  })
  const showIntradayTimeLabel = (_index: number, value: string) => {
    const time = value.slice(-5)
    return time === '09:30'
      || time === '10:30'
      || time === '11:30'
      || time === '13:30'
      || time === '14:30'
      || time === '15:00'
      || time === '16:00'
  }
  return {
    animation: false,
    color: ['#1f6feb', '#d97706', '#6b7280'],
    tooltip: {
      trigger: 'axis',
      formatter: formatChartTooltip,
    },
    legend: {
      top: 0,
      right: 4,
      itemWidth: 12,
      itemHeight: 8,
      textStyle: { color: '#52637a', fontSize: 12 },
    },
    grid: [
      { left: 58, right: 28, top: 36, height: 220 },
      { left: 58, right: 28, top: 290, height: 78 },
    ],
    xAxis: [
      {
        type: 'category',
        data: times,
        boundaryGap: false,
        axisLabel: { show: false },
        axisTick: { show: false },
      },
      {
        type: 'category',
        data: times,
        gridIndex: 1,
        axisLabel: {
          color: '#607086',
          interval: showIntradayTimeLabel,
          hideOverlap: true,
          margin: 10,
        },
      },
    ],
    yAxis: [
      {
        type: 'value',
        scale: true,
        splitNumber: 4,
        axisLabel: { color: '#607086', margin: 10 },
        splitLine: { lineStyle: { color: '#edf1f7' } },
      },
      {
        type: 'value',
        gridIndex: 1,
        splitNumber: 3,
        axisLabel: {
          color: '#607086',
          margin: 10,
          formatter: (value: number) => compact(value),
        },
        splitLine: { lineStyle: { color: '#edf1f7' } },
      },
    ],
    series: [
      {
        name: '最新',
        type: 'line',
        data: rows.map((row) => row.close),
        smooth: true,
        symbol: 'none',
        lineStyle: { width: 2 },
      },
      {
        name: '均价',
        type: 'line',
        data: rows.map((row) => row.average_price),
        symbol: 'none',
        lineStyle: { width: 1 },
      },
      {
        name: '成交量',
        type: 'bar',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: rows.map((row) => row.volume),
        barMaxWidth: 12,
      },
    ],
  }
}
