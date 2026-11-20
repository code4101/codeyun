<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'

/** 论文里的跳转足迹：点正文里的站内链接（图、表、章节、公式）跳走时记下出发点，可以一步步退回去（链式跳转也能一路退）。
 *  - 正文栏右下角「↩ 返回」：回到上一个出发点，链接停在跳走前的屏幕位置；
 *  - 滚动条上的标记（同灵网会话的提问概览轴 PromptRail）：每个出发点一段浅色、当前落点深色，悬停看从哪跳到哪，点出发点直接退到那一步。 */
/** el 出发的链接、off 它离正文栏顶边多远、scroll 当时的滚动位置（中英切换后链接换了新元素，就退回这个位置）、target 落点 id */
/** away：出发点已离开过屏幕（之后自己滚回来看到它，这一步就算退回了，自动去掉） */
export interface Hop { el: HTMLElement; off: number; scroll: number; from: string; to: string; target: string; away?: boolean }
const props = defineProps<{ scroller?: HTMLElement | null; trail: Hop[] }>()
const emit = defineEmits<{ back: [i: number] }>()

type Mark = { top: number; label: string; i: number; dest?: boolean }
const marks = ref<Mark[]>([])
const box = ref({ top: '0px', left: '0px', height: '0px', display: 'none' })
const btn = ref({ top: '0px', left: '0px' })
const hover = ref(-1)
let frame = 0

function update() {
  frame = 0
  const el = props.scroller
  if (!el || !props.trail.length) { marks.value = []; box.value.display = 'none'; return }
  const rect = el.getBoundingClientRect()
  const track = el.clientHeight
  box.value = { top: `${rect.top + el.clientTop}px`, left: `${rect.left + el.clientLeft + el.clientWidth - 8}px`, height: `${track}px`, display: rect.width && track ? '' : 'none' }
  btn.value = { top: `${rect.top + track - 52}px`, left: `${rect.left + el.clientWidth - 24}px` }
  const scale = track / Math.max(el.scrollHeight, 1)
  const y = (n: Element) => (n.getBoundingClientRect().top - rect.top + el.scrollTop) * scale
  const out: Mark[] = props.trail.map((h, i) => ({ top: h.el.isConnected ? y(h.el) : h.scroll * scale, label: `第 ${i + 1} 步出发：${h.from} → ${h.to}`, i }))
  const last = props.trail[props.trail.length - 1]!
  const dest = document.getElementById(last.target)
  if (dest) out.push({ top: y(dest), label: `现在：${last.to}`, i: props.trail.length, dest: true })
  marks.value = out
}
function schedule() { if (!frame) frame = requestAnimationFrame(update) }

let resize: ResizeObserver | undefined
watch(() => props.scroller, (el, old) => {
  old?.removeEventListener('scroll', schedule)
  resize?.disconnect()
  if (!el) return
  el.addEventListener('scroll', schedule, { passive: true })
  resize = new ResizeObserver(schedule)
  resize.observe(el)
  schedule()
}, { immediate: true })
watch(() => props.trail.length, schedule)
window.addEventListener('resize', schedule)
onBeforeUnmount(() => {
  window.removeEventListener('resize', schedule)
  props.scroller?.removeEventListener('scroll', schedule)
  resize?.disconnect()
  cancelAnimationFrame(frame)
})
</script>

<template>
  <Teleport to="body">
    <template v-if="trail.length">
      <div class="jt-rail" :style="box" @mouseleave="hover = -1">
        <button
          v-for="(m, k) in marks" :key="k" type="button" class="mark" :class="{ dest: m.dest, hot: hover === k }" :style="{ top: `${m.top - 5}px` }"
          :aria-label="m.label" @mouseenter="hover = k" @click="!m.dest && emit('back', m.i)"
        ><i /></button>
        <div v-if="marks[hover]" class="peek" :style="{ top: `${marks[hover]!.top}px` }">{{ marks[hover]!.label }}<span v-if="!marks[hover]!.dest" class="hint">点一下回到这里</span></div>
      </div>
      <button type="button" class="jt-back" :style="btn" :title="`回到跳转前的位置（${trail[trail.length - 1]!.from}）`" @click="emit('back', trail.length - 1)">
        ↩ 返回<span v-if="trail.length > 1" class="n">{{ trail.length }}</span>
      </button>
    </template>
  </Teleport>
</template>

<style scoped>
.jt-rail { position: fixed; z-index: 20; width: 8px; pointer-events: none; }
.mark { position: absolute; left: 0; width: 8px; height: 10px; padding: 0; border: 0; background: none; cursor: pointer; display: flex; align-items: center; pointer-events: auto; }
.mark i { display: block; width: 100%; height: 4px; border-radius: 1px; background: #fdba74; transition: background .12s; }
.mark.hot i { background: #fb923c; }
.mark.dest { cursor: default; }
.mark.dest i { background: #ea580c; }
.peek { position: absolute; right: 16px; transform: translateY(-50%); width: max-content; max-width: min(360px, 60vw); padding: 6px 10px; background: #fff; border: 1px solid #e4e7ed; border-radius: 8px;
  box-shadow: 0 4px 16px rgba(0, 0, 0, .08); pointer-events: none; font-size: 13px; line-height: 20px; color: #303133; }
.hint { display: block; color: #909399; font-size: 12px; }
.jt-back { position: fixed; z-index: 21; transform: translateX(-100%); display: flex; align-items: center; gap: 6px; padding: 6px 12px; border: 1px solid #fdba74; border-radius: 16px;
  background: #fff7ed; color: #9a3412; font-size: 13px; box-shadow: 0 2px 8px rgba(0, 0, 0, .1); cursor: pointer; }
.jt-back:hover { background: #ffedd5; }
.n { min-width: 16px; padding: 0 4px; border-radius: 8px; background: #ea580c; color: #fff; font-size: 11px; line-height: 16px; text-align: center; }
@media (hover: none) {
  .jt-rail { width: 16px; }
  .mark { width: 16px; justify-content: flex-end; }
  .mark i { width: 6px; }
}
</style>
