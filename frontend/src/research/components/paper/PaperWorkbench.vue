<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useHideFeedback } from '@/research/features/feedback/visibility'
import ToolPane from '@/research/components/workbench/ToolPane.vue'
import PaperChat from './PaperChat.vue'
import PaperHead, { type PaperMeta } from './PaperHead.vue'
import PaperHtml from './PaperHtml.vue'
import PaperReader from './PaperReader.vue'
import PaperToolActions from './PaperToolActions.vue'
import { toolsFor } from './paperTools'

/** 读论文工作台（论文库 /paper-research/papers/<id> 和榜单论文页共用）：VS Code 式，左「目录」、中间正文自己滚、
 * 右「AI 对话」+ 这篇论文的定制工具（paperTools.ts），开合、宽度、当前工具按浏览器记住。
 * 有网页版的用 PaperHtml 中英对照，只有 PDF 的用 PaperReader 左右对照。refBase：文献页地址前缀（<refBase>/ref/<序号>）。 */
const props = defineProps<{ paper: string; meta?: PaperMeta | null; hasHtml: boolean; title: string; refBase: string }>()

// 右侧已有会话，反馈气泡会压住会话输入框，这里不放
useHideFeedback(computed(() => true))
const WB_KEY = 'computer-use:paper-workbench'
/** 栏宽按工作台宽度的比例记（ratio），换屏幕（iPad、笔记本、大屏）都按比例分；旧版记的是像素 width，按当时窗口宽换算 */
type Pane = { open: boolean; ratio: number; tool: string }
const smallScreen = () => window.innerWidth < 900  // 窄屏面板浮在正文上，默认收起、不改宽屏记住的布局
const wb = ref<{ left: Pane; right: Pane }>((() => {
  const base = { left: { open: true, ratio: 0.15, tool: 'toc' }, right: { open: true, ratio: 0.32, tool: 'chat' } }
  let saved: { left?: Partial<Pane> & { width?: number }; right?: Partial<Pane> & { width?: number } } = {}
  try { saved = JSON.parse(localStorage.getItem(WB_KEY) || '{}') } catch { /* 无痕窗口 */ }
  // 旧版只记像素、而且第一次打开就存了写死的默认宽；窄屏（iPad）上沿用会把正文挤窄，当作没记过
  if (window.innerWidth < 1400 && [saved.left, saved.right].some(v => v && v.width && !v.ratio)) saved = {}
  const pane = (b: Pane, v: Partial<Pane> & { width?: number } = {}) => {
    const { width, ...rest } = v
    return { ...b, ...(width && !rest.ratio ? { ratio: width / window.innerWidth } : {}), ...rest }
  }
  const s = { left: pane(base.left, saved.left), right: pane(base.right, saved.right) }
  // 第一次打开（没记过）：屏幕不够宽就先收起，正文优先；iPad 横屏只开 AI 对话，更窄的两栏都收起，点图标栏随时打开
  const w = window.innerWidth
  if (!saved.left) s.left.open = w >= 1400
  if (!saved.right) s.right.open = w >= 1100
  if (smallScreen()) { s.left.open = false; s.right.open = false }
  return s
})())
watch(wb, v => { if (smallScreen()) return; try { localStorage.setItem(WB_KEY, JSON.stringify(v)) } catch { /* 不记也行 */ } }, { deep: true })
const readEl = ref<HTMLElement | null>(null)
const readW = ref(window.innerWidth)
const ro = new ResizeObserver(([e]) => { if (e && e.contentRect.width) readW.value = e.contentRect.width })
watch(readEl, (el, old) => { if (old) ro.unobserve(old); if (el) ro.observe(el) })
onBeforeUnmount(() => ro.disconnect())
/** 比例换成像素：不小于最小宽，两栏加起来至少给正文留 45% */
const px = (side: 'left' | 'right', min: number) => {
  const other = side === 'left' ? wb.value.right : wb.value.left
  const max = readW.value * (0.55 - (other.open ? Math.min(other.ratio, 0.4) : 0))
  return Math.round(Math.max(min, Math.min(wb.value[side].ratio * readW.value, Math.max(min, max))))
}
const setW = (side: 'left' | 'right', w: number) => { if (readW.value) wb.value[side].ratio = w / readW.value }
const leftTools = computed(() => props.hasHtml ? [{ id: 'toc', title: '目录', icon: '☰' }] : [])
const extraTools = computed(() => toolsFor(props.paper))
const rightTools = computed(() => [{ id: 'chat', title: 'AI 对话', icon: '✦' }, ...extraTools.value])
const rightTool = computed(() => rightTools.value.find(x => x.id === wb.value.right.tool)?.id ?? 'chat')
const extraTool = computed(() => extraTools.value.find(x => x.id === rightTool.value))
function openTool(id: string) {
  if (!rightTools.value.some(tool => tool.id === id)) return
  wb.value.right.tool = id
  wb.value.right.open = true
}
// 「AI 对话」面板开着与否（引用时 PaperChat 会把它设成 true：打开右栏并切到对话）
const chatOpen = computed({
  get: () => wb.value.right.open && rightTool.value === 'chat',
  set: v => { if (v) { wb.value.right.open = true; wb.value.right.tool = 'chat' } else wb.value.right.open = false },
})
const chat = ref<InstanceType<typeof PaperChat> | null>(null)
const tocHost = ref<HTMLElement | null>(null)
const chatHost = ref<HTMLElement | null>(null)
// 只有 PDF 的论文：网页标题用 arXiv 上的论文标题（网页版由 PaperHtml 按显示语言设）
watch(() => props.hasHtml ? '' : props.meta?.title || props.title, t => { if (t) document.title = t }, { immediate: true, flush: 'post' })
</script>

