<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRouter } from 'vue-router'

import EChart from '@/research/components/chart/EChart.vue'
import { PASS_LINE, colorOf, fmtReward, fmtTime, modelOrder, runPath, taskPath, validTrials, type TaskDetail } from './runs'

/**
 * 单题概览：这道题由哪几块组成（输入 → 仿真站 → 交付 → 判分，各块点进对应分页）、
 * 当前版本各模型每次运行的得分分布（点一个点进回放）、各版本的均分演进、判分规则原文。
 */
const props = defineProps<{ detail: TaskDetail }>()
const router = useRouter()
const d = computed(() => props.detail)

const minutes = (s: number | null) => (s ? `${Math.round(s / 60)} 分钟` : '')
const network = computed(() => {
  const l = d.value.limits
  if (l.network === 'allowlist') return l.allowed_hosts.some(h => h.includes('pypi')) ? '外网只放行 Python 软件源' : `外网只放行 ${l.allowed_hosts.join('、')}`
  if (l.network === 'no-network') return '不能上外网'
  return l.network ? `网络：${l.network}` : ''
})
const account = computed(() => d.value.credentials.match(/(?:账号|手机号|用户名)[：:]\s*(\S+)/)?.[1] ?? '')
const checkCount = computed(() => d.value.rubric.split('\n').filter(l => /^\s*-\s/.test(l)).length)

// 成绩分布：当前版本每次有效运行一个点，按模型分行
const models = computed(() => [...new Set(d.value.jobs.map(j => j.model))].sort((a, b) => modelOrder(a) - modelOrder(b) || a.localeCompare(b)))
interface Dot { value: [number, string]; symbolOffset: [number, number]; job: string; trial: string; started: string }
const dots = computed(() => {
  const by = new Map<string, Dot[]>()
  for (const j of d.value.jobs) {
    for (const t of validTrials(j)) {
      const list = by.get(j.model) ?? []
      list.push({ value: [t.reward as number, j.model], symbolOffset: [0, 0], job: j.job, trial: t.trial, started: t.started_at ?? '' })
      by.set(j.model, list)
    }
  }
  // 同分的点上下错开，避免叠成一个
  for (const list of by.values()) {
    const seen = new Map<string, number>()
    for (const p of list) {
      const k = p.value[0].toFixed(2)
      const n = seen.get(k) ?? 0
      seen.set(k, n + 1)
      p.symbolOffset = [0, (n % 2 ? -1 : 1) * Math.ceil(n / 2) * 7]
    }
  }
  return by
})
const scoreOption = computed(() => ({
  grid: { left: 120, right: 120, top: 22, bottom: 36 },
  tooltip: { formatter: (p: { seriesName: string; data: Dot }) => !p.data.job ? '' : `${p.seriesName}<br/>得分 ${fmtReward(p.data.value[0])}<br/>${fmtTime(p.data.started)}<br/>点击看回放` },
  xAxis: { type: 'value', min: 0, max: 1, name: '得分', nameLocation: 'middle', nameGap: 24, splitLine: { lineStyle: { color: '#f0f0f0' } } },
  yAxis: { type: 'category', data: models.value, inverse: true, axisTick: { show: false }, splitLine: { show: true, lineStyle: { color: '#f5f5f5' } } },
  series: [
    ...models.value.map(m => ({
      name: m, type: 'scatter', symbolSize: 11, itemStyle: { color: colorOf(m), opacity: 0.8 }, data: dots.value.get(m) ?? [], cursor: 'pointer',
      ...(m === models.value[0] ? { markLine: { silent: true, symbol: 'none', data: [{ xAxis: PASS_LINE }], lineStyle: { color: '#dc2626', type: 'dashed' },
        label: { formatter: `合格线 ${PASS_LINE}`, color: '#dc2626', position: 'start' } } } : {}),
    })),
    // 均分：竖短线，右侧写均分和次数
    {
      name: '均分', type: 'scatter', symbol: 'rect', symbolSize: [3, 30], silent: true, z: 1,
      data: models.value.filter(m => dots.value.get(m)?.length).map(m => {
        const list = dots.value.get(m) ?? []
        const mean = list.reduce((a, p) => a + p.value[0], 0) / list.length
        return { value: [mean, m], itemStyle: { color: colorOf(m) },
          label: { show: true, position: 'top', distance: 2, formatter: `均分 ${fmtReward(mean)}（${list.length}次）`, color: '#404040', fontSize: 12,
            backgroundColor: 'rgba(255,255,255,.85)' } }
      }),
    },
  ],
}))
function openDot(p: { data?: unknown }) {
  const dot = p.data as Dot | undefined
  if (dot?.job) router.push(runPath(d.value.name, dot.job, dot.trial))
}

