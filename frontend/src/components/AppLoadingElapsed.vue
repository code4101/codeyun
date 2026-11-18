<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const props = withDefaults(defineProps<{ startedAt?: number }>(), { startedAt: 0 })
const now = ref(performance.now())
const seconds = computed(() => (Math.max(0, now.value - props.startedAt) / 1000).toFixed(1))
let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => { timer = setInterval(() => { now.value = performance.now() }, 250) })
onBeforeUnmount(() => clearInterval(timer))
</script>

<template><p aria-live="off">总等待 {{ seconds }} 秒</p></template>
