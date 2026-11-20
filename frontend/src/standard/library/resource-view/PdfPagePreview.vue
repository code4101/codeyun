<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { TextContent } from 'pdfjs-dist/types/src/display/api'
import PdfTextAnnotationLayer from './PdfTextAnnotationLayer.vue'
import { getPagePreview } from './pdfPagePreview'

const props = withDefaults(defineProps<{ pdfId: number; page: number; revision: string; width: number; height: number; zoom: string; textLayer?: boolean }>(), { textLayer: true })
const emit = defineEmits<{ 'text-ready': [root: HTMLElement | null]; ready: [] }>()
const image = ref(''), error = ref(false), retry = ref(0)
const naturalSize = ref({ width: 0, height: 0 })
const emptyText: TextContent = { items: [], styles: {}, lang: null }
const viewport = computed(() => {
  const { width, height } = naturalSize.value
  if (!width || !height) return null
  const scale = Math.min(props.width / width, props.zoom === 'page-fit' ? props.height / height : Infinity)
  return { width: width * scale, height: height * scale, rotation: 0 }
})
watch(() => [props.pdfId, props.page, props.revision, retry.value], (_, __, cleanup) => {
  const controller = new AbortController()
  let url = ''
  image.value = ''; error.value = false; naturalSize.value = { width: 0, height: 0 }
  cleanup(() => { controller.abort(); if (url) URL.revokeObjectURL(url) })
  void getPagePreview(props.pdfId, props.page, props.revision, controller.signal).then(blob => {
    if (!controller.signal.aborted) image.value = url = URL.createObjectURL(blob)
  }).catch(() => { if (!controller.signal.aborted) error.value = true })
}, { immediate: true })
function loaded(event: Event) {
  const element = event.target as HTMLImageElement
  naturalSize.value = { width: element.naturalWidth, height: element.naturalHeight }
  emit('ready')
}
</script>
<template>
  <div class="page-preview" :style="viewport ? { width: `${viewport.width}px`, height: `${viewport.height}px` } : { width: `${width}px`, minHeight: `${Math.min(height, 300)}px` }">
    <img v-if="image" :src="image" :alt="`第 ${page} 页`" @load="loaded" @error="error = true" />
    <PdfTextAnnotationLayer v-if="viewport && textLayer" :pdf-id="pdfId" :page-number="page" :source-revision="revision"
      :text-content="emptyText" :viewport="viewport" image-aligned @text-ready="emit('text-ready', $event)" />
    <span v-if="error" class="preview-status" role="alert">第 {{ page }} 页加载失败 <button @click="retry++">重试</button></span>
    <span v-else-if="!viewport" class="preview-status" role="status">第 {{ page }} 页加载中…</span>
  </div>
</template>
<style scoped>
.page-preview { position: relative; flex: none; }
img { display: block; width: 100%; height: 100%; filter: var(--preview-page-filter); }
.preview-status { position: absolute; top: 16px; left: 16px; font-size: 12px; color: var(--reader-muted); }
button { font: inherit; cursor: pointer; }
</style>
