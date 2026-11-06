<template>
  <div ref="container" class="daily-chart" role="img" aria-label="最近14天每日消耗堆叠柱图与CC错误总数折线图"></div>
  <p class="daily-note">最近 14 天 · 左轴消耗（美元），今日持续累计 · 右轴错误（次），每天 00:00 更新昨日 · 未采集日期留空</p>
  <p class="daily-note">CC 错误包含网页 SDK、CLI 及子 agent 的已记录错误和重试；CLI 未记录的重试无法补算</p>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { HahaModelDay, HahaModelUsageResponse } from '@/api/codexSetup'

echarts.use([BarChart, LineChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])
const props = defineProps<{
  days: HahaModelDay[]
  codehubErrors: NonNullable<HahaModelUsageResponse['codehub_errors']>
}>()
const container = ref<HTMLDivElement>()
const categories = [
  { key: 'claude', label: 'Claude', color: '#22c55e' },
  { key: 'gpt', label: 'GPT', color: '#3b82f6' },
  { key: 'gemini', label: 'Gemini', color: '#a78bfa' },
  { key: 'qwen', label: 'Qwen', color: '#f59e0b' },
]
let chart: echarts.ECharts | undefined
let observer: ResizeObserver | undefined

function render() {
  const today = new Date(`${new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' })}T12:00:00`)
  const dates = Array.from({ length: 14 }, (_, index) => {
    const day = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 13 + index)
    return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, '0')}-${String(day.getDate()).padStart(2, '0')}`
  })
  const byDate = new Map(props.days.map(day => [day.date, day.values]))
  const codehubByDate = new Map(props.codehubErrors.filter(day => day.error_total != null).map(day => [day.date, day]))
  const errorLabels: Record<string, string> = {
    timeout: '超时', rate_limit: '限流', authentication: '认证失败',
    connection: '连接失败', quota: '额度不足', other: '其他',
  }
  const errorLabel = (key: string) => /^http_\d{3}$/.test(key) ? key.replace('http_', 'HTTP ') : (errorLabels[key] ?? '其他')
  const total = (key: string) => dates.reduce((sum, date) => sum + (byDate.get(date)?.[key] ?? 0), 0)
  // Sort the visible window's totals; colors remain attached to their keys.
  const sorted = categories.filter(category => total(category.key) > 0)
    .sort((a, b) => total(b.key) - total(a.key))
  const dailyOrder = dates.map(date => [...sorted].sort((a, b) =>
    (byDate.get(date)?.[b.key] ?? 0) - (byDate.get(date)?.[a.key] ?? 0)))
  chart?.setOption({
    color: sorted.map(category => category.color),
    animation: false,
    grid: { top: 64, right: 42, bottom: 26, left: 52 },
    legend: { data: [...sorted.map(category => category.label), 'CC 错误'], top: 0, itemWidth: 12, itemHeight: 10, textStyle: { color: '#94a3b8', fontSize: 11 } },
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'shadow' },
      // The day's ranking differs from the 14-day legend ranking. Zero and
      // missing values do not contribute a row to the day's breakdown.
      formatter: (input: unknown) => {
        const params = (Array.isArray(input) ? input : [input]) as {
          seriesName: string; value: number | null; dataIndex: number
        }[]
        const date = dates[params[0]?.dataIndex ?? -1] ?? ''
        const rows = params.filter(row => categories.some(category => category.label === row.seriesName) && row.value != null && Number(row.value) > 0)
          .sort((a, b) => Number(b.value) - Number(a.value))
        const details = rows.map(row => {
          const category = categories.find(item => item.label === row.seriesName)
          if (!category) return ''
          return `<div style="display:flex;align-items:center;gap:8px;margin-top:6px"><span style="width:10px;height:10px;border-radius:50%;background:${category.color}"></span><span>${category.label}</span><strong style="margin-left:auto;padding-left:20px">$${Number(row.value).toFixed(2)}</strong></div>`
        }).join('')
        // Sum the original daily values, independently of legend visibility.
        const dailyTotal = categories.reduce((sum, category) => sum + (byDate.get(date)?.[category.key] ?? 0), 0)
        const summary = `<div style="display:flex;gap:8px;margin-top:8px;padding-top:8px;border-top:1px solid #e2e8f0"><span>当日总计</span><strong style="margin-left:auto;padding-left:20px">$${dailyTotal.toFixed(2)}</strong></div>`
        const errorSection = (label: string, color: string, count: number | null | undefined, counts: Record<string, number> = {}) => {
          if (count == null) return ''
          const breakdown = Object.entries(counts).filter(([, value]) => value > 0)
            .sort((a, b) => b[1] - a[1])
            .map(([key, value]) => `<div style="display:flex;gap:8px;margin-top:6px"><span>${errorLabel(key)}</span><strong style="margin-left:auto;padding-left:20px">${value} 次</strong></div>`).join('')
          return `<div style="display:flex;gap:8px;margin-top:8px;padding-top:8px;border-top:1px solid #e2e8f0;color:${color}"><span>${label}总计</span><strong style="margin-left:auto;padding-left:20px">${count} 次</strong></div>${breakdown}`
        }
        const codehub = codehubByDate.get(date)
        return `${date}${byDate.has(date) ? summary : ''}${details}${errorSection('CC 错误', '#ef4444', codehub?.error_total, codehub?.error_categories)}`
      },
    },
    xAxis: {
      type: 'category', data: dates,
      axisLabel: { color: '#94a3b8', showMinLabel: true, showMaxLabel: true, formatter: (date: string) => `${Number(date.slice(5, 7))}/${Number(date.slice(8))}` },
      axisLine: { lineStyle: { color: '#dce5f0' } }, axisTick: { show: false },
    },
    yAxis: [{
      type: 'value', min: 0,
      axisLabel: { color: '#94a3b8', formatter: (value: number) => `$${value}` },
      splitLine: { lineStyle: { color: '#e8eef7' } },
    }, {
      type: 'value', min: 0, minInterval: 1,
      axisLabel: { color: '#ef4444' },
      splitLine: { show: false },
    }],
    // ECharts stacks by series order, which is shared by every date. Give each
    // daily rank its own series per category so every bar can order separately.
    // Reusing category names keeps legend toggles and tooltip labels consistent.
    series: [...sorted.flatMap((_, rank) => sorted.map(({ key, label, color }) => ({
      name: label, type: 'bar', stack: 'daily', barMaxWidth: 36,
      itemStyle: { color },
      data: dates.map((date, index) => dailyOrder[index]?.[rank]?.key === key
        ? (byDate.get(date)?.[key] || null) : null),
      emphasis: { focus: 'series' },
    }))), {
      name: 'CC 错误', type: 'line', yAxisIndex: 1, z: 5,
      itemStyle: { color: '#ef4444' }, lineStyle: { color: '#ef4444', width: 2 },
      symbol: 'circle', symbolSize: 6, showAllSymbol: true, connectNulls: false,
      data: dates.map(date => codehubByDate.get(date)?.error_total ?? null),
    }],
  }, true)
}
onMounted(() => {
  if (!container.value) return
  chart = echarts.init(container.value)
  render()
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(container.value)
})
watch(() => [props.days, props.codehubErrors], render, { deep: true })
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose() })
</script>

<style scoped>
.daily-chart { width: 100%; height: 236px; margin-top: 16px; }
.daily-note { margin: 4px 0 0; color: #94a3b8; font-size: 11px; }
</style>
