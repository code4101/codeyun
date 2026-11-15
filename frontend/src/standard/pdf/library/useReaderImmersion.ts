import { computed, onBeforeUnmount, onMounted, provide, ref, watch, type Ref } from 'vue'
import { readerPresentationKey } from './readerPresentation'

/** 全屏仅改变呈现；不修改停靠布局，退出后原工具和阅读位置自然恢复。 */
export function useReaderImmersion(root: Ref<HTMLElement | null>) {
  const active = ref(false)
  const layout = ref<'single' | 'double'>(localStorage.getItem('codeyun.reader.pageLayout') === 'double' ? 'double' : 'single')
  const width = ref(window.innerWidth)
  const controlsVisible = ref(true)
  const turn = ref<((direction: number) => void) | null>(null)
  const status = ref('')
  const columns = computed(() => active.value && layout.value === 'double' && width.value >= 760 ? 2 : 1)
  let timer: ReturnType<typeof setTimeout> | undefined
  let resize: ResizeObserver | undefined
  let ownsNativeFullscreen = false
  function reveal() {
    controlsVisible.value = true
    clearTimeout(timer)
    timer = setTimeout(() => { controlsVisible.value = false }, 2400)
  }
  async function enter() {
    active.value = true
    reveal()
    try { await root.value?.requestFullscreen?.() } catch { /* 内嵌浏览器不允许时使用页面内沉浸布局。 */ }
  }
  async function exit() {
    if (document.fullscreenElement === root.value) await document.exitFullscreen().catch(() => undefined)
    active.value = false
    clearTimeout(timer)
  }
  function fullscreenChanged() {
    if (document.fullscreenElement === root.value) ownsNativeFullscreen = true
    else if (ownsNativeFullscreen) {
      ownsNativeFullscreen = false
      active.value = false
      clearTimeout(timer)
    }
  }
  function key(event: KeyboardEvent) {
    if (!active.value) return
    if (event.key === 'Escape') void exit()
    else reveal()
  }
  watch(layout, value => localStorage.setItem('codeyun.reader.pageLayout', value))
  onMounted(() => {
    resize = new ResizeObserver(entries => { width.value = entries[0]?.contentRect.width ?? window.innerWidth })
    if (root.value) resize.observe(root.value)
    document.addEventListener('fullscreenchange', fullscreenChanged)
    document.addEventListener('keydown', key)
  })
  onBeforeUnmount(() => {
    resize?.disconnect(); clearTimeout(timer)
    document.removeEventListener('fullscreenchange', fullscreenChanged)
    document.removeEventListener('keydown', key)
    void exit()
  })
  const presentation = { active, layout, columns, turn, status, enter, exit }
  provide(readerPresentationKey, presentation)
  return { ...presentation, controlsVisible, reveal }
}
