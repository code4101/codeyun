<script setup lang="ts">
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { BatchProfileChart } from './BatchProfileChart'
import type { BatchProfileModel } from './batchProfileModel'

const props = defineProps<{ profile: BatchProfileModel }>()
const host = ref<HTMLDivElement | null>(null)
let root: Root | undefined

function renderProfile() {
  root?.render(createElement(BatchProfileChart, { profile: props.profile }))
}

onMounted(() => {
  if (!host.value) return
  root = createRoot(host.value)
  renderProfile()
})
watch(() => props.profile, renderProfile)
onBeforeUnmount(() => root?.unmount())
</script>

<template>
  <div ref="host"></div>
</template>
