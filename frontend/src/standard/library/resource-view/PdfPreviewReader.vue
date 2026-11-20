<script setup lang="ts">
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import PdfPagePreview from './PdfPagePreview.vue'
import { spreadStart } from '../library/readerPresentation'

// 原文件经公网加载较慢时，页面预览也遵循相同的双页和页序契约。
// 每次换组取消旧请求并回收 object URL，不能把初始单页图片当成完整阅读器。
const props = defineProps<{ pdfId: number; revision: string; page: number; total: number; columns: number; fit: boolean }>()
const emit = defineEmits<{ 'text-ready': [root: HTMLElement | null] }>()
const root = ref<HTMLElement>()
const size = ref({ width: 700, height: 800 })
let resize: ResizeObserver | undefined
onMounted(() => {
  resize = new ResizeObserver(() => {
    if (root.value) size.value = { width: Math.max(240, (root.value.clientWidth - 40 - 16 * (props.columns - 1)) / props.columns), height: Math.max(240, root.value.clientHeight - 24) }
  })
  resize.observe(root.value!)
})
onBeforeUnmount(() => resize?.disconnect())
const pages = computed(() => {
  const first = spreadStart(props.page - 1, props.columns) + 1
  return Array.from({ length: Math.min(props.columns, props.total - first + 1) }, (_, i) => first + i)
})
</script>
<template>
  <div ref="root" class="pdf-preview-reader" :class="{ 'is-fit': fit }" :style="{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }" :aria-label="columns === 2 ? '双页预览阅读' : '单页预览阅读'">
    <div v-for="number in pages" :key="number" class="preview-page" :aria-label="`第 ${number} 页`">
      <PdfPagePreview :pdf-id="pdfId" :revision="revision" :page="number" :width="size.width" :height="size.height" :zoom="fit ? 'page-fit' : 'page-width'" @text-ready="number === page && emit('text-ready', $event)" />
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
