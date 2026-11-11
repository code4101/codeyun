<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { errorMessage, http } from '@/research/api/http'
import SheetGrid, { type SheetRow } from '@/research/components/sheet/SheetGrid.vue'
import type { PaperMeta } from '@/research/components/paper/PaperHead.vue'
import PaperWorkbench from '@/research/components/paper/PaperWorkbench.vue'
import RefPaper from '@/research/components/paper/RefPaper.vue'
import { formatChineseCompactNumber } from '@/research/utils/numberFormat'

/** 论文库：站里所有能读的论文按合集（DeepSeek、Computer Use 榜单…）列成表，点论文进读论文工作台。
 * 地址：/paper-research/papers?c=<合集> 列表；/<论文 id> 读论文；/<论文 id>/ref/<序号> 读它的参考文献 PDF。
 * 登记在 backend/standard/data_platform/data/paper_library.json（榜单论文自动并入），接口 papers.py。 */
interface Paper {
  id: string; arxiv: string; topic?: string; board?: string
  has_pdf: boolean; has_html: boolean; title_zh: string; meta: PaperMeta | null
}
interface Collection { id: string; name: string; desc?: string; papers: Paper[] }

const BASE = '/paper-research/papers'
const route = useRoute()
const data = ref<Collection[] | null>(null)
const error = ref('')
onMounted(async () => {
  try { data.value = (await http.get<{ collections: Collection[] }>(BASE)).data.collections } catch (e) { error.value = errorMessage(e) }
})
const key = computed(() => String(route.params.paper ?? ''))
const sub = computed(() => String(route.params.sub ?? ''))
const refN = computed(() => Number(route.params.n ?? 0))
const all = computed(() => data.value?.flatMap(c => c.papers.map(p => ({ ...p, collection: c }))) ?? [])
const cur = computed(() => all.value.find(p => p.id === key.value))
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
    <p v-if="error" class="status">加载失败：{{ error }}</p>
    <template v-else-if="data">
      <template v-if="key">
        <p v-if="!cur" class="status">没有这篇论文</p>
        <template v-else>
          <p class="back">
            <RouterLink v-if="sub === 'ref'" :to="`${BASE}/${cur.id}`">← 返回论文</RouterLink>
            <RouterLink v-else :to="{ path: BASE, query: { c: cur.collection.id } }">← 论文库 · {{ cur.collection.name }}</RouterLink>
          </p>
          <RefPaper v-if="sub === 'ref'" :paper="cur.id" :n="refN" />
          <p v-else-if="!cur.has_pdf" class="status muted">这篇论文尚无本地 PDF。</p>
          <PaperWorkbench v-else :key="cur.id" :paper="cur.id" :meta="cur.meta" :has-html="cur.has_html" :title="cur.meta?.title || cur.id" :ref-base="`${BASE}/${cur.id}`" />
        </template>
      </template>
      <div v-else class="list">
        <nav class="side">
          <RouterLink v-for="c in data" :key="c.id" :to="{ path: BASE, query: { c: c.id } }" :class="{ on: c.id === coll?.id }">
            {{ c.name }}<small>{{ c.papers.length }}</small>
          </RouterLink>
        </nav>
        <section v-if="coll" class="detail">
          <h2>{{ coll.name }}<small>{{ coll.papers.length }} 篇</small></h2>
          <p v-if="coll.desc" class="desc">{{ coll.desc }}</p>
          <div class="bar"><button type="button" class="btn" @click="grid?.downloadXlsx(`论文库-${coll.name}.xlsx`, coll.name.slice(0, 30))">下载 xlsx</button></div>
          <SheetGrid ref="grid" :key="coll.id" :model-value="rows" :columns="COLUMNS" :header-tips="TIPS" :link-columns="{ 论文: '' }" read-only :min-rows="0" />
        </section>
      </div>
    </template>
  </main>
</template>

<style scoped>
.papers { box-sizing: border-box; width: 100%; margin: 0; padding: 8px 16px; font-size: 14px; }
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
