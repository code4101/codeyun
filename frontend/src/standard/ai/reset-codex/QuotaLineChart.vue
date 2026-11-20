<script setup lang="ts">
import QuotaLineChart from '@lingnet/quota/QuotaLineChart.vue'
import type { LineChartData } from './chartTypes'
defineProps<{ data: LineChartData | null; height?: number }>()
</script>
<template><QuotaLineChart :data="data" :height="height" /></template>
