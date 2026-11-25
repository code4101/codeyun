<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { errorMessage, http } from '@/api/httpErrors'
import PlateEditor from '@/components/VuePlateEditorHost'
import type { PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import MarkdownRenderer from '@/components/rich-text/MarkdownRenderer.vue'
import { emptyFaq, knowledgeChanged, PAPER_KNOWLEDGE_CHANGED, type FaqDraft, type FaqEntry, type FaqSource } from './paperFaq'

const props = defineProps<{ paper: string; draft?: FaqDraft | null }>()
const emit = defineEmits<{ consumed: []; openSource: [source: FaqSource] }>()
const items = ref<FaqEntry[]>([])
const allItems = ref<FaqEntry[]>([])
const editable = ref(false), loading = ref(false), busy = ref(false)
const error = ref(''), query = ref(''), expanded = ref('')
const form = ref<FaqDraft | null>(null)
const editing = ref<FaqEntry | null>(null)
const editor = ref<PlateEditorHandle>()
const endpoint = () => `/paper-research/papers/${encodeURIComponent(props.paper)}/faq`
const shown = computed(() => {
  const term = query.value.trim().toLocaleLowerCase()
  return items.value.filter(item => `${item.question}\n${item.answer}\n${item.evidence}`.toLocaleLowerCase().includes(term))
})
let generation = 0
async function load() {
  const n = ++generation
  loading.value = true; error.value = ''; form.value = null; editing.value = null
  try {
    const { data } = await http.get<{ items: FaqEntry[]; editable: boolean }>(endpoint())
    if (n !== generation) return
    allItems.value = data.items; items.value = data.items.filter(item => item.in_faq !== false); editable.value = data.editable
    if (props.draft && editable.value) begin(props.draft)
  } catch (e) { if (n === generation) error.value = errorMessage(e) }
  finally { if (n === generation) loading.value = false }
}
function begin(draft: FaqDraft = emptyFaq(), entry: FaqEntry | null = null) {
  // 再次操作已收录回答时直接编辑保存的版本，避免重复条目或丢掉用户的整理。
  if (!entry && draft.source.message_id) {
    entry = allItems.value.find(item => item.source.message_id === draft.source.message_id
      && item.source.ai === draft.source.ai && item.source.session === draft.source.session) ?? null
    if (entry) draft = entry
  }
  form.value = { ...draft, source: { ...draft.source }, in_faq: true }
  editing.value = entry; error.value = ''; emit('consumed')
}
watch(() => props.paper, () => { items.value = []; expanded.value = ''; query.value = ''; void load() }, { immediate: true })
watch(() => props.draft, value => { if (value && editable.value && !loading.value) begin(value) })
async function save() {
  if (!form.value || busy.value) return
  const draft = form.value
  const current = editor.value
  await current?.waitForImages()
  if (draft !== form.value || current !== editor.value || busy.value) return
  const answer = current?.snapshotMarkdown() ?? draft.answer
  if (!draft.question.trim() || !answer.trim()) return
  const paper = props.paper, base = endpoint(), previous = editing.value
  busy.value = true; error.value = ''
  try {
    const payload = { ...draft, answer, base_version: previous?.version }
    const { data } = previous
      ? await http.put<FaqEntry>(`${base}/${previous.id}`, payload)
      : await http.post<FaqEntry>(base, payload)
    if (props.paper !== paper) return
    items.value = [data, ...items.value.filter(item => item.id !== data.id)]
    allItems.value = [data, ...allItems.value.filter(item => item.id !== data.id)]
    expanded.value = data.id; query.value = ''; form.value = null; editing.value = null
    knowledgeChanged(paper)
  } catch (e) { if (props.paper === paper) error.value = errorMessage(e) }
  finally { busy.value = false }
}
async function remove(item: FaqEntry) {
  try { await ElMessageBox.confirm(`删除“${item.question}”？`, '删除 FAQ', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }) }
  catch { return }
  const paper = props.paper, base = endpoint()
  busy.value = true; error.value = ''
  try {
    await http.delete(`${base}/${item.id}`, { params: { base_version: item.version } })
    if (props.paper === paper) items.value = items.value.filter(row => row.id !== item.id)
    knowledgeChanged(paper)
  } catch (e) { if (props.paper === paper) error.value = errorMessage(e) }
  finally { busy.value = false; void load() }
}
function onKnowledgeChanged(event: Event) {
  if ((event as CustomEvent).detail === props.paper && !busy.value && !form.value) void load()
}
onMounted(() => window.addEventListener(PAPER_KNOWLEDGE_CHANGED, onKnowledgeChanged))
onBeforeUnmount(() => window.removeEventListener(PAPER_KNOWLEDGE_CHANGED, onKnowledgeChanged))
</script>

