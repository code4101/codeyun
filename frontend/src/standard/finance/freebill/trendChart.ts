import { BarChart, type BarSeriesOption } from 'echarts/charts'
import {
  GridComponent,
  TooltipComponent,
  type GridComponentOption,
  type TooltipComponentOption,
} from 'echarts/components'
import * as echarts from 'echarts/core'
import type { ComposeOption } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import type { FreebillStandardNature } from '@/api/freebill'
import { FREEBILL_NATURE_DIRECTION_COLORS, formatSignificantUnitNumber, type getTrendPeriods } from './trendPresentation'

echarts.use([BarChart, GridComponent, TooltipComponent, CanvasRenderer])

export const createTrendChart = echarts.init

type TrendChartOption = ComposeOption<BarSeriesOption | GridComponentOption | TooltipComponentOption>
type TrendPeriods = ReturnType<typeof getTrendPeriods>

function shouldShowTrendAxisLabel(
  index: number,
  items: Array<{ axisAnchor: boolean }>,
  labelStep: number,
) {
  if (items.length <= 18) return true
  if (items[index]?.axisAnchor) return true
  if (items[index - 1]?.axisAnchor || items[index + 1]?.axisAnchor) return false
  return index % labelStep === 0
}

export function buildTrendChartOption(items: TrendPeriods, nature: FreebillStandardNature): TrendChartOption {
  const labelStep = Math.max(1, Math.ceil(items.length / 18))
  const trendColors = FREEBILL_NATURE_DIRECTION_COLORS[nature]
  const series: BarSeriesOption[] = nature === '流水'
    ? [
        {
          name: '收支',
          type: 'bar',
          cursor: 'pointer',
          barWidth: 18,
          data: items.map((item) => Number(item.other || 0)),
          itemStyle: {
            borderRadius: [3, 3, 0, 0],
            color: trendColors.收支,
          },
          emphasis: {
            focus: 'series',
          },
        },
      ]
    : [
        {
          name: '支出',
          type: 'bar',
          cursor: 'pointer',
          barWidth: 18,
          barGap: '-100%',
          data: items.map((item) => Number(item.expense || 0)),
          itemStyle: {
            borderRadius: [3, 3, 0, 0],
            color: trendColors.支出,
          },
          emphasis: {
            focus: 'series',
          },
        },
        {
          name: '收入',
          type: 'bar',
          cursor: 'pointer',
          barWidth: 18,
          data: items.map((item) => -Number(item.income || 0)),
          itemStyle: {
            borderRadius: [0, 0, 3, 3],
            color: trendColors.收入,
          },
          emphasis: {
            focus: 'series',
          },
        },
      ]
  return {
    animationDuration: 180,
    color: [trendColors.支出, trendColors.收支, trendColors.收入],
    grid: {
      top: 12,
      right: 12,
      bottom: 26,
      left: 54,
      containLabel: false,
    },
    tooltip: {
      trigger: 'item',
      borderColor: '#dfe5ee',
      confine: true,
      formatter: params => buildTrendTooltip(params, items, nature),
      padding: [7, 9],
      textStyle: {
        color: '#1f2937',
        fontSize: 12,
      },
    },
    xAxis: {
      type: 'category',
      data: items.map((item) => item.axisLabel),
      axisLine: {
        onZero: true,
        lineStyle: {
          color: '#cbd5e1',
        },
      },
      axisTick: {
        show: false,
      },
      axisLabel: {
        color: '#334155',
        fontSize: 11,
        interval: (index: number) => shouldShowTrendAxisLabel(index, items, labelStep),
      },
    },
    yAxis: {
      type: 'value',
      axisLabel: {
        color: '#64748b',
        fontSize: 11,
        formatter: (value: number) => (value === 0 ? '0' : formatSignificantUnitNumber(Math.abs(value))),
      },
      axisLine: {
        show: false,
      },
      axisTick: {
        show: false,
      },
      splitLine: {
        lineStyle: {
          color: '#edf1f6',
        },
      },
    },
    series,
  }
}

function buildTrendTooltip(params: unknown, items: TrendPeriods, nature: FreebillStandardNature) {
  const points = Array.isArray(params) ? params : [params]
  const firstPoint = points[0] as { dataIndex?: number } | undefined
  const item = items[Number(firstPoint?.dataIndex ?? 0)]
  if (!item) return ''
  const trendColors = FREEBILL_NATURE_DIRECTION_COLORS[nature]
  const lines = nature === '流水'
    ? [buildTrendTooltipLine('收支', trendColors.收支, item.other)]
    : [
        buildTrendTooltipLine('支出', trendColors.支出, item.expense),
        buildTrendTooltipLine('收入', trendColors.收入, item.income),
      ]
  return [
    `<div style="font-weight:650;margin-bottom:5px;">${escapeHtml(item.fullPeriod)}</div>`,
    ...lines,
  ].join('')
}

function buildTrendTooltipLine(label: string, color: string, value: number | null | undefined) {
  return `<div><span style="display:inline-block;width:7px;height:7px;background:${color};margin-right:6px;"></span>${label} ${formatSignificantUnitNumber(Number(value || 0))}</div>`
}

function escapeHtml(value: string) {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;')
}
