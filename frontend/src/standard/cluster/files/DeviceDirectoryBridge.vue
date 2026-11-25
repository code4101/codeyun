<template>
  <div ref="host" />
  <Teleport v-if="configTarget && slots['config-after']" :to="configTarget">
    <slot name="config-after" />
  </Teleport>
  <Teleport v-if="directoryTarget && slots['directory-after']" :to="directoryTarget">
    <slot name="directory-after" />
  </Teleport>
</template>

<script setup lang="ts">
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { onMounted, onUnmounted, shallowRef, useSlots, watchEffect } from 'vue'
import { DeviceDirectoryBrowser, type DeviceDirectoryModel } from './DeviceDirectoryBrowser'

const props = defineProps<{ model: DeviceDirectoryModel }>()
const slots = useSlots()
const host = shallowRef<HTMLDivElement | null>(null)
const configTarget = shallowRef<HTMLDivElement | null>(null)
const directoryTarget = shallowRef<HTMLDivElement | null>(null)
let root: Root | undefined
const captureConfig = (target: HTMLDivElement | null) => { if (root) configTarget.value = target }
const captureDirectory = (target: HTMLDivElement | null) => { if (root) directoryTarget.value = target }

onMounted(() => {
  if (!host.value) return
  root = createRoot(host.value)
  watchEffect(() => root?.render(createElement(DeviceDirectoryBrowser, {
    model: props.model,
    captureConfig: slots['config-after'] ? captureConfig : undefined,
    captureDirectory: slots['directory-after'] ? captureDirectory : undefined,
  })), { flush: 'post' })
})

onUnmounted(() => {
  const mounted = root
  root = undefined
  if (mounted) queueMicrotask(() => mounted.unmount())
})
</script>
