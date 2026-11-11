<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { errorMessage, http } from '@/research/api/http'
import EChart from '@/research/components/chart/EChart.vue'
import SheetGrid, { type SheetRow } from '@/research/components/sheet/SheetGrid.vue'
import { API, fmtReward, fmtTime, modelOrder, runPath, type Checks } from './runs'

/**
 * 考点对照：判分明细（verifier/reward-details.json）里每个能比对的考点，以参考解那次的结果为标准，
 * 上面热力图一行一次运行、一列一个考点（绿=对、红=错、中间色=部分对，点格子进回放），下面按模型汇总每个考点的通过率。
 * 考点中文名登记在项目目录 check-labels.json。
 */
const props = defineProps<{ task: string; since: string }>()
const router = useRouter()
const data = ref<Checks | null>(null)
const error = ref('')
watch(() => props.task, async name => {
  data.value = null
  error.value = ''
  try { data.value = (await http.get<Checks>(`${API}/tasks/${encodeURIComponent(name)}/checks`)).data } catch (e) { error.value = errorMessage(e) }
}, { immediate: true })

const label = (k: string) => data.value?.labels[k] ?? k
const show = (v: unknown) => (v === true ? '是' : v === false ? '否' : v == null ? '没有' : String(v))
// 冒烟测试和起算时间之前的运行不看，和成绩口径一致
const runs = computed(() => (data.value?.runs ?? [])
  .filter(r => !(r.max_turns != null && r.max_turns < 20) && (r.started_at ?? '') >= props.since)
  .sort((a, b) => modelOrder(a.model) - modelOrder(b.model) || (a.started_at ?? '').localeCompare(b.started_at ?? '')))
const checks = computed(() => data.value?.checks ?? [])
const rowName = (r: (typeof runs.value)[number]) => `${r.model} · ${fmtTime(r.started_at)} · ${fmtReward(r.reward) || '—'}`

const option = computed(() => ({
  grid: { left: 230, right: 20, top: 10, bottom: 120 },
  tooltip: {
    formatter: (p: { data: [number, number, number | null] }) => {
      const [x, y] = p.data
      const r = runs.value[y]; const k = checks.value[x]
      if (!r || !k) return ''
      const raw = r.raw[k]; const ref = data.value?.reference[k]
      return `${label(k)}<br/>${r.model} ${fmtTime(r.started_at)}<br/>这次：${show(raw)}　参考解：${show(ref)}<br/>点击看回放`
    },
  },
  xAxis: { type: 'category', data: checks.value.map(label), axisLabel: { rotate: 40, interval: 0, fontSize: 11 }, splitArea: { show: true } },
  yAxis: { type: 'category', data: runs.value.map(rowName), inverse: true, axisLabel: { fontSize: 11 } },
  visualMap: { show: false, min: 0, max: 1, inRange: { color: ['#fca5a5', '#fde68a', '#86efac'] } },
  series: [{
    type: 'heatmap', cursor: 'pointer', itemStyle: { borderColor: '#fff', borderWidth: 1 },
    data: runs.value.flatMap((r, y) => checks.value.map((k, x) => [x, y, r.cells[k] ?? '-'])),
  }],
}))
function open(p: { data?: unknown }) {
  const [, y] = (p.data as [number, number]) ?? []
  const r = runs.value[y]
  if (r) router.push(runPath(props.task, r.job, r.trial))
}

// 按模型汇总：每个考点的平均得分率
const models = computed(() => [...new Set(runs.value.map(r => r.model))])
const columns = computed(() => ['考点', '参考解', ...models.value.map(m => `${m}（${runs.value.filter(r => r.model === m).length}次）`)])
const rows = computed<SheetRow[]>(() => checks.value.map(k => {
  const row: SheetRow = { 考点: label(k), 参考解: show(data.value?.reference[k]) }
  models.value.forEach((m, i) => {
    const xs = runs.value.filter(r => r.model === m).map(r => r.cells[k]).filter((v): v is number => v != null)
    row[columns.value[i + 2] ?? m] = xs.length ? `${Math.round((xs.reduce((a, b) => a + b, 0) / xs.length) * 100)}%` : ''
  })
  return row
}))
const tips = computed(() => ({
  考点: '判分明细里的字段；中文名登记在项目目录 check-labels.json',
  参考解: '参考解那次运行在这个考点上的结果，作为标准',
  ...Object.fromEntries(columns.value.slice(2).map(c => [c, '这个模型各次运行在该考点上和参考解一致的比例（计数类按对的条数比例）'])),
}))
const grid = ref<InstanceType<typeof SheetGrid> | null>(null)
</script>

<template>
  <div class="checks">
    <div v-if="error" class="status" role="status">加载失败：{{ error }}</div>
    <div v-else-if="!data" class="status">读取判分明细…</div>
    <div v-else-if="!checks.length" class="status">还没有参考解的判分明细，跑一次参考解（oracle）后才能逐考点对照</div>
    <template v-else>
      <h3>逐次运行<small>一行一次运行（模型 · 开始时间 · 得分），绿=和参考解一致，红=不一致，点格子看回放</small></h3>
      <EChart :option="option" :height="`${runs.length * 22 + 140}px`" @click="open" />
      <h3>按模型汇总</h3>
      <div class="bar"><button type="button" class="btn" @click="grid?.downloadXlsx(`${task}-考点.xlsx`, '考点')">下载 xlsx</button></div>
      <SheetGrid :key="columns.join()" ref="grid" :model-value="rows" :columns="columns" read-only :header-tips="tips" />
    </template>
  </div>
</template>

<style scoped>
.checks { max-width: 1400px; }
.status { padding: 12px 0; color: #737373; }
h3 { margin: 4px 0 6px; font-size: 14px; font-weight: 600; }
h3 small { margin-left: 8px; color: #a3a3a3; font-size: 12px; font-weight: 400; }
.bar { margin-bottom: 8px; }
.btn { padding: 3px 10px; border: 1px solid #d4d4d4; border-radius: 4px; background: #fff; color: #333; font: inherit; font-size: 13px; cursor: pointer; }
.btn:hover { border-color: #999; }
</style>
