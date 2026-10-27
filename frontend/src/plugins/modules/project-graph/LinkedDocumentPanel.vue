<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import NoteDocumentEditor from '@/components/NoteDocumentEditor.vue'
import NoteDocAccessDialog from '@/components/NoteDocAccessDialog.vue'
import type { NoteNode } from '@/api/notes'

/** Graph adapter around the shared independent-document editor. It adds only
 * graph affordances (open standalone, share via the document's own dialog,
 * detach the reference); editing, drafts, saving and conflicts belong to
 * NoteDocumentEditor/SharedNoteEditor, and access to the document's own ACL.
 * The editor stays mounted while `documentId` changes so the previous
 * document is flushed before the next one loads. */
const props = defineProps<{ documentId: string | null; reading: boolean; canChangeReference?: boolean }>()
const emit = defineEmits<{ detach: []; loaded: [note: NoteNode | null] }>()
const router = useRouter()
const editor = ref<InstanceType<typeof NoteDocumentEditor>>()
const shareOpen = ref(false)
const href = computed(() => props.documentId ? router.resolve(`/doc/${encodeURIComponent(props.documentId)}`).href : '')
const note = computed(() => editor.value?.note ?? null)
defineExpose({
  flush: () => editor.value?.flush() ?? Promise.resolve(true),
  organize: () => editor.value?.organize(),
  canEdit: computed(() => !!editor.value?.canEdit),
  note,
})
</script>
<template>
  <div v-show="documentId" class="linked-document">
    <div class="linked-bar">
      <span class="linked-label" :title="`独立文档 #${documentId}`">独立文档 #{{ documentId }}</span>
      <a v-if="href" :href="href" target="_blank" rel="noopener">打开</a>
      <button v-if="editor?.canManage" type="button" @click="shareOpen = true">分享</button>
      <button type="button" @click="editor?.reload()">刷新</button>
      <button v-if="canChangeReference" type="button" title="仅移除节点对文档的引用；文档本身保留" @click="emit('detach')">解除关联</button>
    </div>
    <NoteDocumentEditor ref="editor" :document-ref="documentId" :reading="reading" compact @loaded="emit('loaded', $event)" />
    <NoteDocAccessDialog v-if="shareOpen && documentId" v-model="shareOpen" :note-ref="documentId" :title="note?.title" @update:access="editor?.reload()" />
  </div>
</template>
<style scoped>
.linked-document{display:flex;flex:1;flex-direction:column;min-height:0}
.linked-bar{display:flex;align-items:center;gap:8px;padding:2px 6px;font-size:12px;color:var(--reader-muted);border-bottom:1px solid var(--reader-border,#e4e7ed)}
.linked-label{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.linked-bar a,.linked-bar button{flex:none;font-size:12px;color:var(--reader-accent,#3269d9);background:transparent;border:0;padding:0;cursor:pointer}
</style>
