<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { fetchPdfPagePreview } from '@/api/pdfDocuments'
import { spreadStart } from '../library/readerPresentation'

// 原文件经公网加载较慢时，页面预览也遵循相同的双页和页序契约。
// 每次换组取消旧请求并回收 object URL，不能把初始单页图片当成完整阅读器。
const props = defineProps<{ pdfId: number; page: number; total: number; columns: number; fit: boolean }>()
const pages = computed(() => {
  const first = spreadStart(props.page - 1, props.columns) + 1
  return Array.from({ length: Math.min(props.columns, props.total - first + 1) }, (_, i) => first + i)
})
const images = ref<Record<number, string>>({})
const errors = ref<Record<number, boolean>>({})
const retry = ref(0)
watch(() => [props.pdfId, pages.value, retry.value] as const, ([id, numbers], _, cleanup) => {
  const controller = new AbortController()
  const urls: string[] = []
  images.value = {}; errors.value = {}
  cleanup(() => { controller.abort(); urls.forEach(url => URL.revokeObjectURL(url)) })
  for (const number of numbers) {
    void fetchPdfPagePreview(id, number, controller.signal).then(blob => {
      if (controller.signal.aborted) return
      const url = URL.createObjectURL(blob)
      urls.push(url); images.value[number] = url
    }).catch(() => { if (!controller.signal.aborted) errors.value[number] = true })
  }
}, { immediate: true })
</script>
<template>
  <div class="pdf-preview-reader" :class="{ 'is-fit': fit }" :style="{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }" :aria-label="columns === 2 ? '双页预览阅读' : '单页预览阅读'">
    <div v-for="number in pages" :key="number" class="preview-page" :aria-label="`第 ${number} 页`">
      <img v-if="images[number]" :src="images[number]" :alt="`第 ${number} 页预览`" />
      <span v-else-if="errors[number]" class="preview-status" role="alert">第 {{ number }} 页加载失败 <button @click="retry++">重试</button></span>
      <span v-else class="preview-status" role="status">第 {{ number }} 页加载中…</span>
    </div>
  </div>
</template>
<style scoped>
.pdf-preview-reader { display: grid; gap: 16px; flex: 1; min-height: 0; min-width: 0; overflow: auto; padding: 12px 20px; box-sizing: border-box; }
.preview-page { display: flex; justify-content: center; align-items: flex-start; min-width: 0; min-height: 0; }
.preview-page img { display: block; max-width: 100%; height: auto; object-fit: contain; box-shadow: 0 3px 18px #0002; filter: var(--preview-page-filter); }
.is-fit { overflow: hidden; }
.is-fit .preview-page img { max-height: 100%; }
.preview-status { align-self: center; font-size: 12px; color: var(--reader-muted); }
.preview-status button { font: inherit; cursor: pointer; }
</style>
