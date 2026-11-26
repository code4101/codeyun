<script setup lang="ts">
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { onBeforeUnmount, shallowRef, watchEffect } from 'vue'
import GenericFileViewer from './GenericFileViewer'

const props = defineProps<{ fileBlob: Blob | null; filename: string; size?: number }>()
const host = shallowRef<HTMLDivElement | null>(null)
let root: Root | undefined

watchEffect(() => {
  if (!host.value) return
  root ??= createRoot(host.value)
  root.render(createElement(GenericFileViewer, {
    fileBlob: props.fileBlob, filename: props.filename, size: props.size,
  }))
}, { flush: 'post' })

onBeforeUnmount(() => root?.unmount())
</script>

<template>
  <div ref="host" class="file-viewer-host" />
</template>

<style scoped>
.file-viewer-host { width: 100%; height: 100%; min-height: 0; }
</style>