<template>
  <div ref="readEl" class="read">
    <ToolPane
      v-if="leftTools.length" side="left" :tools="leftTools" :tool="wb.left.tool" :open="wb.left.open" :width="px('left', 140)" :min="140"
      @update:open="wb.left.open = $event" @update:tool="wb.left.tool = $event" @update:width="setW('left', $event)"
    >
      <div ref="tocHost" />
    </ToolPane>
    <div class="center paper-src">
      <PaperHtml v-if="hasHtml" :paper="paper" :meta="meta" :ref-base="refBase" :tool-actions="extraTools" :can-quote="!!chat?.available" :toc-to="tocHost" :threads="chat?.threads" @quote="(t, el) => chat?.quote(t, el)" @open-thread="t => chat?.openThread(t)" @open-tool="openTool" />
      <template v-else>
        <header v-if="meta" class="pdf-head">
          <h1>{{ meta.title || title }}</h1>
          <PaperHead :meta="meta" />
          <PaperToolActions :tools="extraTools" @open="openTool" />
        </header>
        <PaperReader :paper="paper" :title="title" />
      </template>
    </div>
    <ToolPane
      side="right" :tools="rightTools" :tool="rightTool" fill :open="wb.right.open" :width="px('right', 300)" :min="300"
      @update:open="wb.right.open = $event" @update:tool="wb.right.tool = $event" @update:width="setW('right', $event)"
    >
      <div v-if="rightTool === 'chat'" ref="chatHost" class="chat-host" />
      <component :is="extraTool.component" v-else-if="extraTool" :paper="paper" />
    </ToolPane>
    <PaperChat ref="chat" v-model:open="chatOpen" :paper="paper" scope=".paper-src" :to="chatOpen ? chatHost : null" />
  </div>
</template>

<style scoped>
.read { position: relative; display: flex; flex: 1; min-height: 320px; border: 1px solid #e4e9ef; border-radius: 6px; overflow: hidden; background: #fff; }
.read > .center { flex: 1; min-width: 0; overflow: hidden auto; padding: 12px 16px; }  /* 只竖滚：横向溢出的（宽表、公式）在各自框里横滚 */
.chat-host { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.pdf-head { margin: 0 0 14px; }
.pdf-head h1 { margin: 0; font-size: 22px; line-height: 1.4; }
</style>