<template>
  <section class="paper-faq" aria-label="论文 FAQ">
    <header v-if="editable && !form"><button type="button" @click="begin()">新增问答</button></header>
    <p v-if="loading" role="status">正在加载…</p>
    <p v-if="error" class="error" role="alert">{{ error }} <button v-if="!form" type="button" @click="load">重试</button></p>
    <form v-if="form" @submit.prevent="save">
      <label>问题<input v-model="form.question" required maxlength="4000" :disabled="busy" /></label>
      <div>回答<PlateEditor ref="editor" v-model="form.answer" markdown :read-only="busy" @save="save" /></div>
      <label>论文依据<input v-model="form.evidence" maxlength="4000" :disabled="busy" placeholder="例如 §3.1、附录 C.2（选填）" /></label>
      <div class="actions"><button type="submit" :disabled="busy || !form.question.trim() || !form.answer.trim()">{{ busy ? '保存中…' : editing ? '保存修改' : '保存' }}</button><button type="button" :disabled="busy" @click="form = null; editing = null">取消</button></div>
    </form>
    <template v-else-if="!loading">
      <input v-if="items.length" v-model="query" class="search" type="search" aria-label="搜索 FAQ" placeholder="搜索问答" />
      <p v-if="!items.length && !error" class="empty">还没有精选问答。{{ editable ? '点击回答下方的「存入 FAQ」，或直接新增。' : '' }}</p>
      <p v-else-if="!shown.length && !error" class="empty">没有匹配的问答。</p>
      <article v-for="item in shown" :key="item.id">
        <h3><button type="button" :aria-expanded="expanded === item.id" @click="expanded = expanded === item.id ? '' : item.id"><span aria-hidden="true">{{ expanded === item.id ? '▾' : '▸' }}</span>{{ item.question }}</button></h3>
        <div v-if="expanded === item.id" class="detail">
          <MarkdownRenderer :markdown="item.answer" />
          <p v-if="item.evidence" class="evidence">依据：{{ item.evidence }}</p>
          <div class="actions">
            <button v-if="item.source.session && item.source.ai" type="button" @click="emit('openSource', item.source)">查看来源对话</button>
            <template v-if="editable"><button type="button" :disabled="busy" @click="begin(item, item)">编辑</button><button type="button" :disabled="busy" @click="remove(item)">删除</button></template>
          </div>
        </div>
      </article>
    </template>
  </section>
</template>

<style scoped>
.paper-faq{height:100%;min-height:0;overflow:auto;box-sizing:border-box;padding:14px;color:var(--el-text-color-primary);background:var(--el-bg-color);font-size:13px;line-height:1.65;overflow-wrap:anywhere}
header,.actions{display:flex;align-items:center;gap:10px;flex-wrap:wrap}header{margin-bottom:12px}header strong{font-size:15px}button,input,textarea{font:inherit}button{cursor:pointer;border:1px solid var(--el-border-color);border-radius:5px;background:var(--el-bg-color);color:var(--el-text-color-primary);padding:3px 8px}button:hover{color:var(--el-color-primary);border-color:var(--el-color-primary)}button:disabled{opacity:.6;cursor:default}button:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:2px}input,textarea{width:100%;min-width:0;box-sizing:border-box;padding:6px 8px;border:1px solid var(--el-border-color);border-radius:5px;background:var(--el-bg-color);color:inherit}textarea{resize:vertical}label{display:block;margin:10px 0}label input,label textarea{display:block;margin-top:4px}.search{margin-bottom:10px}article{border-top:1px solid var(--el-border-color-lighter);padding:9px 0}h3{margin:0;font-size:13px}h3 button{display:flex;gap:6px;align-items:baseline;text-align:left;border:0;padding:0;width:100%;background:transparent;font-weight:600}.detail{padding:8px 0 2px}.detail :deep(.x-md-renderer){font-size:13px;line-height:1.7}.detail :deep(table){display:block;max-width:100%;overflow-x:auto}.detail :deep(pre){max-width:100%;overflow:auto}.evidence,.empty{color:var(--el-text-color-secondary)}.error{color:var(--el-color-danger)}.actions{margin-top:8px}
</style>
