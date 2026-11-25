import { nextTick, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import { observeSelectionToolbar, positionSelectionToolbar } from './selectionToolbar.ts'

export function useSelectionToolbar(
  root: Ref<HTMLElement | null>, toolbar: Ref<HTMLElement | null>,
  visible: () => boolean, refresh: () => unknown,
) {
  const style = ref({ left: '0px', top: '0px', visibility: 'hidden' as 'hidden' | 'visible' })
  let observers: ReturnType<typeof observeSelectionToolbar> | undefined
  let disposed = false

  function position() {
    if (disposed) return
    const point = positionSelectionToolbar(root.value, toolbar.value, visible())
    if (point) style.value = { ...point, visibility: 'visible' }
    else style.value.visibility = 'hidden'
  }
  onMounted(() => {
    observers = observeSelectionToolbar(root.value?.ownerDocument ?? document, () => toolbar.value, () => {
      refresh()
      void nextTick(position)
    }, position)
  })
  watch(visible, () => { void nextTick(position) })
  onBeforeUnmount(() => {
    disposed = true
    observers?.dispose()
  })
  return { style, isTouchMouseEvent: () => observers?.isTouchMouseEvent() ?? false }
}
