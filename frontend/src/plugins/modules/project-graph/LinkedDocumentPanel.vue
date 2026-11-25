<script setup lang="ts">
import { onBeforeUnmount, shallowRef, watchEffect } from 'vue'
import { createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { NoteDocumentEditor, type NoteDocumentEditorHandle } from '@/features/notes/components/NoteDocumentEditor'
import type { NoteNode } from '@/api/notes'

/** Graph adapter around the shared independent-document editor. It adds no
 * controls: the pane header's document number links to the standalone page,
 * where sharing lives; browser reload refreshes. Editing, drafts, saving and conflicts belong to
 * NoteDocumentEditor/SharedNoteEditor, and access to the document's own ACL.
 * The editor stays mounted while `documentId` changes so the previous
 * document is flushed before the next one loads. */
const props = defineProps<{ documentId: string | null; reading: boolean; readonly?: boolean }>()
const emit = defineEmits<{ loaded: [note: NoteNode | null] }>()
const host = shallowRef<HTMLElement | null>(null)
const note = shallowRef<NoteNode | null>(null)
const canEdit = shallowRef(false)
let editor: NoteDocumentEditorHandle | null = null
let root: Root | undefined
let disposed = false
const bindEditor = (handle: NoteDocumentEditorHandle | null) => { editor = handle }
watchEffect(() => {
  if (!host.value) return
  root ??= createRoot(host.value)
  root.render(createElement(NoteDocumentEditor, {
    ref: bindEditor, documentRef: props.documentId, reading: props.reading, readonly: props.readonly, compact: true,
    onState: (value, editable) => { if (!disposed) { note.value = value; canEdit.value = editable } },
    onLoaded: (value, documentRef) => { if (!disposed && documentRef === props.documentId) emit('loaded', value) },
  }))
}, { flush: 'post' })
onBeforeUnmount(() => {
  disposed = true
  editor?.dispose()
  queueMicrotask(() => root?.unmount())
})
defineExpose({
  flush: () => editor?.flush() ?? Promise.resolve(true),
  organize: () => editor?.organize(),
  focus: () => editor?.focus() ?? false,
  canEdit, note,
})
</script>
<template>
  <div v-show="documentId" ref="host" class="linked-document" />
</template>
<style scoped>
.linked-document{display:flex;flex:1;flex-direction:column;min-height:0}
</style>
