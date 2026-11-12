<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { errorMessage, http } from '@/research/api/http'

type Question = { id: string; number: number; question: string; answer: string; evidence: string[] }
type Group = { id: string; title: string; questions: string[] }
type Analysis = {
  template: { id: string; version: number; title: string; description: string; groups: Group[] }
  available: boolean
  analyzed_at: string
  basis: string[]
  questions: Question[]
}

const props = defineProps<{ paper: string }>()
const data = ref<Analysis | null>(null)
const error = ref('')
const loading = ref(true)
const answered = computed(() => data.value?.questions.filter(item => item.answer).length ?? 0)
const groups = computed(() => data.value?.template.groups.map(group => ({
  ...group,
  items: group.questions.map(id => data.value?.questions.find(item => item.id === id)).filter((item): item is Question => Boolean(item)),
})) ?? [])

async function load() {
  loading.value = true
  error.value = ''
  try {
    data.value = (await http.get<Analysis>(`/paper-research/papers/${props.paper}/analysis`)).data
  } catch (value) {
    error.value = errorMessage(value)
  } finally {
    loading.value = false
  }
}

onMounted(load)
watch(() => props.paper, load)
</script>

<template>
  <div class="ten-questions">
    <header v-if="data">
      <p class="intro">{{ data.template.description }}</p>
      <span v-if="data.available" class="status">{{ answered }} / 10</span>
      <span v-else class="status pending">尚未分析</span>
    </header>
    <p v-if="loading" class="message">正在读取论文分析…</p>
    <p v-else-if="error" class="message error">加载失败：{{ error }}</p>
    <template v-else-if="data">
      <section v-for="group in groups" :key="group.id" class="question-group">
        <h3>{{ group.title }}</h3>
        <article v-for="item in group.items" :key="item.id" class="question">
          <h4><span>{{ item.number }}</span>{{ item.question }}</h4>
          <p v-if="item.answer">{{ item.answer }}</p>
          <p v-else class="empty">这篇论文还没有填写此问。</p>
          <p v-if="item.evidence.length" class="evidence">依据：{{ item.evidence.join(' · ') }}</p>
        </article>
      </section>
      <footer v-if="data.basis.length">分析依据：{{ data.basis.join(' · ') }}</footer>
    </template>
  </div>
</template>

<style scoped>
.ten-questions{min-height:100%;box-sizing:border-box;padding:14px;color:var(--el-text-color-primary);background:var(--el-bg-color);font-size:13px;line-height:1.7}
header{display:flex;align-items:flex-start;gap:12px;margin-bottom:16px}.intro{flex:1;margin:0;color:var(--el-text-color-secondary)}.status{flex:none;color:#7c3aed;font-variant-numeric:tabular-nums}.status.pending{color:var(--el-text-color-secondary)}
.message{margin:0;color:var(--el-text-color-secondary)}.message.error{color:#b91c1c}.question-group+.question-group{margin-top:20px}
h3{margin:0 0 8px;font-size:12px;font-weight:600;letter-spacing:.08em;color:var(--el-text-color-secondary)}
.question{padding:10px 0;border-top:1px solid var(--el-border-color-lighter)}.question:first-of-type{border-top:0}.question h4{display:grid;grid-template-columns:22px minmax(0,1fr);gap:6px;margin:0 0 6px;font-size:13px;line-height:1.55}.question h4 span{display:grid;place-items:center;align-self:start;width:20px;height:20px;border-radius:50%;background:#f3e8ff;color:#7c3aed;font-size:11px;font-variant-numeric:tabular-nums}.question p{margin:0 0 0 28px}.empty{color:var(--el-text-color-placeholder)}.evidence{margin-top:5px!important;color:var(--el-text-color-secondary);font-size:12px}
footer{margin-top:18px;padding-top:12px;border-top:1px solid var(--el-border-color-lighter);color:var(--el-text-color-secondary);font-size:12px}
</style>
