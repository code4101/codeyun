import { computed, ref, watch, type Ref } from 'vue'
import { createReaderWheelTurn } from './readerWheelTurn'

/** 全屏仅改变呈现；不修改停靠布局，退出后原工具和阅读位置自然恢复。 */
export function createReaderImmersion(root: Ref<HTMLElement | null>) {
  const active = ref(false)
  const storageKey = 'codeyun.reader.pageLayout'
  const layout = ref<'single' | 'double'>('single')
  try {
    if (localStorage.getItem(storageKey) === 'double') layout.value = 'double'
  } catch { /* Storage can be unavailable in embedded readers. */ }
  const width = ref(window.innerWidth)
  const controlsExpanded = ref(false)
  const turn = ref<((direction: number) => void) | null>(null)
  const status = ref('')
  const columns = computed(() => active.value && layout.value === 'double' && width.value >= 760 ? 2 : 1)
  const wheelTurn = createReaderWheelTurn()
  let resize: ResizeObserver | undefined
  let ownsNativeFullscreen = false
  function dismiss(event: PointerEvent) {
    if (active.value && event.target instanceof Element && !event.target.closest('.immersion-controls, .immersion-handle')) controlsExpanded.value = false
  }
  function wheel(event: WheelEvent) {
    if (!active.value || !turn.value || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
    if (!(event.target instanceof Element) || event.target.closest('input, textarea, select, [contenteditable="true"], [role="dialog"], [role="menu"], .immersion-controls, .immersion-handle, .el-popper')) return
    const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY
    if (!delta) return
    event.preventDefault()
    event.stopPropagation()
    controlsExpanded.value = false
    const scale = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? root.value?.clientHeight || 700 : 1
    const direction = wheelTurn.push(delta * scale, performance.now())
    if (direction) turn.value(direction)
  }
  async function enter() {
    active.value = true
    controlsExpanded.value = false
    wheelTurn.reset()
    try { await root.value?.requestFullscreen?.() } catch { /* 内嵌浏览器不允许时使用页面内沉浸布局。 */ }
  }
  async function exit() {
    if (document.fullscreenElement === root.value) await document.exitFullscreen().catch(() => undefined)
    active.value = false
    controlsExpanded.value = false
    wheelTurn.reset()
  }
  function fullscreenChanged() {
    if (document.fullscreenElement === root.value) ownsNativeFullscreen = true
    else if (ownsNativeFullscreen) {
      ownsNativeFullscreen = false
      active.value = false
      controlsExpanded.value = false
    }
  }
  function key(event: KeyboardEvent) {
    if (!active.value) return
    if (event.key === 'Escape') void exit()
  }
  const stopPersisting = watch(layout, value => {
    try { localStorage.setItem(storageKey, value) } catch { /* Session setting. */ }
  })
  function mount() {
    resize = new ResizeObserver(entries => { width.value = entries[0]?.contentRect.width ?? window.innerWidth })
    if (root.value) resize.observe(root.value)
    document.addEventListener('fullscreenchange', fullscreenChanged)
    document.addEventListener('keydown', key)
  }
  function dispose() {
    stopPersisting()
    resize?.disconnect()
    document.removeEventListener('fullscreenchange', fullscreenChanged)
    document.removeEventListener('keydown', key)
    void exit()
  }
  return { active, layout, columns, turn, status, enter, exit, controlsExpanded, dismiss, wheel, mount, dispose }
}
