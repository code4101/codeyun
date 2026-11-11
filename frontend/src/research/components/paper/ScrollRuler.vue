<script setup lang="ts">
/** 正文滚动条旁的概览条：按整篇高度比例，在各章开头画分隔线（悬停看章名），每条高亮画一个黄块；点哪里跳到哪里。
 * 滚动容器取正文最近的可竖滚祖先；概览条 fixed 贴在它的滚动条左边，高度和滚动条轨道一致。 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{ root: HTMLElement | null; sections: { id: string; name: string }[]; version: number }>()

interface Mark { id: string; top: number; h: number }
const box = ref<{ left: number; top: number; height: number } | null>(null)
const secs = ref<(Mark & { name: string })[]>([])
const hls = ref<Mark[]>([])
let scroller: HTMLElement | null = null

function findScroller(el: HTMLElement | null): HTMLElement | null {
  for (let e = el?.parentElement; e; e = e.parentElement) if (/auto|scroll/.test(getComputedStyle(e).overflowY)) return e
  return null
}

let raf = 0
function measure() {
  cancelAnimationFrame(raf)
  raf = requestAnimationFrame(() => {
    scroller ??= findScroller(props.root)
    const s = scroller
    if (!s || !props.root || s.scrollHeight <= s.clientHeight) { box.value = null; return }
    const r = s.getBoundingClientRect(), total = s.scrollHeight, track = s.clientHeight
    const bar = s.offsetWidth - s.clientWidth // 占位滚动条宽度；macOS 浮动滚动条是 0，留出它浮出来的位置
    box.value = { left: r.right - Math.max(bar, 10) - 8, top: r.top, height: track }
    const y = (el: Element) => (el.getBoundingClientRect().top - r.top + s.scrollTop) / total
    secs.value = props.sections.flatMap(x => {
      const el = props.root!.querySelector(`[id="${CSS.escape(x.id)}"]`)
      return el ? [{ id: x.id, name: x.name, top: y(el), h: 0 }] : []
    })
    const byId = new Map<string, [number, number]>()
    for (const m of props.root.querySelectorAll<HTMLElement>('mark[data-hl]')) {
      const a = y(m), b = a + m.getBoundingClientRect().height / total, v = byId.get(m.dataset.hl!)
      byId.set(m.dataset.hl!, v ? [Math.min(v[0], a), Math.max(v[1], b)] : [a, b])
    }
    hls.value = [...byId].map(([id, [a, b]]) => ({ id, top: a, h: b - a }))
  })
}

function go(id: string, isHl: boolean) {
  const el = props.root?.querySelector(isHl ? `mark[data-hl="${id}"]` : `[id="${CSS.escape(id)}"]`)
  el?.scrollIntoView({ block: isHl ? 'center' : 'start' })
}

const ro = new ResizeObserver(measure)
watch(() => props.root, (el, old) => { if (old) ro.unobserve(old); if (el) { scroller = null; ro.observe(el); measure() } }, { immediate: true })
watch(() => [props.version, props.sections], measure)
onMounted(() => window.addEventListener('resize', measure))
onBeforeUnmount(() => { ro.disconnect(); window.removeEventListener('resize', measure); cancelAnimationFrame(raf) })
</script>

<template>
  <div v-if="box" class="ruler" :style="{ left: `${box.left}px`, top: `${box.top}px`, height: `${box.height}px` }">
    <i v-for="m in hls" :key="m.id" class="hl" :style="{ top: `${m.top * 100}%`, height: `max(3px, ${m.h * 100}%)` }" @click="go(m.id, true)" />
    <i v-for="m in secs" :key="m.id" class="sec" :title="m.name" :style="{ top: `${m.top * 100}%` }" @click="go(m.id, false)" />
  </div>
</template>

<style scoped>
.ruler { position: fixed; z-index: 5; width: 8px; pointer-events: none; }
.ruler i { position: absolute; left: 0; right: 0; pointer-events: auto; cursor: pointer; }
.hl { background: #facc15; border-radius: 1px; }
.hl:hover { background: #eab308; }
.sec { height: 2px; margin-top: -1px; background: #9ca3af; }
.sec::before { content: ''; position: absolute; inset: -3px 0; } /* 线细，点击范围放宽 */
.sec:hover { background: #2563eb; }
</style>
