<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { errorMessage, http } from '@/research/api/http'
import PaperReader from './PaperReader.vue'
import PaperBadges from './PaperBadges.vue'
import type { PaperMetrics } from './paperBadges'
import { paperAppearance } from './paperAppearance'

/** 参考文献原文：论文里点引用在新标签打开到这里。上面是中文标题、出处和摘要译文，下面是下载到本地的 PDF（paper_refs.py）。 */
const props = defineProps<{ paper: string; n: number }>()
interface RefInfo { n: number; title?: string; title_zh?: string; authors?: string; year?: number; venue?: string; abstract_zh?: string; url?: string; arxiv?: string; pdf?: string; metrics?: PaperMetrics | null }

const info = ref<RefInfo | null>(null)
const error = ref('')
const zhTitle = computed(() => { const r = info.value; return (r?.title_zh || '').replace(/[（(]([^（）()]*)[）)]\s*$/, (m, en: string) => en.trim().toLowerCase() === (r?.title || '').trim().toLowerCase() ? '' : m).trim() })
const base = computed(() => `/paper-research/papers/${props.paper}`)

async function load() {
  error.value = ''; info.value = null
  try {
    const all = (await http.get<Record<string, RefInfo>>(`${base.value}/refs`, { timeout: 30_000 })).data
    info.value = Object.values(all).find(r => r.n === props.n) ?? null
    if (!info.value) { error.value = '没有这条参考文献'; return }
    document.title = zhTitle.value || info.value.title || document.title
  } catch (e) { error.value = errorMessage(e) }
}
watch(() => [props.paper, props.n], load, { immediate: true })
</script>

<template>
  <div class="ref">
    <p v-if="error" class="err">{{ error }}</p>
    <header v-if="info">
      <h1 :style="paperAppearance(info.metrics, info.venue, info.year).style" :title="paperAppearance(info.metrics, info.venue, info.year).title">[{{ info.n }}] {{ zhTitle || info.title }}</h1>
      <p v-if="info.title_zh" class="en">{{ info.title }}</p>
      <p class="src">
        {{ [info.authors, info.venue, info.year].filter(Boolean).join(' · ') }}
        <a v-if="info.url" :href="info.url" target="_blank" rel="noopener">{{ info.arxiv ? `arXiv ${info.arxiv}` : '出处' }}</a>
      </p>
      <PaperBadges :metrics="info.metrics" />
      <p v-if="info.abstract_zh" class="abs"><b>摘要</b>　{{ info.abstract_zh }}</p>
    </header>
    <PaperReader v-if="info?.pdf" :key="info.n" :paper="paper" :title="info.title || ''" :src="`${base}/refs/${info.n}.pdf`" />
    <p v-else-if="info && !info.pdf" class="none">这篇没有可下载的 PDF<template v-if="info.url">，请看<a :href="info.url" target="_blank" rel="noopener">出处</a></template>。</p>
  </div>
</template>

<style scoped>
.ref { display: flex; flex-direction: column; gap: 6px; }
h1 { margin: 0; font-size: 20px; line-height: 1.4; }
.en { margin: 0; color: #6b7280; }
.src { margin: 0; color: #6b7280; font-size: 13px; }
.src a { margin-left: 8px; color: #2563eb; }
.abs { margin: 4px 0 8px; max-width: 960px; font-size: 14px; line-height: 1.7; color: #374151; }
.err { color: #b91c1c; }
.none { color: #6b7280; }
.none a { color: #2563eb; }
</style>
