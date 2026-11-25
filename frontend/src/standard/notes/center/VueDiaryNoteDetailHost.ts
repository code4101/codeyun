import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { defineComponent, h, inject, onBeforeUnmount, shallowRef, watchEffect, type PropType } from 'vue'
import { ElMessage } from 'element-plus'
import { useNoteStore } from '@/api/notes'
import type { NoteNode } from '@/api/noteModel'
import { NoteDetailPanel } from '@/features/notes/components/NoteDetailPanel'
import type { SharedNoteEditorHandle } from '@/features/notes/components/SharedNoteEditor'
import type { NoteEditorHeaderTargets, NoteEditorToolTargets } from '@/features/notes/noteEditorHeader'
import { noteWorkspaceNavigationKey } from '@/features/notes/noteWorkspaceNavigation'
import { accountSessionKey, useUserStore } from '@/store/userStore'

/** Connect the React detail panel to the diary's existing view cache and dock targets. */
export default defineComponent({
  props: {
    noteId: { type: String, required: true },
    headerTargets: Object as PropType<NoteEditorHeaderTargets>,
    toolTargets: Object as PropType<NoteEditorToolTargets>,
  },
  emits: { update: (_note: NoteNode) => true, create: (_note: NoteNode) => true, delete: (_id: string) => true },
  setup(props, { emit }) {
    const account = inject(accountSessionKey)
    const navigation = inject(noteWorkspaceNavigationKey)
    const store = useNoteStore()
    const user = useUserStore()
    const host = shallowRef<HTMLDivElement | null>(null)
    let root: Root | undefined
    let editor: SharedNoteEditorHandle | null = null
    let disposed = false
    const bindEditor = (handle: SharedNoteEditorHandle | null) => { editor = handle }
    watchEffect(() => {
      if (!host.value || !account) return
      void user.token
      const cachedNote = store.getNoteById(props.noteId)
      root ??= createRoot(host.value)
      root.render(createElement(NoteDetailPanel, {
        key: props.noteId, noteId: props.noteId, account, store, cachedNote: cachedNote ?? undefined,
        headerTargets: props.headerTargets, toolTargets: props.toolTargets, editorRef: bindEditor,
        documentHref: id => navigation?.documentHref(id) ?? `/doc/${encodeURIComponent(id)}`,
        onUpdate: note => emit('update', note),
        onCreate: note => emit('create', note),
        onDelete: id => emit('delete', id),
        notice: ({ kind, message }) => { if (!disposed) ElMessage[kind](message) },
      }))
    }, { flush: 'post' })
    onBeforeUnmount(() => {
      disposed = true
      editor?.dispose()
      queueMicrotask(() => root?.unmount())
    })
    return () => h('div', { ref: host, style: { display: 'contents' } })
  },
})
