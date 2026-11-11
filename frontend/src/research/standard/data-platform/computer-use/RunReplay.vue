<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'

import { errorMessage, http } from '@/research/api/http'
import SheetGrid, { type SheetRow } from '@/research/components/sheet/SheetGrid.vue'
import { formatChineseCompactNumber } from '@/research/utils/numberFormat'
import CastPlayer from './CastPlayer.vue'
import FilePreview from './FilePreview.vue'
import ImageGallery from './ImageGallery.vue'
import { API, fmtDuration, fmtReward, fmtTime, runPath, taskPath, type FileView, type Run } from './runs'

/**
 * 单次运行回放：左边是终端录屏（agent 在容器 tmux 里的全部操作），右边是逐步轨迹（模型的分析与计划、敲的命令、看到的终端输出），
 * 录屏播到哪一步右边就高亮哪一步，点步骤跳到录屏对应位置；另有判分明细、交付文件、Harbor 日志和发给模型的提示词。
 */
const props = defineProps<{ task: string; job: string; trial: string }>()
const route = useRoute()
const TABS = [
  { key: '', name: '过程' },
  { key: 'site', name: '网站访问' },
  { key: 'verify', name: '判分' },
  { key: 'files', name: '交付文件' },
  { key: 'log', name: '日志' },
  { key: 'prompt', name: '提示词' },
] as const
const tab = computed(() => String(route.query.tab ?? ''))
const tabTo = (key: string) => ({ path: runPath(props.task, props.job, props.trial), query: key ? { tab: key } : {} })

const run = ref<Run | null>(null)
const cast = ref('')
const error = ref('')
watch(() => [props.job, props.trial], async () => {
  run.value = null
  cast.value = ''
  error.value = ''
  try {
    const base = `${API}/runs/${encodeURIComponent(props.job)}/${encodeURIComponent(props.trial)}`
    run.value = (await http.get<Run>(base)).data
    if (run.value.summary.has_cast) cast.value = (await http.get<string>(`${base}/cast`, { responseType: 'text', transformResponse: x => x })).data
  } catch (e) { error.value = errorMessage(e) }
}, { immediate: true })

const start = computed(() => run.value?.cast_start ?? run.value?.steps[0]?.time ?? 0)
const markers = computed(() => (run.value?.steps ?? []).map(s => ({ time: (s.time ?? start.value) - start.value, label: `步骤 ${s.id}` })))
const offset = (t: number | null) => {
  if (t == null) return ''
  const s = Math.max(0, Math.round(t - start.value))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

// 录屏和步骤联动
const player = ref<InstanceType<typeof CastPlayer> | null>(null)
const listEl = ref<HTMLElement>()
const current = ref(-1)
const open = ref<Set<number>>(new Set())
function onMarker(i: number) {
  current.value = i
  nextTick(() => {
    const box = listEl.value
    const item = box?.querySelector<HTMLElement>(`[data-step="${i}"]`)
    if (box && item) box.scrollTo({ top: item.offsetTop - box.offsetTop - 8, behavior: 'smooth' })
  })
}
function toggle(i: number) {
  const s = new Set(open.value)
  if (s.has(i)) s.delete(i)
  else s.add(i)
  open.value = s
}
const lines = (text: string) => text.split('\n').length

// 网站访问：从每步命令里认出调了仿真站哪些接口（接口表取自题包 app.py），按首次出现排
const siteRows = computed<SheetRow[]>(() => {
  const by = new Map<string, { first: number; steps: number[] }>()
  for (const s of run.value?.steps ?? []) {
    for (const r of s.sites) {
      const x = by.get(r) ?? { first: s.id, steps: [] }
      x.steps.push(s.id)
      by.set(r, x)
    }
  }
  return [...by.entries()].map(([r, x]) => ({ 接口: r, 首次步骤: `#${x.first}`, 用到的步骤: x.steps.map(i => `#${i}`).join(' ') }))
})
const SITE_TIPS = {
  接口: '仿真站 app.py 里登记的接口路径；从模型敲的命令里按字面认出，拼接出来的地址认不出',
  首次步骤: '第一次在命令里用到这个接口的步骤',
}
const siteSteps = computed(() => (run.value?.steps ?? []).filter(s => s.sites.length).length)

const details = computed(() => { const d = run.value?.reward_details; return d == null ? '' : JSON.stringify(d, null, 2) })

// 交付文件
const fileName = ref('')
const fileView = ref<FileView | null>(null)
const base = () => `${API}/runs/${encodeURIComponent(props.job)}/${encodeURIComponent(props.trial)}`
async function openFile(path: string) {
  fileName.value = path
  fileView.value = null
  try { fileView.value = (await http.get<FileView>(`${base()}/view`, { params: { path } })).data } catch (e) { fileView.value = { kind: 'text', text: `读取失败：${errorMessage(e)}` } }
}
async function downloadFile(path: string) {
  try {
    const res = await http.get<Blob>(`${base()}/file`, { params: { path }, responseType: 'blob' })
    const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(res.data), download: path.split('/').pop() })
    a.click()
    URL.revokeObjectURL(a.href)
  } catch (e) { window.alert(`下载失败：${errorMessage(e)}`) }
}
watch(() => run.value?.files, files => { const first = files?.[0]; if (first && !fileName.value) openFile(first.path) })
</script>

