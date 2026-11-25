<script setup lang="ts">
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { FanxiuResourceHover } from './FanxiuResourceHover'

const scope = ref<HTMLElement | null>(null)
const host = ref<HTMLElement | null>(null)
let root: Root | undefined

onMounted(() => {
  if (!host.value) return
  root = createRoot(host.value)
  root.render(createElement(FanxiuResourceHover, { scope: scope.value }))
})

onBeforeUnmount(() => root?.unmount())
</script>

<template>
  <div ref="scope" class="fanxiu-resource-hover-scope">
    <slot />
    <div ref="host" class="fanxiu-resource-hover-scope" />
  </div>
</template>
