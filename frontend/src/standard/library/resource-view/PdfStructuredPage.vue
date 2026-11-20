<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getPdfReadingPages, type PdfReadingPage } from '@/api/pdfDocuments'
import { readingFlow } from './ocrReadingFlow'
import { groupReadingFigures, structuredPageBlocks } from './structuredBook'
import PdfPagePreview from './PdfPagePreview.vue'

const props = defineProps<{ pdfId: number; page: number; revision: string; active: boolean; width: number; height: number; cover?: boolean }>()
const emit = defineEmits<{ source: [page: number]; 'text-ready': [root: HTMLElement | null] }>()
const pageData = ref<PdfReadingPage>()
const failed = ref(false)
const retry = ref(0)
const sheet = ref<HTMLElement>()
const text = ref<HTMLElement>()
const groups = computed(() => {
  if (!pageData.value?.available) return []
  const blocks = structuredPageBlocks(pageData.value)
  return groupReadingFigures(readingFlow([{ ...pageData.value, blocks }]))
})
const showOriginal = computed(() => props.cover || (pageData.value !== undefined && !groups.value.length))

watch([() => props.pdfId, () => props.page, () => props.revision, () => props.cover, retry], async (_, __, cleanup) => {
  const request = new AbortController()
  cleanup(() => request.abort())
  pageData.value = undefined
  failed.value = false
  if (props.cover) return
  try {
    const [page] = await getPdfReadingPages(props.pdfId, props.page, props.page, request.signal)
    if (!request.signal.aborted) pageData.value = page
  } catch {
    if (!request.signal.aborted) failed.value = true
  }
}, { immediate: true })

function fitText() {
  const content = text.value
  if (!content?.parentElement) return
  const available = content.parentElement.clientHeight
  if (!available) return
  const resizeText = (factor: number) => content.style.setProperty('--sheet-font-factor', String(factor))
  resizeText(1)
  if (content.offsetHeight <= available) return
  // Reduce the font within the paper's margins. Shrinking the whole text
  // rectangle would also shrink its line width and leave the page half empty.
  let low = 0
  let high = 1
  for (let attempt = 0; attempt < 7; attempt++) {
    const factor = (low + high) / 2
    resizeText(factor)
    if (content.offsetHeight <= available) low = factor
    else high = factor
  }
  resizeText(low || high)
}
let resize: ResizeObserver | undefined
onMounted(() => {
  resize = new ResizeObserver(fitText)
  if (sheet.value) resize.observe(sheet.value)
})
onBeforeUnmount(() => resize?.disconnect())
watch([() => props.active, pageData, showOriginal], async ([active]) => {
  await nextTick()
  fitText()
  await nextTick()
  if (active && props.active) emit('text-ready', groups.value.length ? text.value ?? null : null)
}, { immediate: true, flush: 'post' })
</script>

<template>
  <div ref="sheet" class="structured-sheet">
    <div v-if="showOriginal" class="sheet-preview">
      <PdfPagePreview :pdf-id="pdfId" :page="page" :revision="revision" :width="width" :height="height"
        zoom="page-fit" :text-layer="false" />
    </div>
    <div v-else class="sheet-text-frame">
    <div ref="text" class="sheet-text">
      <template v-for="group in groups" :key="group.kind === 'text' ? group.item.key : group.caption.key">
        <component v-if="group.kind === 'text' && group.item.block" :is="group.item.block.kind === 'heading' ? 'h2' : 'p'"
          class="ocr-text-block" :style="{ textIndent: group.item.block.kind === 'paragraph' ? `${group.item.block.indent_em}em` : undefined }">
          {{ group.item.block.text }}
        </component>
        <button v-else-if="group.kind === 'figure'" type="button" class="ocr-text-block figure-source" @click="emit('source', page)">
          {{ group.caption.block?.text }}
        </button>
      </template>
      <div v-if="failed" role="alert">第 {{ page }} 页读取失败 <button @click="retry++">重试</button></div>
      <div v-else-if="!pageData" role="status">第 {{ page }} 页加载中…</div>
    </div>
  </div></div>
</template>

<style scoped>
.structured-sheet { position: absolute; inset: 0; overflow: hidden; container-type: inline-size; color: var(--reader-text); }
.sheet-preview { position: absolute; inset: 0; display: grid; place-items: center; }
.sheet-text-frame { position: absolute; inset: 7% 8%; }
.sheet-text { font-size: calc(2.7cqw * var(--sheet-font-factor, 1)); line-height: 1.5; overflow-wrap: anywhere; }
.sheet-text p { margin: 0 0 .6em; }
.sheet-text h2 { margin: .7em 0 .35em; font-size: 1.24em; }
.sheet-text button { display: inline-block; padding: 0; border: 0; background: transparent; color: var(--reader-link); font: inherit; cursor: pointer; text-align: left; }
.sheet-text .figure-source { display: block; margin-bottom: .6em; font-size: .85em; }
</style>
