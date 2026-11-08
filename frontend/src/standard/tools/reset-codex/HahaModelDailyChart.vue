<script setup lang="ts">
import HahaModelDailyChart from '@lingnet/quota/HahaModelDailyChart.vue'
import type { HahaModelDay, HahaModelUsageResponse } from '@/api/codexSetup'
defineProps<{ days: HahaModelDay[]; codehubErrors: NonNullable<HahaModelUsageResponse['codehub_errors']> }>()
</script>
<template><HahaModelDailyChart :days="days" :codehub-errors="codehubErrors" /></template>
