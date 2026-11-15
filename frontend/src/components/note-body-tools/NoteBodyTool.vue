<script setup lang="ts">
import { computed, defineAsyncComponent } from 'vue'
import type { NoteNode } from '@/api/notes'
import RichTextDocumentReader from '@/components/rich-text/RichTextDocumentReader.vue'
import type { RichTextDocument } from '@/components/rich-text/document'
import LinkBodyTool from './LinkBodyTool.vue'
import { detectNoteBodyTool } from './noteBodyTool'

const PlateEditor = defineAsyncComponent(() => import('@/components/PlateEditor.vue'))

const props = withDefaults(defineProps<{
  note: NoteNode
  editable?: boolean
  showToolbar?: boolean
}>(), { showToolbar: true })

const emit = defineEmits<{
  edit: []
}>()

const tool = computed(() => detectNoteBodyTool(props.note.format_type, props.note.content ?? ''))
const formatLabel = computed(() => {
  if (props.note.format_type === 'markdown') return 'Markdown'
  if (props.note.format_type === 'plate') return 'Plate'
  return 'HTML'
})
const readerDocument = computed<RichTextDocument>(() => ({
  id: String(props.note.id),
  title: props.note.title,
  content: props.note.content ?? '',
  format: tool.value.kind === 'document' ? tool.value.format : 'html',
  revision: String(props.note.version ?? props.note.updated_at ?? ''),
  capabilities: { canEdit: false, canAnnotate: false },
}))
</script>

<template>
  <LinkBodyTool
    v-if="tool.kind === 'link'"
    :url="tool.url"
    :note-title="note.title"
    :editable="editable && showToolbar"
    @edit="emit('edit')"
  />
  <section v-else class="note-document-body-tool" aria-label="笔记正文工具">
    <header v-if="showToolbar" class="tool-bar">
      <span class="tool-name">正文</span>
      <span class="tool-meta">{{ formatLabel }}</span>
      <span class="char-count">{{ (note.content ?? '').length.toLocaleString() }} 字符</span>
      <button v-if="editable" type="button" class="edit-button" @click="emit('edit')">编辑</button>
    </header>
    <div v-if="!note.content?.trim()" class="empty-body">暂无正文</div>
    <PlateEditor
      v-else-if="note.format_type === 'plate'"
      :key="String(note.id)"
      :model-value="note.content ?? ''"
      :read-only="true"
    />
    <div v-else class="document-sheet">
      <RichTextDocumentReader :document="readerDocument" />
    </div>
  </section>
</template>

<style scoped>
.note-document-body-tool{display:flex;flex-direction:column;min-width:0;color:#273447}
.tool-bar{position:sticky;top:0;z-index:2;display:flex;align-items:center;gap:7px;min-height:30px;padding:2px 2px 6px;border-bottom:1px solid #edf0f4;background:rgba(255,255,255,.96)}
.tool-name{font-size:12px;font-weight:600;color:#344256}.tool-meta,.char-count{color:#98a2b0;font-size:10px}.char-count{margin-left:auto}.edit-button{border:0;border-radius:3px;background:transparent;padding:4px 7px;color:#526175;font:inherit;font-size:11px;cursor:pointer}.edit-button:hover{background:#f1f5f9;color:#2368d1}
.document-sheet{box-sizing:border-box;width:min(100%,760px);min-width:0;padding:10px 2px 16px}.document-sheet :deep(.rich-text-document-reader){font-size:14px;line-height:1.66}.document-sheet :deep(.rich-text-document-reader h1){font-size:22px;margin-bottom:15px}.document-sheet :deep(.rich-text-document-reader h2){font-size:18px;margin:21px 0 8px}.document-sheet :deep(.rich-text-document-reader h3){font-size:15px;margin:16px 0 7px}.document-sheet :deep(.rich-text-document-reader p),.document-sheet :deep(.rich-text-document-reader ul),.document-sheet :deep(.rich-text-document-reader ol),.document-sheet :deep(.rich-text-document-reader pre),.document-sheet :deep(.rich-text-document-reader blockquote),.document-sheet :deep(.rich-text-document-reader figure){margin-bottom:9px}
.empty-body{margin:10px 2px;color:#98a2b0;font-size:12px}
.note-document-body-tool :deep(.plate-body-editor){min-height:0}
</style>
