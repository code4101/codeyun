<script setup lang="ts">
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { onBeforeUnmount, ref, watchEffect } from 'vue'
import PaperFaq from './PaperFaq.tsx'
import type { FaqDraft, FaqSource } from './paperFaq'

const props = defineProps<{ paper: string; draft?: FaqDraft | null }>()
const emit = defineEmits<{ consumed: []; openSource: [source: FaqSource] }>()

const host = ref<HTMLElement>()
let root: Root | undefined
watchEffect(() => {
  if (!host.value) return
  root ??= createRoot(host.value)
  root.render(createElement(PaperFaq, {
    paper: props.paper, draft: props.draft,
    onConsumed: () => emit('consumed'), onOpenSource: source => emit('openSource', source),
  }))
})
onBeforeUnmount(() => root?.unmount())
</script>

<template><div ref="host" class="paper-knowledge-host" /></template>

<style scoped>
.paper-knowledge-host { display:flex; flex:1; flex-direction:column; min-height:0; min-width:0; }
</style>