<template>
  <section class="replay">
    <div v-if="error" class="status" role="status">加载失败：{{ error }}</div>
    <template v-else-if="run">
      <header class="head">
        <RouterLink :to="taskPath(task)" class="back">{{ task }}</RouterLink>
        <span class="sep">/</span>
        <b>{{ trial.split('__').pop() }}</b>
        <span class="model">{{ run.model }}</span>
        <span class="kv"><i>得分</i><b :class="{ zero: run.summary.reward === 0 }">{{ fmtReward(run.summary.reward) || '—' }}</b></span>
        <span class="kv"><i>开始</i>{{ fmtTime(run.summary.started_at) }}</span>
        <span class="kv"><i>用时</i>{{ fmtDuration(run.summary.agent_seconds) }}</span>
        <span class="kv"><i>步数</i>{{ run.steps.length }}</span>
        <span v-if="run.summary.input_tokens" class="kv"><i>token</i>{{ formatChineseCompactNumber(run.summary.input_tokens) }} 入 / {{ formatChineseCompactNumber(run.summary.output_tokens) }} 出</span>
        <span v-if="run.exception" class="err" :title="run.exception.exception_message">{{ run.exception.exception_type }}</span>
      </header>
      <nav class="tabs">
        <RouterLink v-for="t in TABS" :key="t.key" :to="tabTo(t.key)" :class="{ on: tab === t.key }">{{ t.name }}</RouterLink>
      </nav>

      <div v-if="tab === ''" class="process" :class="{ 'no-cast': !cast }">
        <div v-if="cast" class="video"><CastPlayer ref="player" :cast="cast" :markers="markers" @marker="onMarker" /></div>
        <ol ref="listEl" class="steps">
          <li v-for="(s, i) in run.steps" :key="s.id" :data-step="i" :class="{ on: i === current }">
            <div class="step-head" :title="cast ? '跳到录屏里这一步' : ''" @click="player?.seekMarker(i)">
              <b>#{{ s.id }}</b><span class="t">{{ offset(s.time) }}</span>
              <span v-if="s.completion_tokens" class="tok">{{ formatChineseCompactNumber(s.completion_tokens) }} 出</span>
            </div>
            <p v-if="s.message" class="msg">{{ s.message }}</p>
            <div v-if="s.sites.length" class="sites" title="这一步命令里调到的仿真站接口"><span v-for="r in s.sites" :key="r">{{ r }}</span></div>
            <template v-for="(c, k) in s.commands" :key="k">
              <pre v-if="c.keys" class="cmd">{{ c.keys.replace(/\n$/, '') }}</pre>
              <span v-else-if="c.tool" class="tool">{{ c.tool === 'mark_task_complete' ? '标记完成' : c.tool }}</span>
            </template>
            <template v-if="s.observation">
              <button type="button" class="obs-toggle" @click="toggle(i)">{{ open.has(i) ? '收起' : '终端输出' }} {{ lines(s.observation) }} 行</button>
              <pre v-if="open.has(i)" class="obs">{{ s.observation }}</pre>
            </template>
          </li>
        </ol>
      </div>

      <div v-else-if="tab === 'site'">
        <p v-if="!siteRows.length" class="status">命令里没认出仿真站接口（这题没有仿真站，或地址是拼接出来的）</p>
        <template v-else>
          <p class="hint">{{ siteRows.length }} 个接口，分布在 {{ siteSteps }} 步里；在「过程」里每步下方也标出了调到的接口</p>
          <SheetGrid :model-value="siteRows" :columns="['接口', '首次步骤', '用到的步骤']" read-only :header-tips="SITE_TIPS" />
        </template>
      </div>

      <div v-else-if="tab === 'verify'" class="mono-blocks">
        <h3>判分明细</h3>
        <pre v-if="details">{{ details }}</pre>
        <p v-else class="status">这次运行没有判分明细</p>
        <h3>判分输出</h3>
        <pre v-if="run.test_stdout">{{ run.test_stdout }}</pre>
        <p v-else class="status">没有判分输出（多半中途报错没跑到判分）</p>
      </div>

      <div v-else-if="tab === 'files'">
        <p v-if="!run.files.length" class="status">没有交付文件</p>
        <div v-else class="files">
          <span v-for="f in run.files" :key="f.path" class="file" :class="{ on: f.path === fileName }">
            <button type="button" @click="openFile(f.path)">{{ f.path.replace(/^artifacts\//, '') }}<small v-if="f.count">{{ f.count }} 张图</small></button>
            <button v-if="!f.count" type="button" class="dl" title="下载原文件" @click="downloadFile(f.path)">↓</button>
          </span>
        </div>
        <ImageGallery v-if="fileView?.kind === 'images'" :base="base()" :items="fileView.items" :total="fileView.total" />
        <FilePreview v-else-if="fileView" :view="fileView" :name="fileName.split('/').pop() || ''" />
      </div>

      <div v-else-if="tab === 'log'" class="mono-blocks">
        <template v-if="run.exception">
          <h3>异常</h3>
          <pre>{{ run.exception.exception_traceback || run.exception.exception_message }}</pre>
        </template>
        <h3>Harbor 运行日志</h3>
        <pre>{{ run.trial_log || '（空）' }}</pre>
      </div>

      <div v-else class="mono-blocks">
        <pre>{{ run.prompt }}</pre>
      </div>
    </template>
  </section>
</template>

<style scoped>
.replay { margin-top: 10px; }
.status { padding: 12px 0; color: #737373; }
.head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 12px; font-size: 13px; }
.head .back { color: #525252; text-decoration: none; }
.head .back:hover { color: var(--el-color-primary, #409eff); }
.head .sep { margin: 0 -6px; color: #c4c4c4; }
.head > b { font-size: 15px; }
.model { color: #525252; }
.kv i { margin-right: 4px; color: #a3a3a3; font-style: normal; }
.kv b.zero { color: #dc2626; }
.err { padding: 0 6px; border-radius: 3px; background: #fef2f2; color: #b91c1c; }
.tabs { display: flex; gap: 2px; margin: 8px 0 10px; }
.tabs a { padding: 3px 10px; border-radius: 4px; color: #737373; text-decoration: none; font-size: 13px; }
.tabs a:hover { color: #111; }
.tabs a.on { background: #f0f0f0; color: #111; }

.process { display: grid; grid-template-columns: minmax(0, 3fr) minmax(360px, 2fr); gap: 14px; align-items: start; }
.process.no-cast { grid-template-columns: minmax(0, 900px); }
.video { position: sticky; top: 8px; min-width: 0; }
.steps { max-height: calc(100vh - 150px); overflow-y: auto; margin: 0; padding: 0 4px 0 0; list-style: none; }
.process.no-cast .steps { max-height: none; }
.steps li { padding: 8px 10px; border-left: 3px solid transparent; border-bottom: 1px solid #f0f0f0; }
.steps li.on { border-left-color: var(--el-color-primary, #409eff); background: #f5f9ff; }
.step-head { display: flex; align-items: baseline; gap: 8px; font-size: 12px; cursor: pointer; }
.step-head .t { color: #737373; font-variant-numeric: tabular-nums; }
.step-head .tok { margin-left: auto; color: #a3a3a3; }
.msg { margin: 4px 0; color: #262626; font-size: 13px; line-height: 1.6; white-space: pre-wrap; word-break: break-word; }
.cmd, .obs { margin: 4px 0; padding: 4px 8px; border-radius: 3px; font: 12px/1.5 ui-monospace, Menlo, monospace; white-space: pre-wrap; word-break: break-all; }
.cmd { max-height: 220px; overflow: auto; background: #1f2937; color: #e5e7eb; }
.obs { max-height: 360px; overflow: auto; background: #fafafa; color: #404040; }
.sites { display: flex; flex-wrap: wrap; gap: 3px; margin: 3px 0; }
.sites span { padding: 0 5px; border-radius: 3px; background: #eff6ff; color: #1d4ed8; font: 11px/1.6 ui-monospace, Menlo, monospace; }
.hint { margin: 0 0 8px; color: #737373; font-size: 13px; }
.tool { display: inline-block; margin: 4px 0; padding: 0 6px; border-radius: 3px; background: #ecfdf5; color: #047857; font-size: 12px; }
.obs-toggle { padding: 0; border: 0; background: none; color: #8a97a8; font: inherit; font-size: 12px; cursor: pointer; }
.obs-toggle:hover { color: var(--el-color-primary, #409eff); }

.mono-blocks { max-width: 1100px; }
.mono-blocks h3 { margin: 14px 0 6px; font-size: 14px; font-weight: 600; }
.mono-blocks pre { max-height: 70vh; overflow: auto; margin: 0; padding: 8px 10px; border: 1px solid #eee; border-radius: 4px; background: #fafafa; font: 12px/1.55 ui-monospace, Menlo, monospace; white-space: pre-wrap; word-break: break-all; }
.files { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
.file { display: inline-flex; border: 1px solid #e5e5e5; border-radius: 4px; }
.file.on { border-color: #999; }
.file button { padding: 3px 8px; border: 0; background: none; color: #333; font: inherit; font-size: 13px; cursor: pointer; }
.file small { margin-left: 6px; color: #a3a3a3; }
.file .dl { padding: 3px 6px; border-left: 1px solid #eee; color: #8a97a8; }
@media (max-width: 1000px) {
  .process { grid-template-columns: minmax(0, 1fr); }
  .video { position: static; }
  .steps { max-height: none; }
}
</style>
