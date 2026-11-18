<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const props = withDefaults(defineProps<{ startedAt?: number }>(), { startedAt: 0 })
const now = ref(performance.now())
const seconds = computed(() => Math.floor(Math.max(0, now.value - props.startedAt) / 1000))
let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => { timer = setInterval(() => { now.value = performance.now() }, 1000) })
onBeforeUnmount(() => clearInterval(timer))
</script>

<template><p aria-live="off">总等待 {{ seconds }} 秒</p></template>
