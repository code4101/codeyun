<script setup lang="ts">
import { computed, ref } from 'vue'
import NoteDocumentEditor from '@/features/notes/components/NoteDocumentEditor.vue'
import type { NoteNode } from '@/api/notes'

/** Graph adapter around the shared independent-document editor. It adds no
 * controls: the pane header's document number links to the standalone page,
 * where sharing lives; browser reload refreshes. Editing, drafts, saving and conflicts belong to
 * NoteDocumentEditor/SharedNoteEditor, and access to the document's own ACL.
 * The editor stays mounted while `documentId` changes so the previous
 * document is flushed before the next one loads. */
defineProps<{ documentId: string | null; reading: boolean }>()
const emit = defineEmits<{ loaded: [note: NoteNode | null] }>()
const editor = ref<InstanceType<typeof NoteDocumentEditor>>()
const note = computed(() => editor.value?.note ?? null)
defineExpose({
  flush: () => editor.value?.flush() ?? Promise.resolve(true),
  organize: () => editor.value?.organize(),
  focus: () => editor.value?.focus() ?? false,
  canEdit: computed(() => !!editor.value?.canEdit),
  note,
})
</script>
<template>
  <div v-show="documentId" class="linked-document">
    <NoteDocumentEditor ref="editor" :document-ref="documentId" :reading="reading" compact @loaded="emit('loaded', $event)" />
  </div>
</template>
<style scoped>
.linked-document{display:flex;flex:1;flex-direction:column;min-height:0}
</style>
