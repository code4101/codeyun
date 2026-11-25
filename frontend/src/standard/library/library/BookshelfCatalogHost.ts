import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { BookshelfCatalog, type BookshelfCatalogModel } from './BookshelfCatalog'

/** The library still owns the document catalog and edit commands while React renders the shelf. */
export const BookshelfCatalogHost = defineComponent({
  props: {
    model: { type: Object as PropType<BookshelfCatalogModel>, required: true },
  },
  setup(props) {
    const host = shallowRef<HTMLDivElement | null>(null)
    let root: Root | undefined
    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(BookshelfCatalog, { model: props.model }))
    }, { flush: 'post' })
    onBeforeUnmount(() => queueMicrotask(() => root?.unmount()))
    return () => h('div', { ref: host, style: { display: 'contents' } })
  },
})
