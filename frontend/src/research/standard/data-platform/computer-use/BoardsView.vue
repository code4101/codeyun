<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { errorMessage, http } from '@/research/api/http'
import SheetGrid, { type SheetRow } from '@/research/components/sheet/SheetGrid.vue'
import type { PaperMeta } from '@/research/components/paper/PaperHead.vue'
import PaperBadges from '@/research/components/paper/PaperBadges.vue'
import PaperWorkbench from '@/research/components/paper/PaperWorkbench.vue'
import RefPaper from '@/research/components/paper/RefPaper.vue'
import BenchTasks from './BenchTasks.vue'
import OrgText, { type Org } from './OrgText.vue'

/** 榜单：Computer Use / Browser Use 相关公开榜单的中文版。地址 /paper-research/computer-use/boards/<榜 id>，左侧按桌面、网页、手机、界面定位分组，
 * 右侧榜单说明 + 全部公开题目（BenchTasks，重点）+ 默认收起的排名表（照官方列翻成中文）。/<榜 id>/paper 右侧改为读论文工作台（PaperWorkbench，同论文库），/<榜 id>/ref/<序号> 读参考文献 PDF。数据见 computer_use_boards.py。 */
interface Board {
  id: string; name: string; group: string; url: string; paper?: string; maker?: string
  desc?: string; tasks?: string; env?: string; scoring?: string; status?: string; notes?: string
  as_of?: string; updated?: string; columns: string[]; rows: SheetRow[]; flow?: string; bench?: string; has_paper?: boolean; scores?: string | null; has_paper_html?: boolean
  paper_meta?: PaperMeta | null
}
interface Boards { groups: Record<string, string>; boards: Board[]; orgs?: Org[] }
const props = defineProps<{ board: string; sub?: string; item?: string }>()
const BASE = '/paper-research/computer-use/boards'

const router = useRouter()
const data = ref<Boards | null>(null)
const error = ref('')
onMounted(async () => {
  try { data.value = (await http.get<Boards>('/paper-research/computer-use/leaderboards')).data } catch (e) { error.value = errorMessage(e) }
})
const groups = computed(() => Object.entries(data.value?.groups ?? {})
  .map(([key, name]) => ({ key, name, boards: data.value!.boards.filter(b => b.group === key) }))
  .filter(g => g.boards.length))
const sel = computed(() => data.value?.boards.find(b => b.id === props.board) ?? data.value?.boards[0])
// 官方排名显示在行号位置，不另占一列
const columns = computed(() => sel.value?.columns.filter(c => c !== '排名') ?? [])
const rankOf = (r: number) => String(sel.value?.rows[r]?.['排名'] ?? r + 1)
const grid = ref<InstanceType<typeof SheetGrid> | null>(null)
const reading = computed(() => (props.sub === 'paper' || (props.sub === 'ref' && !!props.item)) && !!sel.value?.has_paper)
const KV = [['desc', '测啥'], ['tasks', '题量'], ['env', '环境'], ['flow', '流程'], ['scoring', '判分'], ['status', '现状'], ['notes', '备注']] as const
</script>

