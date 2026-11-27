import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { StandardPagination } from './StandardPagination'

/** Connects the remaining Vue dialogs and catalogs to the shared pager. */
export default defineComponent({
  props: {
    page: { type: Number, required: true },
    pageSize: { type: Number, default: 20 },
    total: { type: Number, default: 0 },
    pageCount: Number,
    pageSizeOptions: Array as PropType<number[]>,
    showPageSize: { type: Boolean, default: true },
    disabled: Boolean,
  },
  emits: {
    'update:page': (_value: number) => true,
    'page-change': (_value: number) => true,
    'page-size-change': (_value: number) => true,
  },
  setup(props, { emit }) {
    const host = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined
    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(StandardPagination, {
        ...props,
        showFixedPageSize: !props.showPageSize,
        onPageChange: value => {
          emit('update:page', value)
          emit('page-change', value)
        },
        onPageSizeChange: value => { if (value !== props.pageSize) emit('page-size-change', value) },
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => queueMicrotask(() => root?.unmount()))
    return () => h('div', { ref: host, class: 'vue-pagination-host' })
  },
})
