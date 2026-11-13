<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import * as pdfjs from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { errorMessage, http } from '@/research/api/http'

/** 论文左右对照：左边 pdf.js 画原文页面，右边同一页的中文按段落排，每段对齐到原文段落的高度（放不下就顺延）；
 * 悬停任一边的段落，两边一起高亮。译文是 paper.zh.json（scripts/computer_use/boards/translate_papers.py），没译时只显示原文。 */
/** src：只渲染这份 PDF（接口路径，如参考文献原文），不取中文对照、不分两栏。 */
const props = defineProps<{ paper: string; title: string; src?: string }>()
pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

interface Block { b: [number, number, number, number]; en: string; zh: string | null }
interface ZhPage { w: number; h: number; blocks: Block[] }
interface Page { w: number; h: number; blocks: (Block & { i: number })[] }

const pages = ref<Page[]>([])
const translated = ref(false)
const error = ref('')
const pdfUrl = ref('')
const scale = ref(1)
const active = ref('')
const tops = reactive<Record<number, number[]>>({})
const heights = reactive<Record<number, number>>({})
let doc: pdfjs.PDFDocumentProxy | null = null
const root = ref<HTMLElement | null>(null)
const leftCol = ref<HTMLElement | null>(null)

async function load() {
  error.value = ''; pages.value = []; translated.value = false
  try {
    const [blob, zh] = await Promise.all([
      http.get<Blob>(props.src || `/paper-research/papers/${props.paper}/pdf`, { responseType: 'blob', timeout: 30_000 }).then(r => r.data),
      props.src ? null : http.get<{ pages: ZhPage[] }>(`/paper-research/papers/${props.paper}/zh`, { timeout: 30_000 }).then(r => r.data).catch(() => null),
    ])
    if (pdfUrl.value) URL.revokeObjectURL(pdfUrl.value)
    pdfUrl.value = URL.createObjectURL(new Blob([blob], { type: 'application/pdf' }))
    doc = await pdfjs.getDocument({ data: new Uint8Array(await blob.arrayBuffer()) }).promise
    const sizes = await Promise.all(Array.from({ length: doc.numPages }, (_, n) => doc!.getPage(n + 1).then(p => p.getViewport({ scale: 1 }))))
    translated.value = !!zh
    pages.value = sizes.map((v, n) => ({
      w: v.width, h: v.height,
      blocks: (zh?.pages[n]?.blocks ?? []).map((b, i) => ({ ...b, i })).filter(b => b.zh !== ''),
    }))
    fit()
  } catch (e) { error.value = errorMessage(e) }
}

// 左栏宽决定缩放；宽度变了重画、重排右栏
function fit() {
  const w = leftCol.value?.clientWidth
  const first = pages.value[0]
  if (!w || !first) return
  scale.value = w / first.w
}
let resize: ResizeObserver | null = null
onMounted(() => {
  load()
  resize = new ResizeObserver(() => fit())
  if (root.value) resize.observe(root.value)
})
watch(() => [props.paper, props.src], load)

// 页面进入视口才画，画过的按缩放重画
const drawn = new Map<number, number>()
let seen: IntersectionObserver | null = null
async function draw(n: number) {
  if (!doc || drawn.get(n) === scale.value) return
  drawn.set(n, scale.value)
  const canvas = root.value?.querySelector<HTMLCanvasElement>(`canvas[data-n="${n}"]`)
  if (!canvas) return
  const page = await doc.getPage(n + 1)
  const ratio = window.devicePixelRatio || 1
  const vp = page.getViewport({ scale: scale.value * ratio })
  canvas.width = vp.width; canvas.height = vp.height
  await page.render({ canvas, canvasContext: canvas.getContext('2d')!, viewport: vp }).promise
}
watch([pages, scale], async () => {
  await nextTick()
  seen?.disconnect()
  seen = new IntersectionObserver(es => es.forEach(e => e.isIntersecting && draw(Number((e.target as HTMLElement).dataset.n))), { rootMargin: '600px 0px' })
  root.value?.querySelectorAll('canvas[data-n]').forEach(c => seen!.observe(c))
  layout()
})