<template>
  <div v-if="error" class="status" role="status">加载失败：{{ error }}</div>
  <div v-else-if="data && sel" class="boards" :class="{ reading, fill: reading && sub === 'paper' }">
    <aside v-show="!reading" class="side">
      <section v-for="g in groups" :key="g.key">
        <h4>{{ g.name }}</h4>
        <RouterLink v-for="b in g.boards" :key="b.id" :to="`${BASE}/${b.id}`" :class="{ on: b.id === sel.id }">{{ b.name }}</RouterLink>
      </section>
    </aside>
    <select class="pick" :value="sel.id" aria-label="选择榜单" @change="router.push(`${BASE}/${($event.target as HTMLSelectElement).value}`)">
      <optgroup v-for="g in groups" :key="g.key" :label="g.name">
        <option v-for="b in g.boards" :key="b.id" :value="b.id">{{ b.name }}</option>
      </optgroup>
    </select>
    <section class="detail">
      <template v-if="!reading">
      <h2>{{ sel.name }}<small v-if="sel.maker"><OrgText :text="sel.maker" :orgs="data.orgs" /></small></h2>
      <p class="links">
        <a :href="sel.url" target="_blank" rel="noopener">官方榜单</a>
        <RouterLink v-if="sel.has_paper" :to="`${BASE}/${sel.id}/paper`">论文</RouterLink>
        <RouterLink v-if="sel.scores" :to="{ path: '/paper-research/learning/score-timeline', query: { bench: sel.scores } }">成绩时间轴</RouterLink>
        <a v-if="sel.paper" :href="sel.paper" target="_blank" rel="noopener">{{ /arxiv\.org/.test(sel.paper) ? 'arXiv 原页' : '论文 / 仓库' }}</a>
        <a v-if="sel.paper_meta?.venue" class="date venue" :href="sel.paper_meta.venue.url" target="_blank" rel="noopener" title="论文正式发表位置">发表于 {{ sel.paper_meta.venue.name }}<template v-if="sel.paper_meta.venue.workshop">（Workshop）</template></a>
        <PaperBadges v-if="sel.paper_meta?.metrics" :metrics="sel.paper_meta.metrics" :venue="sel.paper_meta.venue" small />
        <span v-if="sel.paper_meta" class="date paper" title="arXiv 论文日期；站内阅读的是最新版">论文 {{ sel.paper_meta.published }} 首发<template v-if="sel.paper_meta.version > 1">，v{{ sel.paper_meta.version }} 更新于 {{ sel.paper_meta.updated }}</template></span>
        <span v-if="sel.as_of" class="date board" title="榜单数据的抓取时间，与论文无关">榜单 {{ sel.as_of }} 抓取<template v-if="sel.updated">，最新成绩 {{ sel.updated }}</template></span>
      </p>
      </template>
      <p v-else-if="sub === 'ref'" class="back"><RouterLink :to="`${BASE}/${sel.id}/paper`">← 返回论文</RouterLink></p>
      <p v-else class="back"><RouterLink :to="`${BASE}/${sel.id}`">← {{ sel.name }} 榜单与题目</RouterLink><RouterLink v-if="sel.scores" class="tl" :to="{ path: '/paper-research/learning/score-timeline', query: { bench: sel.scores } }">成绩时间轴</RouterLink></p>
      <RefPaper v-if="reading && sub === 'ref'" :paper="sel.bench || sel.id" :n="Number(item)" />
      <PaperWorkbench v-else-if="reading" :key="sel.id" :paper="sel.bench || sel.id" :meta="sel.paper_meta" :has-html="!!sel.has_paper_html" :title="sel.name" :ref-base="`${BASE}/${sel.id}`" />
      <template v-else>
      <dl class="kv">
        <template v-for="[k, label] in KV" :key="k"><template v-if="sel[k]"><dt>{{ label }}</dt><dd>{{ sel[k] }}</dd></template></template>
      </dl>
      <BenchTasks :bench="sel.bench || sel.id" :href="`${BASE}/${sel.id}`" />
      <details :key="sel.id" class="rank">
        <summary><h3>排名<small>{{ sel.rows.length }} 条</small></h3></summary>
        <div class="bar"><button type="button" class="btn" @click="grid?.downloadXlsx(`${sel.name}.xlsx`, sel.name.slice(0, 30))">下载 xlsx</button></div>
        <SheetGrid ref="grid" :model-value="sel.rows" :columns="columns" :row-label="rankOf" read-only :min-rows="0" />
      </details>
      </template>
    </section>
  </div>
</template>

<style scoped>
.boards { display: grid; grid-template-columns: 200px minmax(0, 1100px); gap: 24px; margin-top: 12px; align-items: start; }
.boards.reading { grid-template-columns: minmax(0, 1fr); }
.detail { container: detail / inline-size; }
.boards.fill { display: flex; flex-direction: column; align-items: stretch; flex: 1 1 0; min-height: 0; }
.boards.fill > .detail { display: flex; flex-direction: column; flex: 1; min-height: 0; }
.side { display: grid; gap: 12px; position: sticky; top: 12px; }
.side h4 { margin: 0 0 4px; font-size: 12px; color: #8a97a8; font-weight: 500; }
.side a { display: block; padding: 4px 8px; border-radius: 4px; color: #1f2937; text-decoration: none; font-size: 14px; }
.side a:hover { background: #f1f5f9; }
.side a.on { background: #e8f0fe; color: #1d4ed8; }
.detail h2 { margin: 0; font-size: 20px; }
.detail h2 small { margin-left: 10px; font-size: 13px; font-weight: 400; color: #6b7280; }
.links { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 6px 0 10px; font-size: 13px; color: #6b7280; }
.links a { color: #2563eb; }
.back { margin: 0 0 8px; font-size: 13px; }
.back a { color: #2563eb; text-decoration: none; }
.back .tl { margin-left: 16px; }
.date { padding: 0 7px; border-radius: 4px; line-height: 20px; }
.date.paper { background: #fef3c7; color: #92400e; }
.links a.date.venue { background: #ffedd5; color: #9a3412; text-decoration: none; }
.date.board { background: #f3f4f6; color: #4b5563; }
.kv { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 6px 12px; margin: 0 0 14px; font-size: 14px; line-height: 1.55; }
.kv dt { color: #6b7280; }
.kv dd { margin: 0; }
.rank summary { display: flex; align-items: center; cursor: pointer; list-style: none; margin-bottom: 6px; }
.rank summary::-webkit-details-marker { display: none; }
.rank summary::before { content: '▸'; margin-right: 6px; color: #8a97a8; }
.rank[open] summary::before { content: '▾'; }
.rank h3 { margin: 0; font-size: 15px; }
.rank h3 small { margin-left: 6px; font-weight: 400; color: #8a97a8; font-size: 12px; }
.bar { display: flex; align-items: center; gap: 12px; margin-bottom: 6px; }
.btn { padding: 3px 10px; border: 1px solid #d1d5db; border-radius: 4px; background: #fff; font-size: 13px; cursor: pointer; }
.status { margin-top: 12px; color: #b91c1c; }
.pick { display: none; }
@media (max-width: 760px) {
  .boards { grid-template-columns: minmax(0, 1fr); }
  .side { display: none; }
  .pick { display: block; width: 100%; padding: 6px 8px; border: 1px solid #d1d5db; border-radius: 4px; background: #fff; font-size: 15px; }
}
</style>
