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
      <span v-if="!data.available" class="status pending">{{ answered ? `${answered} / 10` : '尚未分析' }}</span>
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
.ten-questions{height:100%;min-height:0;box-sizing:border-box;padding:8px 10px;overflow-y:auto;overscroll-behavior:contain;scrollbar-gutter:stable;color:var(--el-text-color-primary);background:var(--el-bg-color);font-size:13px;line-height:1.55}
header{display:flex;align-items:center;gap:8px;margin-bottom:8px}.status{color:var(--el-text-color-secondary);font-size:12px}
.regenerate{padding:3px 8px;border:1px solid var(--el-border-color);border-radius:4px;background:var(--el-bg-color);color:var(--el-text-color-primary);font:inherit;font-size:12px;cursor:pointer}.regenerate:hover:not(:disabled){background:var(--el-fill-color-light)}.regenerate:focus-visible{outline:2px solid var(--el-color-primary);outline-offset:2px}.regenerate:disabled{cursor:default;opacity:.65}
.message{margin:0;color:var(--el-text-color-secondary)}.notice{margin:0 0 8px;padding:5px 7px;border-radius:4px;background:var(--el-fill-color-light);font-size:12px}.error{color:#b91c1c}.generating{color:var(--el-color-primary)}
.question-group+.question-group{margin-top:20px}h3{margin:0 0 8px;font-size:12px;font-weight:600;letter-spacing:.08em;color:var(--el-text-color-secondary)}
.question{--number-width:22px;--number-gap:6px;display:grid;grid-template-columns:var(--number-width) minmax(0,1fr);column-gap:var(--number-gap);padding:10px 0;border-top:1px solid var(--el-border-color-lighter)}.question:first-of-type{border-top:0}.question h4{grid-column:1/-1;display:grid;grid-template-columns:var(--number-width) minmax(0,1fr);align-items:start;gap:var(--number-gap);margin:0 0 6px;font-size:13px;line-height:1.55}.question h4 span{display:grid;place-items:center;align-self:start;width:20px;height:20px;border-radius:50%;background:#f3e8ff;color:#7c3aed;font-size:11px;font-weight:400;font-variant-numeric:tabular-nums}.answer{min-width:0;margin:0}.empty{margin:0;color:var(--el-text-color-placeholder)}.evidence{margin:4px 0 0;color:var(--el-text-color-secondary);font-size:11px;line-height:1.4}
/* 题号独占左列；正文、空态与依据共用标题文字列，内部列表只缩进一级。 */
.answer,.empty,.evidence{grid-column:2;min-width:0}
/* Markdown 组件给根节点写了内联 16px padding；答案区由面板统一控制留白。 */
.answer :deep(.x-md-renderer){font-size:inherit;line-height:inherit;padding:0!important}
.answer :deep(p),.answer :deep(.x-md-paragraph){margin:0 0 4px;text-indent:0;line-height:inherit}
.answer :deep(p:last-child){margin-bottom:0}
.answer :deep(ul),.answer :deep(ol){margin:3px 0 5px;padding-left:1.4em}
.answer :deep(li){margin:1px 0;padding:0;line-height:inherit}.answer :deep(li>p){margin:0}
.answer :deep(h1),.answer :deep(h2),.answer :deep(h3),.answer :deep(h4){margin:5px 0 3px;font-size:13px;line-height:1.5}
.answer :deep(table){margin:5px 0;font-size:inherit;line-height:inherit}.answer :deep(th),.answer :deep(td){padding:4px 6px;line-height:1.5}
.answer :deep(th:first-child),.answer :deep(td:first-child){white-space:nowrap}
.answer :deep(blockquote){margin:4px 0;padding-left:8px}
footer{margin-top:8px;padding-top:6px;border-top:1px solid var(--el-border-color-lighter);color:var(--el-text-color-secondary);font-size:11px}
</style>
