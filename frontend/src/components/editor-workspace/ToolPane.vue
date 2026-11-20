<script setup lang="ts">
/**
 * One tool pane: a compact 38px rail with one button per tool plus a collapsible, resizable panel.
 * `tools` ([{id, title, icon}]) defaults to a single tool named `title`; the panel shows the active `tool`
 * (slot prop `tool`) and its header carries that tool's title. Choosing another tool switches without closing;
 * clicking the active tool's rail button hides the panel (the only collapse control).
 * Left panes put the rail on the outer left edge, right panes on the outer right edge.
 * On narrow screens the panel overlays the workspace instead of taking space.
 * The optional `footer` slot is pinned to the bottom of the panel, outside the scrolling body.
 * VS Code 式工作台的通用侧栏（数据管理平台、论文阅读页共用）：父容器横排 [左 ToolPane][.center][右 ToolPane]，
 * 父容器要 position: relative（窄屏面板浮在上面）；配色取父级的 --bg / --bg-soft / --line / --active / --accent / --rail，没给就用默认。
 */
import { computed, ref, type PropType } from 'vue'
type Tool = { id: string; title: string; icon: string }

const props = defineProps({
  side: { type: String, required: true },
  title: { type: String, default: '' },
  icon: { type: String, default: '' },
  tools: { type: Array as PropType<Tool[]>, default: null },
  tool: { type: String, default: '' },
  /** Narrowest panel width; defaults to 180 (left) / 280 (right). */
  min: { type: Number, default: 0 },
  open: Boolean,
  width: { type: Number, required: true },
  /** Body does not scroll itself: the slot lays out its own fixed and scrolling regions. */
  fill: Boolean,
})
const emit = defineEmits(['update:open', 'update:width', 'update:tool'])
const list = computed(() => props.tools || [{ id: 'main', title: props.title, icon: props.icon }])
const active = computed(() => list.value.find(t => t.id === props.tool) || list.value[0])
const minWidth = () => props.min || (props.side === 'left' ? 180 : 280)
/** The sibling `.center` workspace keeps at least this width; otherwise panes may grow freely. */
const KEEP = 240
const root = ref<HTMLElement | null>(null)
const room = () => props.width + (root.value?.parentElement?.querySelector<HTMLElement>(':scope > .center')?.offsetWidth ?? Infinity) - KEEP
const resize = (width: number, max = room()) => emit('update:width', Math.max(minWidth(), Math.round(Math.min(width, max))))
function choose(item: Tool) {
  if (props.open && item.id === active.value.id) emit('update:open', false)
  else { if (item.id !== active.value.id) emit('update:tool', item.id); if (!props.open) emit('update:open', true) }
}

let drag: { x: number; width: number; max: number } | null = null
function start(event: PointerEvent) {
  drag = { x: event.clientX, width: props.width, max: room() }
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
}
function move(event: PointerEvent) {
  if (!drag) return
  const delta = event.clientX - drag.x
  resize(drag.width + (props.side === 'left' ? delta : -delta), drag.max)
}
function end(event: PointerEvent) {
  drag = null
  ;(event.currentTarget as HTMLElement).releasePointerCapture?.(event.pointerId)
}
function nudge(event: KeyboardEvent) {
  const step = ({ ArrowLeft: -16, ArrowRight: 16 } as Record<string, number>)[event.key]
  if (step) resize(props.width + (props.side === 'left' ? step : -step))
}
</script>

<template>
  <div ref="root" class="tool-pane" :class="side">
    <div class="tool-rail">
      <button v-for="item in list" :key="item.id" type="button" class="rail-button" :class="{ active: open && item.id === active.id }" :aria-label="`${item.title}工具`" :title="item.title" :aria-pressed="open && item.id === active.id" @click="choose(item)">{{ item.icon }}</button>
    </div>
    <template v-if="open">
      <aside class="tool-panel" :style="{ '--pane-width': width + 'px' }" :aria-label="active.title">
        <header class="tool-header">
          <h2>{{ active.title }}</h2>
          <slot name="header-actions" />
        </header>
        <div class="tool-body" :class="{ fill }"><slot :tool="active.id" /></div>
        <footer v-if="$slots.footer" class="tool-footer"><slot name="footer" /></footer>
      </aside>
      <div class="splitter" role="separator" aria-orientation="vertical" tabindex="0" :aria-label="`调整${active.title}宽度`" @pointerdown="start" @pointermove="move" @pointerup="end" @pointercancel="end" @keydown="nudge"></div>
    </template>
  </div>
