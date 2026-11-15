<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

const root = ref<HTMLElement>()
const popupSelector = '.w-e-select-list, .w-e-drop-panel, .w-e-bar-item-menus-container'
const popups = new Map<HTMLElement, string | null>()
let observer: MutationObserver | undefined
let frame = 0

function wheel(event: WheelEvent) {
  const target = event.target as HTMLElement
  if (event.ctrlKey || target.closest(popupSelector)) return
  const bar = root.value!
  const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY
  const scale = event.deltaMode === 1 ? 20 : event.deltaMode === 2 ? bar.clientWidth : 1
  const before = bar.scrollLeft
  bar.scrollLeft += delta * scale
  if (bar.scrollLeft !== before) event.preventDefault()
}

// 下拉菜单进入浏览器顶层，保持原 DOM、事件和编辑器选区，同时避开滚动容器的裁切。
function syncPopups() {
  frame = 0
  const bar = root.value
  if (!bar) return
  const bounds = bar.getBoundingClientRect()
  // 原工具提示用伪元素绘制，会被滚动视口裁掉；保留原生悬停提示和无障碍名称。
  for (const button of bar.querySelectorAll<HTMLButtonElement>('button[data-tooltip]')) {
    const label = button.dataset.tooltip
    if (label && !button.title) button.title = label
    if (label && !button.hasAttribute('aria-label')) button.setAttribute('aria-label', label)
  }
  for (const popup of bar.querySelectorAll<HTMLElement>(popupSelector)) {
    if (getComputedStyle(popup).display === 'none') {
      if (popup.matches(':popover-open')) popup.hidePopover()
      continue
    }
    const anchor = popup.closest('.w-e-bar-item')?.getBoundingClientRect()
    if (!anchor) continue
    if (!popups.has(popup)) popups.set(popup, popup.getAttribute('style'))
    if ('showPopover' in popup && !popup.matches(':popover-open')) {
      popup.setAttribute('popover', 'manual')
      popup.showPopover()
    }
    const width = popup.getBoundingClientRect().width
    const styles = {
      position: 'fixed', margin: '0px', right: 'auto', bottom: 'auto',
      left: `${Math.max(8, Math.min(anchor.left, window.innerWidth - width - 8))}px`,
      top: `${anchor.bottom}px`,
      maxHeight: `${Math.max(80, window.innerHeight - anchor.bottom - 8)}px`,
      maxWidth: 'calc(100vw - 16px)',
      visibility: anchor.right > bounds.left && anchor.left < bounds.right ? 'visible' : 'hidden',
    }
    for (const [key, value] of Object.entries(styles)) {
      const name = key as keyof typeof styles
      if (popup.style[name] !== value) popup.style[name] = value
    }
  }
}
function schedule() { if (!frame) frame = requestAnimationFrame(syncPopups) }
onMounted(() => {
  observer = new MutationObserver(schedule)
  observer.observe(root.value!, { childList: true, subtree: true, attributes: true, attributeFilter: ['style', 'class'] })
  window.addEventListener('resize', schedule)
  window.addEventListener('scroll', schedule, true)
})
onBeforeUnmount(() => {
  observer?.disconnect()
  cancelAnimationFrame(frame)
  window.removeEventListener('resize', schedule)
  window.removeEventListener('scroll', schedule, true)
  for (const [popup, style] of popups) {
    if (popup.matches(':popover-open')) popup.hidePopover()
    popup.removeAttribute('popover')
    if (style == null) popup.removeAttribute('style')
    else popup.setAttribute('style', style)
  }
})
</script>

<template>
  <div ref="root" class="horizontal-toolbar" role="toolbar" aria-label="编辑工具"
    @wheel="wheel" @pointerover="schedule" @pointerleave="schedule" @click="schedule">
    <slot />
  </div>
</template>

<style scoped>
.horizontal-toolbar { display: flex; align-items: center; flex-wrap: nowrap; min-width: 0; overflow-x: auto; overscroll-behavior-x: contain; scrollbar-width: thin; }
.horizontal-toolbar > :deep(*) { flex-shrink: 0; }
.horizontal-toolbar :deep(.w-e-toolbar) { flex-wrap: nowrap; width: max-content; }
.horizontal-toolbar :deep(.w-e-bar-item), .horizontal-toolbar :deep(.w-e-bar-divider) { flex-shrink: 0; }
</style>
