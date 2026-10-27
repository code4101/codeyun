<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import PlateEditor from '@/components/PlateEditor.vue'
import { writePlateContent, readPlateContent } from '@/components/rich-text/plateDocument'
import type { GraphNodeDetails } from './storage'
import { emptyPlateValue } from '@/components/rich-text/plateValue'
const props = defineProps<{ node: GraphNodeDetails | null; readOnly?: boolean }>()
const emit = defineEmits<{ change: [id: string, value: unknown[]] }>()
// Keep the editor runtime warm across selections. The bridge carries the source
// node ID on each edit, including messages queued before a selection change.
const content = computed(() => writePlateContent(props.node?.value.length ? props.node.value : emptyPlateValue()))
const editor = ref<InstanceType<typeof PlateEditor>>()
// Reading is a presentation choice, separate from permission to edit the graph.
// Each newly selected object starts in reading mode; queued edits retain their ID.
const editing = ref(false), switching = ref(false), switchError = ref('')
const canEdit = computed(() => !!props.node && !props.readOnly && !props.node.readOnly)
watch([() => props.node?.id, canEdit], () => { editing.value = false; switchError.value = '' })
async function toggleMode() {
  if (!canEdit.value || switching.value) return
  if (!editing.value) { editing.value = true; return }
  switching.value = true
  try { await editor.value?.flush(); editing.value = false; switchError.value = '' }
  catch (error) { switchError.value = String(error) }
  finally { switching.value = false }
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
defineExpose({ flush: () => editor.value?.flush(), toggleMode, editing, switching, canEdit, timeLabel, timeTitle })
</script>
<template>
  <div class="node-details">
    <p v-if="switchError" role="alert">{{ switchError }}</p>
    <p v-if="node?.lockedBy">{{ node.lockedBy }} 正在编辑此对象</p>
    <PlateEditor v-show="node" ref="editor" :model-value="content" :content-key="node?.id ?? ''" :read-only="!editing || !canEdit" @scoped-change="(id, value) => { if (id && !readOnly && !node?.readOnly) emit('change', id, readPlateContent(value)) }" />
    <p v-if="!node">选择一个对象，阅读正文。</p>
  </div>
</template>
<style scoped>
.node-details { display:flex;flex:1;flex-direction:column;min-height:0;font-size:12px; }
.node-details :deep(.plate-body-editor),.node-details :deep(iframe) { min-height:0; }
</style>
