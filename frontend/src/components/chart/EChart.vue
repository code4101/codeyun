<script setup lang="ts">
import { BarChart, HeatmapChart, LineChart, ScatterChart } from 'echarts/charts'
import { DataZoomComponent, GridComponent, LegendComponent, MarkLineComponent, TooltipComponent, VisualMapComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

/** 通用 ECharts 容器：按需注册折线图、柱状图、散点图、热力图与常用组件，option 变化即重绘，随容器宽度自适应。新图表都用它，便于悬停看读数、缩放查看细节。 */
echarts.use([LineChart, BarChart, ScatterChart, HeatmapChart, GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, MarkLineComponent, VisualMapComponent, CanvasRenderer])

const props = withDefaults(defineProps<{ option: echarts.EChartsCoreOption; height?: string }>(), { height: '220px' })
/** 点中数据项（柱、点）时抛出 ECharts 的事件参数，如 { name, dataIndex, seriesName }。 */
const emit = defineEmits<{ click: [params: { name: string; dataIndex: number; seriesName?: string; data?: unknown }] }>()
const el = ref<HTMLDivElement>()
let chart: echarts.ECharts | undefined
let observer: ResizeObserver | undefined

onMounted(() => {
  chart = echarts.init(el.value!)
  chart.setOption(props.option)
  chart.on('click', params => emit('click', params as { name: string; dataIndex: number; seriesName?: string; data?: unknown }))
  observer = new ResizeObserver(() => chart?.resize())
  observer.observe(el.value!)
})
watch(() => props.option, option => chart?.setOption(option, { notMerge: true }), { deep: true })
onBeforeUnmount(() => {
  observer?.disconnect()
  chart?.dispose()
})
</script>

<template>
  <div ref="el" :style="{ width: '100%', height }" />
</template>
