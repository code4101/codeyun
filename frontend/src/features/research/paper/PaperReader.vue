<script setup lang="ts">
import { onBeforeUnmount, ref, watchEffect } from 'vue'
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import PaperPdf from './PaperPdf'

const props = defineProps<{ paper: string; title: string; src?: string }>()
const host = ref<HTMLElement>()
let root: Root | undefined

watchEffect(() => {
  if (!host.value) return
  root ??= createRoot(host.value)
  root.render(createElement(PaperPdf, { paper: props.paper, title: props.title, src: props.src }))
})
onBeforeUnmount(() => root?.unmount())
</script>

<template><div ref="host" /></template>
