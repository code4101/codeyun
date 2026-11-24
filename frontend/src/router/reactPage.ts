import { createElement, type ComponentType } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, onMounted, ref, unref, watchEffect, type Ref, type WatchHandle } from 'vue'

/** Temporary Vue route adapter. The existing access gate decides when it mounts;
 * React owns the host element's contents. Resolve injected Vue data during setup. */
export function reactPage<Props extends object>(
  Page: ComponentType<Props>,
  getProps: () => Props | Ref<Props>,
  options?: { fill?: boolean },
) {
  return defineComponent({
    setup() {
      const props = getProps()
      const container = ref<HTMLElement | null>(null)
      let root: Root | undefined
      let stop: WatchHandle | undefined

      onMounted(() => {
        if (!container.value) return
        root = createRoot(container.value)
        stop = watchEffect(() => root?.render(createElement(Page, unref(props))))
      })
      onBeforeUnmount(() => {
        stop?.()
        root?.unmount()
      })

      return () => h('div', { ref: container, style: options?.fill ? { display: 'grid', minHeight: '100%' } : undefined })
    },
  })
}
