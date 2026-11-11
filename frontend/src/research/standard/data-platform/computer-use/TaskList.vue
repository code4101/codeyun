<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { errorMessage, http } from '@/research/api/http'
import SheetGrid, { type SheetRow } from '@/research/components/sheet/SheetGrid.vue'
import { API, fmtReward, fmtTime, taskPath, validTrials, type Job, type TaskRow } from './runs'

/** 题目总表：按项目目录 tasks.json 把题包归到题，每道题一行显示当前版本的成绩；历史版本和停用的题收在下方折叠区。 */
const tasks = ref<TaskRow[]>([])
const jobs = ref<Job[]>([])
const error = ref('')
const loading = ref(true)
onMounted(async () => {
  try {
    const { data } = await http.get<{ tasks: TaskRow[]; jobs: Job[] }>(`${API}/tasks`)
    tasks.value = data.tasks
    jobs.value = data.jobs
  } catch (e) { error.value = errorMessage(e) }
  finally { loading.value = false }
})

// 只列难度验收要看的模型；参考解（oracle agent 跑题包自带的 solution）放最后，用来确认 oracle 没错（甲方红线）
const models = computed(() => ['qwen3.8-max', 'claude-opus-5-5', 'gpt-6-astra', '参考解'])
const latest = (name: string) => jobs.value.find(j => j.task === name)?.started_at ?? ''

// 一个题包在某模型上计入均分的得分：后端按统一规则标的 counted（每个模型最早 5 次有效运行）
function scores(name: string, m: string) {
  return jobs.value.filter(j => j.task === name && j.model === m).flatMap(validTrials).map(x => x.reward as number)
}
const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length
function scoreCells(name: string) {
  const row: SheetRow = {}
  for (const m of models.value) {
    const xs = scores(name, m)
    row[m] = xs.length ? `${fmtReward(mean(xs))}（${xs.length}次）` : ''
  }
  return row
}

const byRecent = (a: TaskRow, b: TaskRow) => latest(b.name).localeCompare(latest(a.name)) || a.name.localeCompare(b.name)

// 主表：每道题一行，成绩只看当前版本
const columns = computed(() => ['题目', '当前版本', '难度', ...models.value, '历史版本', '最近测评', '说明'])
// 按 tasks.json 的登记顺序（即出题先后）排，新题在后
const current = computed(() => tasks.value.filter(t => t.current && !t.retired).sort((a, b) => a.order - b.order || byRecent(a, b)))
const rows = computed<SheetRow[]>(() => current.value.map(t => ({
  题目: `[${t.family}](${taskPath(t.name)})`, 当前版本: t.version ? `${t.version}（${t.name}）` : t.name, 难度: `${t.screen.verdict}：${t.screen.reason}`, ...scoreCells(t.name),
  历史版本: String(tasks.value.filter(x => x.family === t.family && x.name !== t.name).length || ''),
  最近测评: fmtTime(latest(t.name)), 说明: t.description,
})))

// 折叠区：历史版本和停用的题
const oldColumns = computed(() => ['题目', '版本', '题包', ...models.value, '最近测评', '说明'])
const old = computed(() => tasks.value.filter(t => !t.current || t.retired)
  .sort((a, b) => a.order - b.order || byRecent(a, b)))
const oldRows = computed<SheetRow[]>(() => old.value.map(t => ({
  题目: t.family, 版本: t.version, 题包: `[${t.name}](${taskPath(t.name)})`, ...scoreCells(t.name),
  最近测评: fmtTime(latest(t.name)), 说明: t.retired || t.description,
})))

const VALID = '格子里是这一版上有效运行的平均分，括号里是次数（中途报错没出分、渠道返回空、冒烟测试、题包改版前的都不算）'
const tips = computed(() => Object.fromEntries([
  ['当前版本', '这道题现在在用的版本和题包；登记在项目目录的 tasks.json'],
  ['难度', '每出一版先初筛，第 1 次当 5 次均分的预估：先 qwen3.8-max 跑 1 次，超过 0.40 就太简单、直接加难；不超过再让 claude-opus-5-5、gpt-6-astra 并行各跑 1 次，都不超过 0.40 就太难；三个的第 1 次都达标才各补满 5 次，按甲方标准判。测评脚本 --screen 自动按这个流程跑'],
  ['历史版本', '这道题以前的版本数，见下方「历史版本」'],
  ['qwen3.8-max', '难度合格标准（甲方验收，按题判定）：qwen3.8-max 跑 5 次均分不超过 0.40，同时 claude-opus-5-5、gpt-6-astra 至少有一个跑 5 次均分超过 0.40。' + VALID],
  ['claude-opus-5-5', '前沿模型对照：它和 gpt-6-astra 至少有一个跑 5 次均分超过 0.40，题才算做得出来。' + VALID],
  ['gpt-6-astra', '前沿模型对照：它和 claude-opus-5-5 至少有一个跑 5 次均分超过 0.40，题才算做得出来。' + VALID],
  ['参考解', '出题时写好的标准做法，照着做一遍得的分。应该是 1.00，不到 1.00 说明题目本身有错，交付前要改'],
  ['最近测评', '最近一次测评开始的时间'],
]))
const grid = ref<InstanceType<typeof SheetGrid> | null>(null)
</script>

<template>
  <section class="task-list">
    <div v-if="error" class="status" role="status">加载失败：{{ error }}</div>
    <div v-else-if="loading" class="status" role="status">正在加载题目与测评记录…</div>
    <template v-else-if="tasks.length">
      <div class="bar">
        <span class="count">{{ current.length }} 道题</span>
        <button type="button" class="btn" @click="grid?.downloadXlsx('ComputerUse题目.xlsx', '题目')">下载 xlsx</button>
      </div>
      <SheetGrid :key="columns.join()" ref="grid" :model-value="rows" :columns="columns" read-only :link-columns="{ 题目: '' }" :header-tips="tips" />
      <details v-if="old.length" class="old">
        <summary>历史版本与停用的题（{{ old.length }}）</summary>
        <SheetGrid :key="oldColumns.join()" :model-value="oldRows" :columns="oldColumns" read-only :link-columns="{ 题包: '' }" :header-tips="tips" />
      </details>
    </template>
    <div v-else class="status" role="status">暂无题目数据，请检查项目题包及登记文件是否已导入。</div>
  </section>
</template>

<style scoped>
.task-list { margin-top: 12px; }
.status { padding: 24px 0; color: #525252; }
.bar { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }
.count { color: #737373; font-size: 13px; }
.btn { padding: 3px 10px; border: 1px solid #d4d4d4; border-radius: 4px; background: #fff; color: #333; font: inherit; font-size: 13px; cursor: pointer; }
.btn:hover { border-color: #999; }
.old { margin-top: 16px; }
.old summary { cursor: pointer; color: #525252; font-size: 13px; margin-bottom: 8px; }
</style>
