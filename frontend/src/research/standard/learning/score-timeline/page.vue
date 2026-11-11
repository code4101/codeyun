<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'

import { errorMessage, http } from '@/research/api/http'
import EChart from '@/research/components/chart/EChart.vue'
import SheetGrid, { type SheetRow } from '@/research/components/sheet/SheetGrid.vue'

/** 成绩时间轴：一个基准历年的成绩点（谁、哪天、多少分、出自哪篇论文），阶梯线是「当时最好成绩」。独立工具，论文页可挂链接过来（?bench=osworld&model=GPT-4）。 */
type Rec = { model: string; org?: string; source: string; track?: string; score: number; date: string; paper?: string; arxiv?: string; cite?: string; steps?: number; details?: string }
type Doc = { bench: string; name: string; fetched?: string; sources: Record<string, { name: string; url?: string }>; events: { date: string; label: string; paper?: string; url?: string }[]; baselines: { label: string; score: number; note?: string }[]; records: Rec[] }

const route = useRoute()
const benches = ref<{ bench: string; name: string; records: number }[]>([])
const doc = ref<Doc | null>(null)
const error = ref('')
const bench = computed(() => String(route.query.bench || benches.value[0]?.bench || ''))
const focus = computed(() => String(route.query.model || ''))
const sources = ref<string[]>([])

async function load() {
  error.value = ''
  try {
    if (!benches.value.length) benches.value = (await http.get('/paper-research/learning/scores')).data
    if (!bench.value) return
    doc.value = (await http.get(`/paper-research/learning/scores/${bench.value}`)).data
    sources.value = Object.keys(doc.value!.sources)
  } catch (e) {
    error.value = errorMessage(e)
  }
}
onMounted(load)
watch(bench, load)

const shown = computed(() => (doc.value?.records ?? []).filter(r => sources.value.includes(r.source)))
const COLORS: Record<string, string> = { verified: '#2563eb', self: '#ea7a17' }

/** 每个来源一条「当时最好成绩」阶梯线：只在刷新纪录时抬升。 */
function bestLine(recs: Rec[]) {
  const pts: [string, number][] = []
  let best = -1
  for (const r of [...recs].sort((a, b) => a.date.localeCompare(b.date))) {
    if (r.score > best) { best = r.score; pts.push([r.date, best]) }
  }
  if (pts.length) pts.push([doc.value?.fetched || pts[pts.length - 1]![0], best])
  return pts
}

const option = computed(() => {
  const d = doc.value
  if (!d) return {}
  const series: unknown[] = []
  sources.value.forEach((s, i) => {
    const recs = shown.value.filter(r => r.source === s)
    const name = d.sources[s]?.name ?? s
    series.push({
      name, type: 'scatter', color: COLORS[s],
      data: recs.map(r => {
        const hit = !!focus.value && r.model === focus.value
        return { value: [r.date, r.score], rec: r, symbolSize: hit ? 16 : 7, label: hit ? { show: true, formatter: r.model, position: 'right' } : undefined }
      }),
      markLine: i ? undefined : {
        symbol: 'none', silent: true,
        data: [
          ...d.baselines.map(b => ({ yAxis: b.score, label: { formatter: `${b.label} ${b.score}%`, position: 'insideEndTop' }, lineStyle: { color: '#16a34a', type: 'dashed' } })),
          ...d.events.map(e => ({ xAxis: e.date, label: { formatter: e.label.split('：')[0], position: 'insideEndTop', fontSize: 11 }, lineStyle: { color: '#888', type: 'dotted' } })),
        ],
      },
    })
    series.push({ name, type: 'line', step: 'end', symbol: 'none', color: COLORS[s], lineStyle: { width: 1.5, opacity: 0.7 }, data: bestLine(recs), tooltip: { show: false } })
  })
  return {
    grid: { left: 48, right: 24, top: 24, bottom: 56 },
    tooltip: {
      trigger: 'item',
      formatter: (p: { data: { rec?: Rec } }) => {
        const r = p.data?.rec
        if (!r) return ''
        return `<b>${r.model}</b>${r.org ? ` · ${r.org}` : ''}<br>${r.date}　<b>${r.score}%</b><br>${d.sources[r.source]?.name ?? r.source}${r.track ? ` · ${r.track}` : ''}${r.steps ? ` · 最多 ${r.steps} 步` : ''}${r.paper ? '<br>点击打开论文' : ''}`
      },
    },
    xAxis: { type: 'time', name: '日期', nameLocation: 'middle', nameGap: 30 },
    yAxis: { type: 'value', name: '成功率（%）', min: 0, max: 100 },
    dataZoom: [{ type: 'inside', xAxisIndex: 0 }, { type: 'slider', xAxisIndex: 0, height: 16, bottom: 4 }],
    series,
  }
})

