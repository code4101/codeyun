<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import PlateEditor from '@/components/PlateEditor.vue'
import { writePlateContent, readPlateContent } from '@/components/rich-text/plateDocument'
import type { GraphNodeDetails } from './storage'
import { emptyPlateValue, hasPlateContent } from '@/components/rich-text/plateValue'
import type { NoteNode } from '@/api/notes'
import LinkedDocumentPanel from './LinkedDocumentPanel.vue'
import { nodeBodyState, type NodeDocumentAction } from './documentRefs'
const props = defineProps<{ node: GraphNodeDetails | null; readOnly?: boolean }>()
const emit = defineEmits<{ change: [id: string, value: unknown[]]; document: [id: string, action: NodeDocumentAction, documentId?: string] }>()
/** A node body is an independent document (normal path), a legacy inline body
 * (editable until promoted), an unresolved imported reference, or nothing yet.
 * A blank node never starts a new inline body: its first edit creates a
 * document. The graph role governs references only; a linked document's own
 * ACL governs reading/editing/sharing it. */
const body = computed(() => nodeBodyState(props.node?.value, hasPlateContent(props.node?.value ?? [])))
const documentId = computed(() => body.value.kind === 'linked' ? body.value.documentId : null)
const linked = ref<InstanceType<typeof LinkedDocumentPanel>>()
const linkedNote = ref<NoteNode | null>(null)
// Document ID whose load finished (note or null); capabilities are unknown before.
const loadedDocumentId = ref<string | null>(null)
function documentLoaded(note: NoteNode | null) { linkedNote.value = note; loadedDocumentId.value = documentId.value }
// Keep the inline editor runtime warm across selections. The bridge carries the
// source node ID on each edit, including messages queued before a selection change.
const content = computed(() => writePlateContent(body.value.kind === 'inline' ? props.node!.value : emptyPlateValue()))
const editor = ref<InstanceType<typeof PlateEditor>>()
// Reading is a presentation choice, separate from permission to edit.
// Each newly selected object starts in reading mode; queued edits retain their ID.
const editing = ref(false), switching = ref(false), switchError = ref('')
const organizing = ref(false)
const canOrganize = computed(() => canEdit.value && editing.value && (body.value.kind === 'inline' || (body.value.kind === 'linked' && linkedNote.value?.format_type === 'plate')))
const canEditGraph = computed(() => !!props.node && !props.readOnly && !props.node.readOnly)
const canEdit = computed(() => {
  if (body.value.kind === 'linked') return !!linked.value?.canEdit
  return body.value.kind !== 'unresolved' && canEditGraph.value
})
// After "edit" on a blank node creates its document, continue in edit mode there.
let editAfterCreate: string | null = null
// The pending intent survives the transient empty selection of an editor reopen.
watch([() => props.node?.id, documentId], ([id, docId]) => {
  switchError.value = ''
  if (editAfterCreate && id === editAfterCreate && docId) { editAfterCreate = null; editing.value = true; return }
  if (id && id !== editAfterCreate) editAfterCreate = null
  editing.value = false
})
// Keep an edit intent while the linked document is still loading; drop it only
// once its own capabilities are known (e.g. viewer-only or unavailable).
watch([canEdit, loadedDocumentId], ([value]) => {
  if (!value && !(documentId.value && loadedDocumentId.value !== documentId.value)) editing.value = false
})
async function toggleMode() {
  if (!canEdit.value || switching.value || !props.node) return
  if (!editing.value) {
    if (body.value.kind === 'none') { createDocument(); return }
    editing.value = true; return
  }
  switching.value = true
  // Leaving edit mode first persists the final keystroke of either editor.
  try { await (documentId.value ? linked.value?.flush() : editor.value?.flush()); editing.value = false; switchError.value = '' }
  catch (error) { switchError.value = String(error) }
  finally { switching.value = false }
}
async function flush() { await linked.value?.flush(); await editor.value?.flush() }
async function organize() {
  if (!canOrganize.value || organizing.value) throw new Error('请先选中文档并切换到编辑模式')
  organizing.value = true
  try {
    const result = await (documentId.value ? linked.value?.organize() : editor.value?.organize())
    if (!result) throw new Error('正文编辑器尚未就绪')
    return result
  } finally { organizing.value = false }
}
/** The normal first edit of a blank node: create its document, then edit it. */
function createDocument() { if (props.node) { editAfterCreate = props.node.id; request('create') } }
function request(action: NodeDocumentAction, id?: string) { if (props.node) emit('document', props.node.id, action, id) }
async function linkExisting() {
  try {
    const { value } = await ElMessageBox.prompt('输入文档 ID 或文档链接（/doc/…）。只能关联你有读取权限的文档；关联不会改变文档权限。', '关联已有文档', { confirmButtonText: '关联', cancelButtonText: '取消', inputPattern: /\d/, inputErrorMessage: '请输入文档 ID' })
    const id = /\/doc\/(\d+)/.exec(value)?.[1] ?? value.trim()
    request('link', id)
  } catch { /* Cancelled. */ }
}
// A late queued inline edit must never overwrite a node that is no longer inline.
function inlineChange(id: string, value: string) {
  if (!id || props.readOnly || props.node?.readOnly || (id === props.node?.id && body.value.kind !== 'inline')) return
  emit('change', id, readPlateContent(value))
}
/** Header times: a linked body shows its document's times, not the node's. */
const times = computed(() => {
  if (!documentId.value) return { createdAt: props.node?.createdAt ?? null, updatedAt: props.node?.updatedAt ?? null }
  // The panel's live note follows local saves; the loaded note is the fallback.
  const note = linked.value?.note ?? linkedNote.value
  return { createdAt: note?.created_at || null, updatedAt: note?.updated_at || null }
})
const pad = (value: number) => String(value).padStart(2, '0')
// The dock header is one line: drop the parts shared with today; the tooltip keeps the full time.
function timeLabel(value?: number | null) {
  if (!value) return '补齐中'
  const date = new Date(value), now = new Date(), clock = `${pad(date.getHours())}:${pad(date.getMinutes())}`
  if (date.toDateString() === now.toDateString()) return clock
  const day = `${pad(date.getMonth() + 1)}/${pad(date.getDate())}`
  return `${date.getFullYear() === now.getFullYear() ? day : `${date.getFullYear()}/${day}`} ${clock}`
}
function timeTitle(value?: number | null) {
  return value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '补齐中'
}
// The header owns the mode switch and timestamps; see GraphWorkspace #details-actions.
defineExpose({ flush, organize, canOrganize, organizing, toggleMode, canEdit, editing, switching, times, timeLabel, timeTitle })
</script>
<template>
  <div class="node-details">
    <p v-if="switchError" role="alert">{{ switchError }}</p>
    <p v-if="node?.lockedBy && body.kind !== 'linked'">{{ node.lockedBy }} 正在编辑此对象</p>
    <LinkedDocumentPanel ref="linked" :document-id="node ? documentId : null" :reading="!editing" :can-change-reference="canEditGraph" @detach="request('detach')" @loaded="documentLoaded" />
    <div v-if="node && body.kind === 'none'" class="document-start">
      <p>此对象还没有正文。正文是独立文档，可单独打开、分享，并被多个节点引用。</p>
      <div v-if="canEditGraph" class="document-actions">
        <button type="button" class="primary" @click="createDocument">新建正文文档</button>
        <button type="button" @click="linkExisting">关联已有文档</button>
      </div>
    </div>
    <div v-else-if="node && body.kind === 'unresolved'" class="document-start" role="status">
      <p>导入的正文文档未能恢复{{ body.originId ? `（原文档 #${body.originId}）` : '' }}，未与本地任何文档绑定。</p>
      <div v-if="canEditGraph" class="document-actions">
        <button type="button" class="primary" @click="request('create')">新建正文文档</button>
        <button type="button" @click="linkExisting">关联已有文档</button>
        <button type="button" @click="request('detach')">移除引用</button>
      </div>
    </div>
    <div v-else-if="node && body.kind === 'inline' && canEditGraph" class="document-actions legacy">
      <span>旧版内嵌正文</span>
      <button type="button" title="把当前正文完整移入一个新的独立文档，节点改为引用它" @click="request('promote')">转为独立文档</button>
    </div>
    <PlateEditor v-show="node && body.kind === 'inline'" ref="editor" :model-value="content" :content-key="body.kind === 'inline' ? node?.id ?? '' : ''" :read-only="!editing || !canEditGraph || body.kind !== 'inline'" @scoped-change="inlineChange" />
    <p v-if="!node">选择一个对象，阅读正文。</p>
  </div>
</template>
<style scoped>
.node-details { display:flex;flex:1;flex-direction:column;min-height:0;font-size:12px; }
.node-details :deep(.plate-body-editor),.node-details :deep(iframe) { min-height:0; }
.document-start{padding:8px 10px;color:var(--reader-muted)}
.document-start p{margin:0 0 6px}
.document-actions{display:flex;align-items:center;gap:10px;padding:2px 6px;font-size:12px}
.document-start .document-actions{padding:0}
.document-actions.legacy span{color:var(--reader-muted)}
.document-actions button{font-size:12px;color:var(--reader-accent,#3269d9);background:transparent;border:0;padding:0;cursor:pointer}
.document-actions button.primary{font-weight:600}
</style>