// 版本演进：同一道题各版本的有效运行均分
const versionOption = computed(() => {
  const vs = d.value.versions.filter(v => v.version !== '工作副本')
  const ms = [...new Set(d.value.family_jobs.map(j => j.model))].sort((a, b) => modelOrder(a) - modelOrder(b))
  const series = ms.map(m => ({
    name: m, type: 'line', connectNulls: true, symbolSize: 7, itemStyle: { color: colorOf(m) },
    data: vs.map(v => {
      const xs = d.value.family_jobs.filter(j => j.task === v.name && j.model === m).flatMap(j => validTrials(j))
      return xs.length ? +(xs.reduce((a, t) => a + (t.reward as number), 0) / xs.length).toFixed(2) : null
    }),
  }))
  return {
    grid: { left: 40, right: 36, top: 34, bottom: 30 },
    legend: { top: 0 },
    tooltip: { trigger: 'axis', valueFormatter: (v: number | null) => (v == null ? '' : fmtReward(v)) },
    xAxis: { type: 'category', data: vs.map(v => v.version), axisTick: { alignWithLabel: true } },
    yAxis: { type: 'value', min: 0, max: 1, name: '均分', splitLine: { lineStyle: { color: '#f0f0f0' } } },
    series: series.map((s, i) => (i ? s : { ...s, markLine: { silent: true, symbol: 'none', data: [{ yAxis: PASS_LINE }], lineStyle: { color: '#dc2626', type: 'dashed' }, label: { formatter: `${PASS_LINE}` } } })),
  }
})
const versionNames = computed(() => d.value.versions.filter(v => v.version !== '工作副本').map(v => v.name))
function openVersion(p: { dataIndex: number }) {
  const name = versionNames.value[p.dataIndex]
  if (name && name !== d.value.name) router.push(taskPath(name))
}
</script>

<template>
  <div class="overview">
    <section class="flow" aria-label="题目构成">
      <RouterLink :to="taskPath(d.name, 'spec')" class="box">
        <h4>输入</h4>
        <p>题面 instruction.md</p>
        <p v-for="f in d.inputs" :key="f" class="file">{{ f }}</p>
      </RouterLink>
      <span class="arrow">→</span>
      <RouterLink :to="taskPath(d.name, 'site')" class="box site" :class="{ off: !d.has_site }">
        <h4>仿真站</h4>
        <template v-if="d.has_site">
          <p>仿造的目标网站，单独一个容器，agent 只能通过网页和接口访问</p>
          <p class="file">localhost:8080{{ d.site_entry }}</p>
          <p v-if="account" class="file">账号 {{ account }}</p>
          <p class="go">本机启动并操作 →</p>
        </template>
        <p v-else>这道题不用网站</p>
      </RouterLink>
      <span class="arrow">→</span>
      <RouterLink :to="taskPath(d.name, 'runs')" class="box">
        <h4>agent 交付</h4>
        <p v-for="a in d.artifacts" :key="a" class="file">{{ a }}</p>
        <p>{{ [minutes(d.limits.agent_timeout_sec) && `限时 ${minutes(d.limits.agent_timeout_sec)}`, network].filter(Boolean).join('，') }}</p>
      </RouterLink>
      <span class="arrow">→</span>
      <RouterLink :to="taskPath(d.name, 'checks')" class="box">
        <h4>判分</h4>
        <p>tests/checks.py 比对标准答案 expected.json</p>
        <p v-if="checkCount">{{ checkCount }} 项计分</p>
        <p class="go">各次运行逐考点对照 →</p>
      </RouterLink>
    </section>

    <section class="block">
      <h3>当前版本得分<small>每个点是一次有效运行，点击看回放；红虚线是甲方难度合格线</small></h3>
      <EChart v-if="models.length" :option="scoreOption" :height="`${models.length * 46 + 50}px`" @click="openDot" />
      <p v-else class="status">还没有测评记录</p>
    </section>

    <section v-if="versionNames.length > 1" class="block">
      <h3>版本演进<small>各版本有效运行的均分，点击某一版跳到那一版</small></h3>
      <EChart :option="versionOption" height="240px" @click="openVersion" />
    </section>

    <section v-if="d.rubric" class="block">
      <h3>判分规则<small>tests/checks.py 开头的说明</small></h3>
      <pre class="rubric">{{ d.rubric }}</pre>
    </section>
  </div>
</template>

<style scoped>
.flow { display: flex; align-items: stretch; gap: 6px; max-width: 1200px; }
.box { flex: 1 1 0; min-width: 0; padding: 8px 10px; border: 1px solid #e5e5e5; border-radius: 6px; background: #fff; color: inherit; text-decoration: none; }
.box:hover { border-color: var(--el-color-primary, #409eff); }
.box.site { border-color: #bfdbfe; background: #f8fbff; }
.box.off { border-style: dashed; background: #fafafa; }
.box h4 { margin: 0 0 4px; font-size: 13px; font-weight: 600; }
.box p { margin: 2px 0; color: #525252; font-size: 12px; line-height: 1.5; }
.box .file { font-family: ui-monospace, Menlo, monospace; color: #262626; word-break: break-all; }
.box .go { color: var(--el-color-primary, #409eff); }
.arrow { align-self: center; color: #c4c4c4; font-size: 16px; }
.block { max-width: 1200px; margin-top: 18px; }
.block h3 { margin: 0 0 6px; font-size: 14px; font-weight: 600; }
.block h3 small { margin-left: 8px; color: #a3a3a3; font-size: 12px; font-weight: 400; }
.status { color: #737373; }
.rubric { max-width: 1000px; margin: 0; padding: 8px 10px; border-radius: 4px; background: #fafafa; font: 12px/1.7 ui-monospace, Menlo, monospace; white-space: pre-wrap; }
@media (max-width: 900px) {
  .flow { flex-direction: column; }
  .arrow { transform: rotate(90deg); }
}
</style>