function onClick(p: { data?: unknown }) {
  const r = (p.data as { rec?: Rec })?.rec
  if (r?.paper) window.open(r.paper, '_blank', 'noopener')
}

const columns = ['日期', '模型', '机构', '榜单', '观测方式', '成功率', '最多步数', '论文']
const tips = { 榜单: '官方复测：OSWorld-Verified 题集，官方统一跑分；自报：作者自己报告的成绩，含原版 OSWorld', 观测方式: '自报榜按智能体看到什么分（截图、无障碍树等）；官方复测榜按方法类型分', 成功率: '完成任务的比例（%）' }
const rows = computed<SheetRow[]>(() => [...shown.value].sort((a, b) => b.date.localeCompare(a.date) || b.score - a.score).map(r => ({
  日期: r.date, 模型: r.model, 机构: r.org || '', 榜单: doc.value?.sources[r.source]?.name ?? r.source, 观测方式: r.track || '',
  成功率: `${r.score}`, 最多步数: r.steps ? `${r.steps}` : '', 论文: r.paper || '',
})))
const grid = ref<InstanceType<typeof SheetGrid> | null>(null)
const download = () => void grid.value?.downloadXlsx(`${doc.value?.name}_成绩时间轴.xlsx`, '成绩')
</script>

<template>
  <div class="page">
    <header class="head">
      <h1>{{ doc?.name || '' }} 成绩时间轴</h1>
      <nav v-if="benches.length > 1" class="benches">
        <RouterLink v-for="b in benches" :key="b.bench" :to="{ query: { bench: b.bench } }" :class="{ on: b.bench === bench }">{{ b.name }}</RouterLink>
      </nav>
      <label v-for="(s, key) in doc?.sources" :key="key" class="src">
        <input v-model="sources" type="checkbox" :value="key" /> <i :style="{ background: COLORS[key] }" />{{ s.name }}
        {{ doc!.records.filter(r => r.source === key).length }} 条
      </label>
      <span v-if="doc?.fetched" class="muted">数据取自 <a :href="Object.values(doc.sources)[0]?.url" target="_blank">官网</a>，{{ doc.fetched }} 更新</span>
    </header>
    <p v-if="error" class="error">{{ error }}</p>
    <template v-if="doc">
      <EChart :option="option" height="440px" @click="onClick" />
      <div class="bar">
        <h2>全部成绩</h2>
        <button type="button" @click="download">下载 xlsx</button>
      </div>
      <SheetGrid ref="grid" :key="sources.join()" :model-value="rows" :columns="columns" :header-tips="tips" :link-columns="{ 论文: '打开' }" :bar-columns="['成功率']" read-only />
    </template>
  </div>
</template>

<style scoped>
.page { padding: 12px 16px; width: 100%; box-sizing: border-box; max-width: 1600px; margin: 0; }
.head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 16px; margin-bottom: 8px; }
.head h1 { font-size: 20px; margin: 0; }
.benches { display: flex; gap: 8px; }
.benches .on { font-weight: 600; }
.src { display: inline-flex; align-items: center; gap: 4px; font-size: 13px; cursor: pointer; }
.src i { display: inline-block; width: 10px; height: 10px; border-radius: 50%; }
.muted { color: var(--el-text-color-secondary, #888); font-size: 12px; }
.error { color: #c00; }
.bar { display: flex; align-items: center; gap: 12px; margin: 12px 0 6px; }
.bar h2 { font-size: 15px; margin: 0; }
</style>
