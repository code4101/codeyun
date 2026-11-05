<template>
  <div class="errors-title">每日错误请求</div>
  <div v-if="days.length || codehubDays.length" ref="container" class="errors-chart" role="img" aria-label="最近14天网站错误总数和CodeHub最终失败折线图"></div>
  <p v-else class="errors-note">尚未采集错误统计</p>
  <p class="errors-note">每天 00:00 更新昨日 · 网站错误含重试，设备无法区分</p>
  <p class="errors-note">CodeHub：Claude Code 最终失败（不含重试）；按当前配置归属 hahamodel</p>
  <p v-if="error" class="errors-note">{{ error }}</p>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { HahaModelUsageResponse } from '@/api/codexSetup'

echarts.use([LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer])
const props = defineProps<{ days: NonNullable<HahaModelUsageResponse['daily_errors']>; codehubDays: NonNullable<HahaModelUsageResponse['codehub_errors']>; error?: string }>()
const container = ref<HTMLDivElement>()
let chart: echarts.ECharts | undefined
let observer: ResizeObserver | undefined

async function render() {
  await nextTick()
  if (!container.value) { observer?.disconnect(); chart?.dispose(); chart = undefined; return }
  if (!chart) {
    chart = echarts.init(container.value)
    observer = new ResizeObserver(() => chart?.resize())
    observer.observe(container.value)
  }
  // Completed Shanghai days; explicit UTC arithmetic avoids browser timezone
  // and daylight-saving differences when generating the fixed 14-day window.
  const shanghai = new Date(Date.now() + 8 * 3600_000)
  const end = Date.UTC(shanghai.getUTCFullYear(), shanghai.getUTCMonth(), shanghai.getUTCDate())
  const dates = Array.from({ length: 14 }, (_, i) => new Date(end - (14 - i) * 86400_000).toISOString().slice(0, 10))
  const byDate = new Map(props.days.map(day => [day.date, day.total]))
  const codehub = new Map(props.codehubDays.map(day => [day.date, day.final_errors]))
  chart.setOption({
    animation: false, color: ['#ef4444', '#8b5cf6'],
    grid: { top: 30, right: 12, bottom: 28, left: 52 },
    legend: { top: 0, itemWidth: 12, textStyle: { color: '#94a3b8', fontSize: 10 } },
    tooltip: { trigger: 'axis', valueFormatter: (value: unknown) => `${value} 次` },
    xAxis: {
      type: 'category', data: dates,
      axisLabel: { color: '#94a3b8', showMinLabel: true, showMaxLabel: true, formatter: (date: string) => `${Number(date.slice(5, 7))}/${Number(date.slice(8))}` },
      axisLine: { lineStyle: { color: '#dce5f0' } }, axisTick: { show: false },
    },
    yAxis: { type: 'value', min: 0, minInterval: 1, axisLabel: { color: '#94a3b8' }, splitLine: { lineStyle: { color: '#e8eef7' } } },
    series: [{ name: '网站错误总数', type: 'line', connectNulls: false, symbolSize: 5,
      data: dates.map(date => byDate.get(date) ?? null) },
      { name: 'CodeHub Claude 最终失败', type: 'line', connectNulls: false, symbolSize: 5,
        data: dates.map(date => codehub.get(date) ?? null) }],
  }, true)
}
onMounted(render)
watch(() => [props.days, props.codehubDays], render, { deep: true })
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose() })
</script>

<style scoped>
.errors-title { margin-top: 20px; font-size: 12px; }
.errors-chart { height: 150px; width: 100%; margin-top: 8px; }
.errors-note { margin: 4px 0 0; color: #94a3b8; font-size: 11px; }
</style>