// 右栏每段放在原文段落顶部的高度，和上一段重叠就往下顺延
async function layout() {
  await nextTick()
  pages.value.forEach((p, n) => {
    const els = root.value?.querySelectorAll<HTMLElement>(`.zh[data-n="${n}"] .seg`)
    let bottom = 0
    const t: number[] = []
    p.blocks.forEach((b, k) => {
      const top = Math.max(b.b[1] * scale.value, bottom ? bottom + 6 : 0)
      t.push(top)
      bottom = top + (els?.[k]?.offsetHeight ?? 0)
    })
    tops[n] = t
    heights[n] = Math.max(p.h * scale.value, bottom)
  })
}
const box = (b: Block) => ({
  left: `${b.b[0] * scale.value - 2}px`, top: `${b.b[1] * scale.value - 2}px`,
  width: `${(b.b[2] - b.b[0]) * scale.value + 4}px`, height: `${(b.b[3] - b.b[1]) * scale.value + 4}px`,
})
onBeforeUnmount(() => {
  resize?.disconnect(); seen?.disconnect(); doc?.destroy()
  if (pdfUrl.value) URL.revokeObjectURL(pdfUrl.value)
})
</script>

<template>
  <p v-if="error" class="status">论文加载失败：{{ error }}</p>
  <p v-else-if="!pages.length" class="loading">论文加载中…</p>
  <div v-else ref="root" class="reader" :class="{ solo: src }">
    <div v-if="src" class="head"><a :href="pdfUrl" target="_blank" rel="noopener" class="raw">原版 PDF</a></div>
    <div v-else class="head">
      <span>原文</span>
      <span>中文<template v-if="!translated">（还没翻译）</template></span>
      <a :href="pdfUrl" target="_blank" rel="noopener" class="raw">原版 PDF</a>
    </div>
    <div v-for="(p, n) in pages" :key="n" class="row" :style="{ minHeight: `${heights[n] ?? p.h * scale}px` }">
      <div :ref="n === 0 ? (el => { leftCol = el as HTMLElement }) : undefined" class="page" :style="{ height: `${p.h * scale}px` }">
        <canvas :data-n="n" :title="`第 ${n + 1} 页`" />
        <div v-for="b in p.blocks" :key="b.i" class="hit" :class="{ on: active === `${n}-${b.i}` }" :style="box(b)"
          @mouseenter="active = `${n}-${b.i}`" @mouseleave="active = ''" />
        <span class="no">{{ n + 1 }}</span>
      </div>
      <div v-if="!src" class="zh" :data-n="n">
        <p v-for="(b, k) in p.blocks" :key="b.i" class="seg" :class="{ on: active === `${n}-${b.i}`, raw: b.zh == null }"
          :style="{ top: `${tops[n]?.[k] ?? b.b[1] * scale}px` }" @mouseenter="active = `${n}-${b.i}`" @mouseleave="active = ''">{{ b.zh ?? b.en }}</p>
      </div>
    </div>
  </div>
</template>

<style scoped>
.status { color: #b91c1c; }
.loading { color: #8a97a8; }
.reader { display: grid; gap: 12px; }
.head { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 16px; position: sticky; top: 0; z-index: 2; padding: 4px 0; background: #fff; color: #8a97a8; font-size: 12px; }
.head .raw { position: absolute; right: 0; top: 4px; color: #2563eb; }
.row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 16px; }
.page { position: relative; box-shadow: 0 0 0 1px #e5e7eb; background: #fff; }
.page canvas { display: block; width: 100%; height: 100%; }
.hit { position: absolute; border-radius: 3px; }
.hit.on { background: rgb(37 99 235 / 10%); box-shadow: 0 0 0 1px rgb(37 99 235 / 45%); }
.no { position: absolute; right: 6px; bottom: 4px; color: #a3aab5; font-size: 11px; }
.zh { position: relative; }
.seg { position: absolute; left: 0; right: 0; margin: 0; padding: 2px 6px; border-radius: 3px; color: #1f2937; font-size: 13px; line-height: 1.65; }
.seg.raw { color: #9ca3af; }
.seg.on { background: rgb(37 99 235 / 8%); box-shadow: 0 0 0 1px rgb(37 99 235 / 35%); }
.solo .head, .solo .row { grid-template-columns: minmax(0, 1fr); }
.solo .row { max-width: 960px; }
@media (max-width: 760px) {
  .head, .row { grid-template-columns: minmax(0, 1fr); }
  .head span:nth-child(2) { display: none; }
  .zh { min-height: auto; }
  .seg { position: static; }
}
</style>