</template>

<style>
.tool-pane { --tp-bg: var(--bg, #fff); --tp-soft: var(--bg-soft, #f7f9fb); --tp-line: var(--line, #e4e9ef); --tp-active: var(--active, #e4eefc); --tp-accent: var(--accent, #1f5fbe); --tp-rail: var(--rail, 38px);
  display: flex; flex: none; min-height: 0; }
.tool-pane.right { flex-direction: row-reverse; }
.tool-pane .tool-rail { width: var(--tp-rail); flex: none; display: flex; flex-direction: column; align-items: center; gap: 2px; padding-top: 6px; background: var(--tp-soft); }
.tool-pane.left .tool-rail { border-right: 1px solid var(--tp-line); }
.tool-pane.right .tool-rail { border-left: 1px solid var(--tp-line); }
.tool-pane .rail-button { width: 30px; height: 30px; min-height: 0; padding: 0; border: 1px solid transparent; border-radius: 4px; background: transparent; color: inherit; font-size: 15px; cursor: pointer; }
.tool-pane .rail-button:hover { background: var(--tp-active); }
.tool-pane .rail-button.active { background: var(--tp-active); color: var(--tp-accent); }
.tool-pane .tool-panel { width: var(--pane-width); display: flex; flex-direction: column; min-height: 0; background: var(--tp-bg); }
.tool-pane .tool-header { flex: none; height: 34px; display: flex; align-items: center; gap: 4px; padding: 0 4px 0 10px; border-bottom: 1px solid var(--tp-line); }
.tool-pane .tool-header h2 { flex: 1; margin: 0; font-size: 13px; }
.tool-pane .tool-body { flex: 1; min-height: 0; overflow: auto; }
.tool-pane .tool-body.fill { display: flex; flex-direction: column; overflow: hidden; }
.tool-pane .tool-footer { flex: none; padding: 8px; border-top: 1px solid var(--tp-line); background: var(--tp-bg); }
.tool-pane .splitter { position: relative; z-index: 2; width: 5px; flex: none; cursor: col-resize; touch-action: none; background: transparent; border-left: 1px solid var(--tp-line); margin-left: -1px; transition: background .1s; }
.tool-pane.right .splitter { border-left: 0; border-right: 1px solid var(--tp-line); margin: 0 -1px 0 0; }
/* 拖动热区往面板那侧多伸 5px（不往工作区伸，免得盖住正文滚动条） */
.tool-pane .splitter::before { content: ''; position: absolute; top: 0; bottom: 0; left: -5px; right: 0; }
.tool-pane.right .splitter::before { left: 0; right: -5px; }
/* 同 VS Code：悬停片刻或拖动时亮成蓝条，一看就知道能拖 */
.tool-pane .splitter:hover { background: var(--tp-accent); transition-delay: .15s; }
.tool-pane .splitter:active, .tool-pane .splitter:focus-visible { background: var(--tp-accent); transition-delay: 0s; }
/* 窄屏：面板浮在工作区上，图标栏留着 */
@media (max-width: 899px) {
  .tool-pane .tool-panel { position: absolute; top: 0; bottom: 0; z-index: 10; width: min(var(--pane-width), calc(100% - 2 * var(--tp-rail))); border: 1px solid var(--tp-line); box-shadow: 0 2px 8px #27344722; }
  .tool-pane.left .tool-panel { left: var(--tp-rail); }
  .tool-pane.right .tool-panel { right: var(--tp-rail); }
  .tool-pane .splitter { display: none; }
}
</style>
