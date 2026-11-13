<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { errorMessage, http } from '@/research/api/http'
import MarkdownRenderer from '@/research/components/markdown/MarkdownRenderer.vue'
import '@lingnet/chat/markdown.css'

type Question = { id: string; number: number; question: string; answer: string; evidence: string[] }
type Group = { id: string; title: string; questions: string[] }
type Analysis = {
  template: { id: string; version: number; title: string; description: string; groups: Group[] }
  available: boolean
  analyzed_at: string
  basis: string[]
  used_highlights: number
  questions: Question[]
}

const props = defineProps<{ paper: string }>()
const data = ref<Analysis | null>(null)
const loadError = ref('')
const actionError = ref('')
const loading = ref(true)
const regenerating = ref(false)
const answered = computed(() => data.value?.questions.filter(item => item.answer).length ?? 0)
const groups = computed(() => data.value?.template.groups.map(group => ({
  ...group,
  items: group.questions.map(id => data.value?.questions.find(item => item.id === id)).filter((item): item is Question => Boolean(item)),
})) ?? [])

function formatGeneratedAt(value: string): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

const generatedAt = computed(() => formatGeneratedAt(data.value?.analyzed_at ?? ''))
const generationSummary = computed(() => {
  if (!data.value?.available) return ''
  return data.value.used_highlights
    ? `已根据论文原文和 ${data.value.used_highlights} 条高亮生成`
    : '已根据论文原文生成'
})

async function load() {
  loading.value = true
  loadError.value = ''
  actionError.value = ''
  try {
    data.value = (await http.get<Analysis>(
      `/paper-research/papers/${props.paper}/analysis`,
      { timeout: 30_000 },
    )).data
  } catch (value) {
    loadError.value = errorMessage(value)
  } finally {
    loading.value = false
  }
}

async function regenerate() {
  if (regenerating.value) return
  const requestedPaper = props.paper
  regenerating.value = true
  actionError.value = ''
  try {
    const result = (await http.post<Analysis>(
      `/paper-research/papers/${requestedPaper}/analysis`,
      {},
      { timeout: 300_000 },
    )).data
    if (props.paper !== requestedPaper) return
    data.value = result
  } catch (value) {
    if (props.paper === requestedPaper) actionError.value = errorMessage(value)
  } finally {
    regenerating.value = false
  }
}

onMounted(load)
watch(() => props.paper, load)
</script>

<template>
  <div class="ten-questions">
    <header v-if="data">
      <div class="heading">
        <div class="title-row">
          <strong>论文十问</strong>
          <span v-if="data.available" class="status">{{ answered }} / 10</span>
          <span v-else class="status pending">尚未分析</span>
        </div>
        <p class="intro">{{ data.template.description }}</p>
      </div>
      <button
        type="button"
        class="regenerate"
        :disabled="regenerating"
        title="结合论文原文和当前高亮重新生成"
        @click="regenerate"
      >
        {{ regenerating ? '正在生成…' : '重新生成' }}
      </button>
    </header>

    <p v-if="loading" class="message">正在读取论文分析…</p>
    <p v-else-if="loadError" class="message error">加载失败：{{ loadError }}</p>
    <template v-else-if="data">
      <p v-if="regenerating" class="notice generating" role="status">正在结合论文原文和当前高亮重新梳理，通常需要一到三分钟。</p>
      <p v-else-if="actionError" class="notice error" role="alert">重新生成失败：{{ actionError }}。当前内容已保留。</p>
      <p v-else-if="generationSummary" class="notice success" role="status">
        {{ generationSummary }}<template v-if="generatedAt"> · 生成于 <time :datetime="data.analyzed_at">{{ generatedAt }}</time></template>
      </p>

      <section v-for="group in groups" :key="group.id" class="question-group">
        <h3>{{ group.title }}</h3>
        <article v-for="item in group.items" :key="item.id" class="question">
          <h4><span>{{ item.number }}</span>{{ item.question }}</h4>
          <div v-if="item.answer" class="answer">
            <MarkdownRenderer class="x-md-renderer lingnet-markdown" :markdown="item.answer" sanitize />
          </div>
          <p v-else class="empty">这篇论文还没有填写此问。</p>
          <p v-if="item.evidence.length" class="evidence">依据：{{ item.evidence.join(' · ') }}</p>
        </article>
      </section>
      <footer v-if="data.basis.length">分析依据：{{ data.basis.join(' · ') }}</footer>
    </template>
  </div>
