<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import SharedNoteEditor from './SharedNoteEditor.vue'
import { type NoteNode, useNoteStore } from '@/api/notes'
import { useNoteDocSession } from '@/standard/notes/doc-view/noteDocSession'
import { takePrefetchedNoteDoc } from './noteDocPrefetch'

/** One independent document (/api/note-docs/{ref}) embedded in another surface.
 *
 * Same editor and persistence as the standalone /doc page: SharedNoteEditor
 * owns drafts, autosave, page-hide keepalive and conflict merging;
 * useNoteDocSession owns the save/live-update contract. Access comes only from
 * the document's own ACL. The host supplies the presentation choice `reading`
 * and may switch `documentRef`; the previous document is flushed first, so its
 * last keystroke is saved to that document, never to the next one. */
const props = defineProps<{ documentRef: string | null; reading?: boolean; compact?: boolean }>()
const emit = defineEmits<{ loaded: [note: NoteNode | null] }>()
const noteStore = useNoteStore()
const note = ref<NoteNode | null>(null)
const state = ref<'idle' | 'loading' | 'ready' | 'unavailable'>('idle')
const editor = ref<InstanceType<typeof SharedNoteEditor>>()
const canEdit = computed(() => state.value === 'ready' && note.value?.can_edit !== false
  && note.value?.access?.capabilities?.can_edit_content !== false)
const canManage = computed(() => state.value === 'ready' && !!note.value?.access?.capabilities?.can_manage_access)
let loadToken = 0

const session = useNoteDocSession({
  current: () => note.value,
  reload: (documentRef) => load(documentRef),
  saved: (updated) => { note.value = { ...(note.value ?? updated), ...updated } },
})

async function load(documentRef: string | null) {
  const token = ++loadToken
  if (!documentRef) { session.disconnect(); note.value = null; state.value = 'idle'; emit('loaded', null); return }
  if (note.value && String(note.value.numeric_id ?? note.value.id) !== documentRef) { note.value = null; state.value = 'loading' }
  const prefetched = takePrefetchedNoteDoc(documentRef)
  const detail = await (prefetched ?? noteStore.fetchNoteDocDetail(documentRef))
  if (token !== loadToken) return
  note.value = detail
  state.value = detail ? 'ready' : 'unavailable'
  emit('loaded', detail)
  // A prefetched detail may predate an update: the live session reloads on connect.
  if (detail) session.connect(documentRef, { reconnect: !!prefetched })
  else session.disconnect()
}

/** Save everything typed so far (including the editor frame's final keystroke). */
async function flush(): Promise<boolean> {
  return state.value === 'ready' ? (await editor.value?.flush()) ?? true : true
}

let switching: Promise<void> = Promise.resolve()
watch(() => props.documentRef, (next, previous) => {
  switching = switching.then(async () => {
    if (previous && previous !== next) await flush().catch(() => false)
    session.setDirty(false)
    await load(next)
  })
}, { immediate: true })
// The read/edit switch is presentation only; leaving edit mode first saves.
watch(() => props.reading, (reading, wasReading) => { if (reading && !wasReading) void flush() })
onBeforeUnmount(() => session.disconnect())
defineExpose({ flush, organize: () => editor.value?.organize(), focus: () => editor.value?.focus() ?? false, note, state, canEdit, canManage, reload: () => load(props.documentRef) })
</script>
<template>
  <div class="note-document-editor">
    <p v-if="state === 'loading'" class="note-document-state">正在读取文档…</p>
    <p v-else-if="state === 'unavailable'" class="note-document-state">无法读取文档 #{{ documentRef }}：文档不存在或你没有读取权限。</p>
    <SharedNoteEditor
      v-if="state === 'ready' && note"
      ref="editor"
      :model-value="note"
      :readonly="reading || !canEdit"
      readonly-presentation
      :compact="compact"
      :agent-document-id="documentRef"
      editor-layout="fill"
      :on-save="session.save"
      :on-save-keepalive="session.saveKeepalive"
      @change="(next) => { note = { ...(note ?? next), ...next } }"
      @dirty-change="session.setDirty"
    >
      <template #actions="slot"><slot name="actions" v-bind="slot" /></template>
    </SharedNoteEditor>
  </div>
</template>
<style scoped>
.note-document-editor{display:flex;flex:1;flex-direction:column;min-height:0}
.note-document-editor :deep(.shared-note-editor){flex:1;min-height:0}
.note-document-state{padding:6px 10px;margin:0;font-size:12px;color:var(--reader-muted)}
</style>
