<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, ref, watch } from 'vue'
import PaperDiscovery from '@/research/components/paper/PaperDiscovery.vue'
import { RouterLink, useRoute } from 'vue-router'
import { errorMessage, http } from '@/research/api/http'
import SheetGrid, { type SheetRow } from '@/research/components/sheet/SheetGrid.vue'
import type { PaperMeta } from '@/research/components/paper/PaperHead.vue'
import PaperWorkbench from '@/research/components/paper/PaperWorkbench.vue'
/** 单条文献只在 /ref/ 子路由加载，避免网页版主阅读页带上 PDF 阅读依赖。 */
const RefPaper = defineAsyncComponent(() => import('@/research/components/paper/RefPaper.vue'))
import { formatChineseCompactNumber } from '@/research/utils/numberFormat'

/** 论文库：站里所有能读的论文按合集（DeepSeek、Computer Use 榜单…）列成表，点论文进读论文工作台。
 * 地址：/paper-research/papers?c=<合集> 列表；/<论文 id> 读论文；/<论文 id>/ref/<序号> 读它的参考文献 PDF。
 * 登记在 backend/standard/data_platform/data/paper_library.json（榜单论文自动并入），接口 papers.py。 */
interface Paper {
  id: string; arxiv: string; topic?: string; board?: string
  has_pdf: boolean; has_html: boolean; title_zh: string; meta: PaperMeta | null
}
interface Collection { id: string; name: string; desc?: string; papers: Paper[] }
interface PaperDetail extends Paper { collection: Pick<Collection, 'id' | 'name'> }

const BASE = '/paper-research/papers'
const route = useRoute()
const data = ref<Collection[] | null>(null)
const current = ref<PaperDetail | null>(null)
const error = ref('')
const loading = ref(false)
let requestId = 0
watch(() => route.params.paper, async (paper) => {
  const id = ++requestId
  error.value = ''
  current.value = null
  loading.value = Boolean(paper)
  if (!paper) { data.value = []; return }
  data.value = []
  try {
    const detail = (await http.get<PaperDetail>(`${BASE}/${encodeURIComponent(String(paper))}`, { timeout: 30_000 })).data
    if (id === requestId) current.value = detail
  } catch (e) {
    if (id === requestId) error.value = errorMessage(e)
  } finally {
    // 旧请求结束时不能清除新论文的加载状态。
    if (id === requestId) loading.value = false
  }
}, { immediate: true })
const key = computed(() => String(route.params.paper ?? ''))
const sub = computed(() => String(route.params.sub ?? ''))
const refN = computed(() => Number(route.params.n ?? 0))
const all = computed(() => data.value?.flatMap(c => c.papers.map(p => ({ ...p, collection: c }))) ?? [])
const cur = computed(() => current.value)
const coll = computed(() => data.value?.find(c => c.id === route.query.c) ?? data.value?.[0])

const COLUMNS = ['论文', '中文标题', '方向', '首发', '发表于', '被引', '可读']
const TIPS: Record<string, string> = {
  论文: 'arXiv 上的原题，点开站内阅读',
  中文标题: '网页版翻译出的中文题目，还没转网页版的空着',
  方向: '论文的研究方向；榜单论文写所属榜单',
  首发: 'arXiv 首次提交日期',
  发表于: '正式发表的会议或期刊；空着表示只有 arXiv 预印本',
  被引: 'Semantic Scholar / OpenAlex 的被引次数',
  可读: '中英网页版：逐段中英对照；PDF：原文 PDF（译文做好后自动换成网页版）；处理中：PDF 还没下好',
}
const rows = computed<SheetRow[]>(() => (coll.value?.papers ?? []).map(p => ({
  论文: `[${p.meta?.title || p.id}](${BASE}/${p.id})`,
  中文标题: p.title_zh,
  方向: p.topic ?? '',
  首发: p.meta?.published ?? '',
  发表于: p.meta?.venue ? `${p.meta.venue.name}${p.meta.venue.workshop ? '（Workshop）' : ''}` : '',
  被引: p.meta?.metrics?.citations != null ? formatChineseCompactNumber(p.meta.metrics.citations) : '',
  可读: p.has_html ? '中英网页版' : p.has_pdf ? 'PDF' : '处理中',
})).sort((a, b) => (a.首发 ?? '').localeCompare(b.首发 ?? '')))
const grid = ref<InstanceType<typeof SheetGrid> | null>(null)
</script>

<template>
  <main class="papers" :class="{ fill: cur && !sub }">
    <p v-if="loading" class="status muted" role="status">正在加载论文…</p>
    <p v-else-if="error" class="status" role="alert">加载失败：{{ error }}</p>
    <template v-else-if="data">
      <template v-if="key">
        <template v-if="cur">
          <p v-if="sub === 'ref'" class="back"><RouterLink :to="`${BASE}/${cur.id}`">← 返回论文</RouterLink></p>
          <RefPaper v-if="sub === 'ref'" :paper="cur.id" :n="refN" />
          <p v-else-if="!cur.has_pdf" class="status muted">这篇论文尚无本地 PDF。</p>
          <PaperWorkbench v-else :key="cur.id" :paper="cur.id" :meta="cur.meta" :has-html="cur.has_html" :title="cur.meta?.title || cur.id" :ref-base="`${BASE}/${cur.id}`">
            <template #navigation><RouterLink :to="{ path: BASE, query: { c: cur.collection.id } }">← 论文库 · {{ cur.collection.name }}</RouterLink></template>
          </PaperWorkbench>
        </template>
      </template>
      <PaperDiscovery v-else />
    </template>
  </main>
</template>

<style scoped>
.papers { box-sizing: border-box; width: 100%; margin: 0; padding: 8px 16px; font-size: 14px; }
.papers:not(.fill) { height: 100%; min-height: 0; display: flex; flex-direction: column; overflow-y: auto; overflow-x: hidden; overscroll-behavior: contain; scrollbar-gutter: stable; }
.papers:not(.fill) > :deep(.discovery) { flex: 1 1 0; min-height: 0; }
.papers.fill { height: 100%; display: flex; flex-direction: column; }
.papers.fill > * { flex-shrink: 0; }
.papers.fill > :deep(.read) { flex: 1 1 0; min-height: 0; }
.status { color: #b91c1c; }
.status.muted { color: #6b7280; }
.back { margin: 0 0 8px; font-size: 13px; }
.back a { color: #2563eb; text-decoration: none; }
.back .tl { margin-left: 16px; }
.list { display: grid; grid-template-columns: 180px minmax(0, 1fr); gap: 24px; align-items: start; }
.side { display: grid; gap: 2px; position: sticky; top: 12px; }
.side a { display: flex; justify-content: space-between; padding: 4px 8px; border-radius: 4px; color: #1f2937; text-decoration: none; font-size: 14px; }
.side a small { color: #8a97a8; }
.side a:hover { background: #f1f5f9; }
.side a.on { background: #e8f0fe; color: #1d4ed8; }
.detail h2 { margin: 0; font-size: 20px; }
.detail h2 small { margin-left: 8px; font-size: 13px; font-weight: 400; color: #6b7280; }
.desc { margin: 6px 0 8px; color: #4b5563; font-size: 13px; line-height: 1.6; max-width: 900px; }
.bar { display: flex; gap: 12px; margin-bottom: 6px; }
.btn { padding: 3px 10px; border: 1px solid #d1d5db; border-radius: 4px; background: #fff; font-size: 13px; cursor: pointer; }
@media (max-width: 760px) {
  .list { grid-template-columns: minmax(0, 1fr); }
  .side { position: static; display: flex; flex-wrap: wrap; gap: 4px; }
}
</style>

