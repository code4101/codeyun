<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import PlateEditor from '@/components/PlateEditor.vue'
import NoteDocAccessDialog from '@/components/NoteDocAccessDialog.vue'
import { fetchNoteDoc, updateNoteDoc, type NoteNode } from '@/api/notes'
import { readPlateContent } from '@/components/rich-text/plateDocument'
import { createSaveMutationId, getSaveClientInstanceId } from '@/utils/saveMutationIdentity'

/** Body of a node that references an independent document. Reads and writes go
 * straight to /api/note-docs with the document's own version/field conflicts;
 * typing never saves the graph. Access comes from the document, not the graph. */
const props = defineProps<{ documentId: string; canChangeReference?: boolean }>()
const emit = defineEmits<{ detach: [] }>()
const router = useRouter()
const doc = ref<NoteNode | null>(null)
const state = ref<'loading' | 'ready' | 'unavailable' | 'unsupported'>('loading')
const editing = ref(false), switching = ref(false), saving = ref(false), conflict = ref(false), error = ref(''), shareOpen = ref(false)
const content = ref('')
const editor = ref<InstanceType<typeof PlateEditor>>()
const canEdit = computed(() => state.value === 'ready' && !!doc.value?.access?.capabilities?.can_edit_content)
const canShare = computed(() => !!doc.value?.access?.capabilities?.can_manage_access)
const href = computed(() => router.resolve(`/doc/${encodeURIComponent(props.documentId)}`).href)
const clientId = getSaveClientInstanceId()
let saved = '', pending: string | null = null, inflight: Promise<void> | null = null
let timer: ReturnType<typeof setTimeout> | undefined, socket: WebSocket | null = null, closed = false

const message = (reason: unknown) => {
  const detail = (reason as any)?.response?.data?.detail
  return typeof detail === 'string' ? detail : detail?.message ?? (reason instanceof Error ? reason.message : String(reason))
}
async function load() {
  clearTimeout(timer); pending = null; conflict.value = false; error.value = ''
  try {
    const note = await fetchNoteDoc(props.documentId)
    if (closed) return
    doc.value = note
    if (!note) { state.value = 'unavailable'; return }
    if (note.format_type !== 'plate') { state.value = 'unsupported'; return }
    readPlateContent(note.content ?? '')
    saved = content.value = note.content ?? ''
    state.value = 'ready'
  } catch (reason) { error.value = message(reason); state.value = 'unavailable' }
}
function queue(value: string) {
  pending = value
  clearTimeout(timer)
  if (!conflict.value) timer = setTimeout(() => { void save().catch(() => {}) }, 800)
}
/** One request in flight; the newest draft wins and a failed draft is retained. */
async function save(): Promise<void> {
  clearTimeout(timer)
  while (inflight) await inflight.catch(() => {})
  if (pending === null || pending === saved || !doc.value) { pending = null; return }
  if (conflict.value) throw new Error('文档已在别处修改，请重新载入后再编辑')
  const next = pending
  pending = null
  saving.value = true
  inflight = (async () => {
    try {
      const note = await updateNoteDoc(props.documentId, { content: next, base_version: doc.value!.version,
        expected_fields: { content: saved }, mutation_id: createSaveMutationId(), client_instance_id: clientId })
      doc.value = { ...note, access: note.access ?? doc.value!.access }
      saved = note.content ?? next
      error.value = ''
    } catch (reason) {
      pending ??= next
      if ((reason as any)?.response?.status === 409) conflict.value = true
      error.value = message(reason)
      throw reason
    } finally { saving.value = false; inflight = null }
  })()
  await inflight
  if (pending !== null) return save()
}
async function flush() {
  if (state.value !== 'ready') return
  await editor.value?.flush()
  await save()
}
async function toggleMode() {
  if (!canEdit.value || switching.value) return
  if (!editing.value) { editing.value = true; return }
  switching.value = true
  try { await flush(); editing.value = false } catch (reason) { error.value = message(reason) } finally { switching.value = false }
}
async function reload() { editing.value = false; await load() }
function subscribe() {
  if (closed) return
  const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
  const current = new WebSocket(`${protocol}//${location.host}/api/note-docs/ws/resources/note/${encodeURIComponent(props.documentId)}`)
  socket = current
  current.onmessage = event => {
    let data: any
    try { data = JSON.parse(String(event.data || '{}')) } catch { return }
    if (data.type !== 'resource-updated' || data.client_instance_id === clientId) return
    if (Number(data.version) <= Number(doc.value?.version ?? 0)) return
    // Never replace an unsaved draft; its save reports a field conflict instead.
    if (pending === null && !inflight && !editing.value) void load()
  }
  current.onclose = () => { if (socket === current && !closed) setTimeout(subscribe, 3000) }
}
onMounted(async () => { await load(); subscribe() })
onBeforeUnmount(() => { closed = true; clearTimeout(timer); void save().catch(() => {}); socket?.close() })
defineExpose({ flush, toggleMode, editing, switching, canEdit })
</script>
<template>
  <div class="linked-document">
    <div class="linked-bar">
      <span class="linked-title" :title="`独立文档 #${documentId}`">📄 {{ doc?.title || `文档 #${documentId}` }}</span>
      <small v-if="saving">保存中</small>
      <a :href="href" target="_blank" rel="noopener">打开</a>
      <button v-if="canShare" type="button" @click="shareOpen = true">分享</button>
      <button type="button" @click="reload">刷新</button>
      <button v-if="canChangeReference" type="button" title="仅移除节点对文档的引用；文档本身保留" @click="emit('detach')">解除关联</button>
    </div>
    <p v-if="error" role="alert">{{ error }} <button v-if="conflict" type="button" @click="reload">重新载入（放弃未保存修改）</button></p>
    <p v-if="state === 'loading'">正在读取文档…</p>
    <p v-else-if="state === 'unavailable'">无法读取文档 #{{ documentId }}：文档不存在或你没有读取权限。引用不授予文档权限。</p>
    <p v-else-if="state === 'unsupported'">此文档不是 Plate 正文，请<a :href="href" target="_blank" rel="noopener">在独立页面打开</a>。</p>
    <PlateEditor v-if="state === 'ready'" ref="editor" :model-value="content" :content-key="`doc:${documentId}`" :read-only="!editing || !canEdit" @change="queue" />
    <NoteDocAccessDialog v-if="shareOpen" v-model="shareOpen" :note-ref="documentId" :title="doc?.title" />
  </div>
</template>
<style scoped>
.linked-document{display:flex;flex:1;flex-direction:column;min-height:0}
.linked-bar{display:flex;align-items:center;gap:8px;padding:2px 6px;font-size:12px;color:var(--reader-muted);border-bottom:1px solid var(--reader-border,#e4e7ed)}
.linked-title{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--reader-text)}
.linked-bar a,.linked-bar button{flex:none;font-size:12px;color:var(--reader-accent,#3269d9);background:transparent;border:0;padding:0;cursor:pointer}
.linked-document p{padding:6px 10px;margin:0}
</style>
