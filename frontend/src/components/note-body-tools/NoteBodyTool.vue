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
  <div v-else-if="tool.kind === 'source-link'" class="weekly-source">
    <a :href="tool.url" target="_blank" rel="noopener noreferrer">{{ tool.url }}</a>
  </div>
  <section v-else class="note-document-body-tool" :class="{ 'is-plate': note.format_type === 'plate' }" aria-label="笔记正文工具">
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
.weekly-source { padding: 10px 2px; min-width: 0; overflow-wrap: anywhere; }
.note-document-body-tool{display:flex;flex-direction:column;min-width:0;color:#273447}
.tool-bar{position:sticky;top:0;z-index:2;display:flex;align-items:center;gap:7px;min-height:30px;padding:2px 2px 6px;border-bottom:1px solid #edf0f4;background:rgba(255,255,255,.96)}
.tool-name{font-size:12px;font-weight:600;color:#344256}.tool-meta,.char-count{color:#98a2b0;font-size:10px}.char-count{margin-left:auto}.edit-button{border:0;border-radius:3px;background:transparent;padding:4px 7px;color:#526175;font:inherit;font-size:11px;cursor:pointer}.edit-button:hover{background:#f1f5f9;color:#2368d1}
.document-sheet{box-sizing:border-box;width:min(100%,760px);min-width:0;padding:10px 2px 16px}.document-sheet :deep(.rich-text-document-reader){font-size:14px;line-height:1.66}.document-sheet :deep(.rich-text-document-reader h1){font-size:22px;margin-bottom:15px}.document-sheet :deep(.rich-text-document-reader h2){font-size:18px;margin:21px 0 8px}.document-sheet :deep(.rich-text-document-reader h3){font-size:15px;margin:16px 0 7px}.document-sheet :deep(.rich-text-document-reader p),.document-sheet :deep(.rich-text-document-reader ul),.document-sheet :deep(.rich-text-document-reader ol),.document-sheet :deep(.rich-text-document-reader pre),.document-sheet :deep(.rich-text-document-reader blockquote),.document-sheet :deep(.rich-text-document-reader figure){margin-bottom:9px}
/* 笔记分栏采用紧凑列表，不沿用浏览器为文章预留的 40px 缩进。 */
.document-sheet :deep(.rich-text-document-reader ol),
.document-sheet :deep(.rich-text-document-reader ul){padding-inline-start:1.6em;margin-inline:0;list-style-position:outside}
.document-sheet :deep(.rich-text-document-reader li){margin-block:0;padding-inline-start:.1em}
.document-sheet :deep(.rich-text-document-reader li > p){margin-block:0 .25em}
.document-sheet :deep(.rich-text-document-reader li > p:last-child){margin-bottom:0}
.document-sheet :deep(.rich-text-document-reader li > ol),
.document-sheet :deep(.rich-text-document-reader li > ul){padding-inline-start:1.4em;margin-block:.25em}
.document-sheet :deep(.rich-text-document-reader > p){margin-bottom:.5em}
.empty-body{margin:10px 2px;color:#98a2b0;font-size:12px}
/* Plate 自身负责正文滚动，沿用面板的剩余空间，不建立固定高度的阅读窗口。 */
.note-document-body-tool.is-plate{flex:1;min-height:0}
.note-document-body-tool.is-plate :deep(.plate-body-editor){min-height:0;height:auto}
.note-document-body-tool.is-plate :deep(.plate-body-editor > iframe){min-height:0}
</style>
