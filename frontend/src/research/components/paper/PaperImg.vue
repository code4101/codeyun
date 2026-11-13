<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { http } from '@/research/api/http'

/** 论文网页版里的图：在正文滚动容器内提前加载，带登录态取回并转成本地地址。 */
/** q：斜排的字（饼图沿半径的标签等）的旋转矩形，c 中心、len 沿字方向的长（占图宽）、th 字行厚（占图高）、rot 顺时针转角；有 q 就按它旋转摆放 */
export interface ImgQuad { c: [number, number]; len: number; th: number; rot: number }
export interface ImgOcr { r: number; v?: number; lines: { b: [number, number, number, number]; lh: number; n?: number; zh: string; bg: string; q?: ImgQuad }[] }
/** ocr：图里文字的中文译文，盖在原文位置上、在原文框里居中；悬停一条露出英文原文。 */
/** big：看大图时铺满窗口，取原图（正文里取的是后端压缩过的显示版） */
const props = defineProps<{ src: string; ocr?: ImgOcr | null; big?: boolean }>()
const url = ref('')
const el = ref<HTMLElement | null>(null)
const img = ref<HTMLImageElement | null>(null)
const shownH = ref(0)
/** 看大图时按原图宽高比放大到铺满窗口（小图也放大） */
const ratio = ref(0)
const bigStyle = computed(() => props.big && ratio.value ? { width: `min(calc(100vw - 64px), calc((100dvh - 64px) * ${ratio.value}))` } : undefined)
const sizer = new ResizeObserver(es => { shownH.value = es[0]?.contentRect.height ?? 0 })
watch(img, (i, old) => { if (old) sizer.unobserve(old); if (i) sizer.observe(i) })
// 底色深就用白字
const ink = (bg: string) => {
  const n = parseInt(bg.slice(1), 16)
  return ((n >> 16) * 299 + ((n >> 8) & 255) * 587 + (n & 255) * 114) / 1000 < 140 ? '#fff' : '#111827'
}
// 译文按 em 估宽：汉字 1em，其余约 0.55em
const ems = (t: string) => [...t].reduce((n, c) => n + (c.charCodeAt(0) > 0x2e80 ? 1 : 0.55), 0)
/** 字号取三者最小：原文字号（v2 的 lh；旧数据 lh 是整行框高，打 0.78 折）、单行时汉字字高（约 0.88em）不高过原文墨迹框、整句塞得进原框宽。 */
const labels = computed(() => (props.ocr?.lines ?? []).map(l => {
  const H = shownH.value, n = l.n ?? 1, v2 = (props.ocr?.v ?? 0) >= 2
  if (l.q) {
    const W = H / (props.ocr?.r || 1)
    const size = Math.min(l.lh * H, l.q.th * H / 0.88, l.q.len * W / ems(l.zh) * 0.92)
    return {
      zh: l.zh, multi: false,
      style: {
        left: `${l.q.c[0] * 100}%`, top: `${l.q.c[1] * 100}%`, width: `${l.q.len * 100}%`, height: `${l.q.th * H}px`,
        transform: `translate(-50%, -50%) rotate(${l.q.rot}deg)`,
        fontSize: `${Math.max(6, size)}px`, background: l.bg, color: ink(l.bg),
      },
    }
  }
  const size = Math.min(
    l.lh * H * (v2 ? 1 : 0.78),
    v2 && n === 1 ? l.b[3] * H / 0.88 : Infinity,
    l.b[2] * H / (props.ocr?.r || 1) * n / ems(l.zh) * 0.92,
  )
  return {
    zh: l.zh,
    multi: n > 1,
    style: {
      left: `${l.b[0] * 100}%`, top: `${l.b[1] * 100}%`, width: `${l.b[2] * 100}%`, minHeight: `${l.b[3] * 100}%`,
      fontSize: `${Math.max(6, size)}px`, background: l.bg, color: ink(l.bg),
    },
  }
}))
let seen: IntersectionObserver | null = null
const loading = ref(false)
const failed = ref(false)
const request = new AbortController()
let disposed = false
async function loadImage() {
  if (loading.value || url.value || disposed) return
  loading.value = true; failed.value = false
  for (let k = 0; k < 3 && !disposed; k++) {
    try {
      const response = await http.get<Blob>(props.src, { responseType: 'blob', timeout: 30_000, signal: request.signal, params: props.big ? { full: 1 } : undefined })
      if (!disposed) url.value = URL.createObjectURL(response.data)
      break
    } catch (e) {
      if (disposed || (e as { response?: { status?: number } }).response?.status === 404 || k === 2) break
      await new Promise(r => setTimeout(r, 3000 * (k + 1)))
    }
  }
  loading.value = false; failed.value = !url.value && !disposed
}
onMounted(() => {
  if (props.big) { void loadImage(); return }
  // rootMargin 不会扩展中间祖先的裁切区域；必须把正文滚动容器设为 root，预加载才有效。
  let root: HTMLElement | null = null
  for (let p = el.value?.parentElement; p; p = p.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(p).overflowY)) { root = p; break }
  }
  seen = new IntersectionObserver(es => {
    if (!es.some(e => e.isIntersecting)) return
    seen?.disconnect()
    void loadImage()
  }, { root, rootMargin: '1200px 0px' })
  if (el.value) seen.observe(el.value)
})
onBeforeUnmount(() => { disposed = true; request.abort(); seen?.disconnect(); sizer.disconnect(); if (url.value) URL.revokeObjectURL(url.value) })
</script>

<template>
  <span ref="el" class="img" :class="{ big, pending: !url }">
    <button v-if="failed" class="retry" @click.stop="loadImage">加载失败，重试</button>
    <span v-else-if="!url" class="loading" role="status">{{ loading ? '图片加载中…' : '图片待加载' }}</span>
    <img v-if="url" ref="img" :src="url" alt="" :style="bigStyle" @load="e => { const i = e.target as HTMLImageElement; ratio = i.naturalWidth / (i.naturalHeight || 1) }" />
    <template v-if="url && shownH"><span v-for="(l, k) in labels" :key="k" class="zh" :class="{ multi: l.multi }" :style="l.style">{{ l.zh }}</span></template>
  </span>
</template>

<style scoped>
.img { position: relative; display: inline-block; min-width: 120px; min-height: 80px; max-width: 100%; }
.img.pending { display: inline-flex; align-items: center; justify-content: center; background: #f8fafc; }
.loading, .retry { margin: 8px; font-size: 12px; color: #94a3b8; }
.retry { padding: 4px; border: 0; background: transparent; color: #64748b; cursor: pointer; }
.img img { display: block; max-width: 100%; max-height: 640px; }
.img.big img { max-width: calc(100vw - 64px); max-height: calc(100dvh - 64px); background: #fff; }
.zh { position: absolute; display: flex; align-items: center; justify-content: center; text-align: center; padding: 0 1px; line-height: 1.2; white-space: nowrap;
  font-family: system-ui, -apple-system, 'PingFang SC', sans-serif; transition: opacity .12s; }
.zh:not(.multi) { line-height: 1; }
.zh.multi { white-space: normal; overflow-wrap: anywhere; }
.zh:hover { opacity: 0; }
</style>