</template>

<style scoped>
.ten-questions{height:100%;min-height:0;box-sizing:border-box;padding:14px;overflow-y:auto;overscroll-behavior:contain;scrollbar-gutter:stable;color:var(--el-text-color-primary);background:var(--el-bg-color);font-size:13px;line-height:1.7}
header{display:flex;align-items:flex-start;gap:12px;margin-bottom:16px}.heading{flex:1;min-width:0}.title-row{display:flex;align-items:center;flex-wrap:wrap;gap:8px}.title-row strong{font-size:15px;line-height:1.4}.intro{margin:4px 0 0;color:var(--el-text-color-secondary)}.status{padding:1px 7px;border-radius:999px;background:#f3e8ff;color:#7c3aed;font-size:11px;font-variant-numeric:tabular-nums;line-height:1.6}.status.pending{background:var(--el-fill-color-light);color:var(--el-text-color-secondary)}
.regenerate{flex:none;min-height:30px;padding:4px 10px;border:1px solid #c4b5fd;border-radius:7px;background:#fff;color:#6d28d9;font:inherit;font-size:12px;font-weight:550;cursor:pointer;transition:background .15s,border-color .15s,box-shadow .15s}.regenerate:hover:not(:disabled){border-color:#8b5cf6;background:#faf5ff}.regenerate:focus-visible{outline:0;box-shadow:0 0 0 3px #ede9fe}.regenerate:disabled{cursor:default;opacity:.65}
.message{margin:0;color:var(--el-text-color-secondary)}.message.error{color:#b91c1c}.notice{margin:0 0 14px;padding:8px 10px;border:1px solid var(--el-border-color-lighter);border-radius:7px;background:var(--el-fill-color-lighter);color:var(--el-text-color-secondary);font-size:12px}.notice.generating{color:#6d28d9;border-color:#ddd6fe;background:#faf5ff}.notice.success{color:#166534;border-color:#bbf7d0;background:#f0fdf4}.notice.error{color:#b91c1c;border-color:#fecaca;background:#fef2f2}.notice time{white-space:nowrap;font-variant-numeric:tabular-nums}.question-group+.question-group{margin-top:20px}
h3{margin:0 0 8px;font-size:12px;font-weight:600;letter-spacing:.08em;color:var(--el-text-color-secondary)}
.question{padding:10px 0;border-top:1px solid var(--el-border-color-lighter)}.question:first-of-type{border-top:0}.question h4{display:grid;grid-template-columns:22px minmax(0,1fr);gap:6px;margin:0 0 6px;font-size:13px;line-height:1.55}.question h4 span{display:grid;place-items:center;align-self:start;width:20px;height:20px;border-radius:50%;background:#f3e8ff;color:#7c3aed;font-size:11px;font-variant-numeric:tabular-nums}.question p{margin:0 0 0 28px}.answer{margin-left:28px}.answer :deep(.x-md-renderer){font-size:inherit;line-height:inherit}.answer :deep(p){margin:0 0 6px}.answer :deep(p:last-child){margin-bottom:0}.answer :deep(ul),.answer :deep(ol){margin:4px 0 6px;padding-left:1.45em}.answer :deep(li){margin:2px 0}.answer :deep(li>p){margin:0}.empty{color:var(--el-text-color-placeholder)}.evidence{margin-top:5px!important;color:var(--el-text-color-secondary);font-size:12px}
footer{margin-top:18px;padding-top:12px;border-top:1px solid var(--el-border-color-lighter);color:var(--el-text-color-secondary);font-size:12px}
</style>
