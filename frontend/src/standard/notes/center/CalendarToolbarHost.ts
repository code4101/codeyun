import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { CalendarToolbar, type CalendarToolbarProps } from './CalendarToolbar'

export const CalendarToolbarHost = defineComponent({
  props: { model: { type: Object as PropType<CalendarToolbarProps>, required: true } },
  setup(props) {
    const host = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined

    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(CalendarToolbar, props.model))
    }, { flush: 'post' })

    // A React route may close the Vue workspace during its own render.
    onBeforeUnmount(() => queueMicrotask(() => root?.unmount()))
    return () => h('div', { ref: host })
  },
})
