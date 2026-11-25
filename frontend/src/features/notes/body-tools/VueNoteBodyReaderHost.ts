import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { NoteBodyReader, type ReadonlyNoteBody } from './NoteBodyReader'

export default defineComponent({
  props: {
    note: { type: Object as PropType<ReadonlyNoteBody>, required: true },
    editable: Boolean,
    showToolbar: { type: Boolean, default: true },
  },
  emits: ['edit'],
  setup(props, { emit }) {
    const host = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined
    const onEdit = () => emit('edit')
    watchEffect(() => {
      if (!host.value) return
      const { id, title, content, format_type, version, updated_at } = props.note
      root ??= createRoot(host.value)
      root.render(createElement(NoteBodyReader, {
        note: { id, title, content, format_type, version, updated_at },
        editable: props.editable,
        showToolbar: props.showToolbar,
        onEdit,
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => queueMicrotask(() => root?.unmount()))
    return () => h('div', { ref: host, style: { display: 'contents' } })
  },
})
