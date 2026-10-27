<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import PlateEditor from '@/components/PlateEditor.vue'
import { writePlateContent, readPlateContent } from '@/components/rich-text/plateDocument'
import type { GraphNodeDetails } from './storage'
import { emptyPlateValue, hasPlateContent } from '@/components/rich-text/plateValue'
import LinkedDocumentPanel from './LinkedDocumentPanel.vue'
import { documentRefOf, type NodeDocumentAction } from './documentRefs'
const props = defineProps<{ node: GraphNodeDetails | null; readOnly?: boolean }>()
const emit = defineEmits<{ change: [id: string, value: unknown[]]; document: [id: string, action: NodeDocumentAction, documentId?: string] }>()
// A node either references an independent document or still carries a legacy
// inline body. Inline bodies stay editable here until explicitly promoted.
const documentId = computed(() => documentRefOf(props.node?.value))
const linked = ref<InstanceType<typeof LinkedDocumentPanel>>()
// Keep the editor runtime warm across selections. The bridge carries the source
// node ID on each edit, including messages queued before a selection change.
const content = computed(() => writePlateContent(props.node?.value.length && !documentId.value ? props.node.value : emptyPlateValue()))
const editor = ref<InstanceType<typeof PlateEditor>>()
// Reading is a presentation choice, separate from permission to edit the graph.
// Each newly selected object starts in reading mode; queued edits retain their ID.
const editing = ref(false), switching = ref(false), switchError = ref('')
const canEditGraph = computed(() => !!props.node && !props.readOnly && !props.node.readOnly)
const canEdit = computed(() => documentId.value ? !!linked.value?.canEdit : canEditGraph.value)
const hasInline = computed(() => !documentId.value && hasPlateContent(props.node?.value ?? []))
watch([() => props.node?.id, canEditGraph, documentId], () => { editing.value = false; switchError.value = '' })
async function toggleMode() {
  if (documentId.value) return linked.value?.toggleMode()
  if (!canEdit.value || switching.value) return
  if (!editing.value) { editing.value = true; return }
  switching.value = true
  try { await editor.value?.flush(); editing.value = false; switchError.value = '' }
  catch (error) { switchError.value = String(error) }
  finally { switching.value = false }
}
// A late queued inline edit must never overwrite a node that became a reference.
function inlineChange(id: string, value: string) {
  if (!id || props.readOnly || props.node?.readOnly || (id === props.node?.id && documentId.value)) return
  emit('change', id, readPlateContent(value))
}
async function flush() { await (documentId.value ? linked.value?.flush() : editor.value?.flush()) }
function request(action: NodeDocumentAction, id?: string) { if (props.node) emit('document', props.node.id, action, id) }
async function linkExisting() {
  try {
    const { value } = await ElMessageBox.prompt('输入文档 ID 或文档链接（/doc/…）。只能关联你有读取权限的 Plate 文档；关联不会改变文档权限。', '关联已有文档', { confirmButtonText: '关联', cancelButtonText: '取消', inputPattern: /\d/, inputErrorMessage: '请输入文档 ID' })
    const id = /\/doc\/(\d+)/.exec(value)?.[1] ?? value.trim()
    request('link', id)
  } catch { /* Cancelled. */ }
}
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
defineExpose({
  flush, toggleMode, canEdit, timeLabel, timeTitle,
  editing: computed(() => documentId.value ? !!linked.value?.editing : editing.value),
  switching: computed(() => documentId.value ? !!linked.value?.switching : switching.value),
})
</script>
<template>
  <div class="node-details">
    <p v-if="switchError" role="alert">{{ switchError }}</p>
    <p v-if="node?.lockedBy">{{ node.lockedBy }} 正在编辑此对象</p>
    <LinkedDocumentPanel v-if="node && documentId" :key="documentId" ref="linked" :document-id="documentId" :can-change-reference="canEditGraph" @detach="request('detach')" />
    <div v-if="node && !documentId && canEditGraph" class="document-actions">
      <button v-if="hasInline" type="button" title="把当前正文完整移入一个新的独立文档，节点改为引用它" @click="request('promote')">转为独立文档</button>
      <template v-else>
        <button type="button" title="新建一个独立文档并由此节点引用" @click="request('create')">新建独立文档</button>
        <button type="button" @click="linkExisting">关联已有文档</button>
      </template>
    </div>
    <PlateEditor v-show="node && !documentId" ref="editor" :model-value="content" :content-key="documentId ? '' : node?.id ?? ''" :read-only="!editing || !canEditGraph || !!documentId" @scoped-change="inlineChange" />
    <p v-if="!node">选择一个对象，阅读正文。</p>
  </div>
</template>
<style scoped>
.node-details { display:flex;flex:1;flex-direction:column;min-height:0;font-size:12px; }
.node-details :deep(.plate-body-editor),.node-details :deep(iframe) { min-height:0; }
.document-actions{display:flex;gap:8px;padding:2px 6px;font-size:12px}
.document-actions button{font-size:12px;color:var(--reader-accent,#3269d9);background:transparent;border:0;padding:0;cursor:pointer}
</style>
