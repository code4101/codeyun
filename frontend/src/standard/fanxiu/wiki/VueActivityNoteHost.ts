import { ElMessage } from 'element-plus'
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import type { NoteNode } from '@/api/noteRepository'
import type { SharedNoteEditorHandle } from '@/features/notes/components/SharedNoteEditor'
import { ActivityNotePanel, type ActivityNotePanelProps } from './ActivityNotePanel'

/** Keeps the activity selection and transport in the current Wiki host. */
export default defineComponent({
  props: {
    note: Object as PropType<NoteNode>,
    loading: Boolean,
    draftKey: String as PropType<string | null>,
    documentHref: String,
    pending: Boolean,
    save: { type: Function as PropType<ActivityNotePanelProps['save']>, required: true },
  },
  emits: { change: (_note: NoteNode) => true },
  setup(props, { emit }) {
    const host = shallowRef<HTMLElement | null>(null)
    let root: Root | undefined
    let editor: SharedNoteEditorHandle | null = null
    let closing = false
    watchEffect(() => {
      if (!host.value) return
      root ??= createRoot(host.value)
      root.render(createElement(ActivityNotePanel, {
        ...props,
        ref: current => { editor = current },
        notice: ({ kind, message }) => { if (!closing) ElMessage[kind](message) },
        onChange: note => { if (!closing) emit('change', note) },
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => {
      closing = true
      editor?.dispose()
      queueMicrotask(() => root?.unmount())
    })
    return () => h('section', { ref: host, class: 'object-section activity-note-section' })
  },
})
