<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import type { PdfReaderDocument } from './pdfSegmentDocument'
import PdfContinuousPage from './PdfContinuousPage.vue'
import { spreadStart } from '../library/readerPresentation'

const props = defineProps<{ document: PdfReaderDocument; pdfId: number; revision: string; page: number; cropEnabled: boolean }>()
const emit = defineEmits<{ 'text-ready': [root: HTMLElement | null]; scale: [percent: number]; 'load-error': [reason: unknown] }>()
const root = ref<HTMLElement>()
const size = ref({ width: 700, height: 800 })
const pages = computed(() => {
  const start = spreadStart(props.page - 1, 2) + 1
  return [start, start + 1].filter(page => page <= props.document.numPages)
})
let resize: ResizeObserver | undefined
onMounted(() => {
  resize = new ResizeObserver(() => {
    if (root.value) size.value = { width: Math.max(240, (root.value.clientWidth - 56) / 2), height: Math.max(240, root.value.clientHeight - 32) }
  })
  resize.observe(root.value!)
})
onBeforeUnmount(() => resize?.disconnect())
</script>
<template>
  <div ref="root" class="pdf-facing-pages" aria-label="双页阅读">
    <div v-for="number in pages" :key="number" class="facing-page" :aria-label="`第 ${number} 页`">
      <PdfContinuousPage :document="document" :page="number" :pdf-id="pdfId" :revision="revision"
        :width="size.width" :height="size.height" zoom="page-fit" :active="number === page" :crop-enabled="cropEnabled"
        @text-ready="number === page && emit('text-ready', $event)" @scale="number === page && emit('scale', $event)" @load-error="emit('load-error', $event)" />
    </div>
  </div>
</template>
<style scoped>
.pdf-facing-pages { display: flex; align-items: flex-start; justify-content: center; gap: 16px; padding: 16px 20px; box-sizing: border-box; width: 100%; height: 100%; min-height: 0; overflow: auto; }
.facing-page { position: relative; flex: 0 0 auto; box-shadow: 0 3px 18px #0002; }
</style>
