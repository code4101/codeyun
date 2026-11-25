import { createElement, type ComponentType } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { CalendarMonthGrid, type CalendarMonthGridProps } from './CalendarMonthGrid'
import { CalendarSummaryGrid, type CalendarSummaryGridProps } from './CalendarSummaryGrid'

/** Vue supplies diary data, commands and loading state to the React calendar views. */
function mountView<Props extends object>(view: ComponentType<Props>, props: () => Props, className?: string) {
  const host = shallowRef<HTMLElement | null>(null)
  let root: Root | undefined
  watchEffect(() => {
    if (!host.value) return
    root ??= createRoot(host.value)
    root.render(createElement(view, props()))
  }, { flush: 'post' })
  // A React route may close the Vue workspace during its own render.
  onBeforeUnmount(() => queueMicrotask(() => root?.unmount()))
  return () => h('div', { ref: host, class: className, style: className ? undefined : { display: 'contents' } })
}

export const VueCalendarMonthGridHost = defineComponent({
  props: { model: { type: Object as PropType<CalendarMonthGridProps>, required: true } },
  setup: props => mountView(CalendarMonthGrid, () => props.model),
})

export const VueCalendarSummaryGridHost = defineComponent({
  props: { model: { type: Object as PropType<CalendarSummaryGridProps>, required: true } },
  setup: props => mountView(CalendarSummaryGrid, () => props.model, 'calendar-summary-layout'),
})
