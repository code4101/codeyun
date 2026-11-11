<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import MarkdownRenderer from '@/research/components/markdown/MarkdownRenderer.vue'
import 'x-markdown-vue/style'

import { errorMessage, http } from '@/research/api/http'
import SheetGrid, { type SheetRow } from '@/research/components/sheet/SheetGrid.vue'
import { formatChineseCompactNumber } from '@/research/utils/numberFormat'
import FileBrowser from '../terminal-bench/FileBrowser.vue'
import FilePreview from './FilePreview.vue'
import TaskChecks from './TaskChecks.vue'
import TaskOverview from './TaskOverview.vue'
import { API, fmtDuration, fmtReward, fmtTime, runPath, taskPath, type FileView, type TaskDetail } from './runs'

/**
 * 单道题的档案：概览（题目构成、得分分布、版本演进、判分规则）、题面（instruction、后台账号、输入文件）、
 * 题包（目录树看结构，可切换冰柱图，逐文件预览）、仿真站（按需用题包自带的 Dockerfile 起容器，嵌在页面里真实操作）、
 * 考点（各次运行逐考点和参考解对照）、运行记录（每次尝试一行，点进去回放求解过程）。
 */
const props = defineProps<{ task: string; sub: string }>()
const TABS = [
  { key: '', name: '概览' },
  { key: 'spec', name: '题面' },
  { key: 'files', name: '题包' },
  { key: 'site', name: '仿真站' },
  { key: 'checks', name: '考点' },
  { key: 'runs', name: '运行记录' },
] as const
const tab = computed(() => (TABS.some(t => t.key === props.sub) ? props.sub : ''))

const detail = ref<TaskDetail | null>(null)
const error = ref('')
watch(() => props.task, async name => {
  detail.value = null
  error.value = ''
  try { detail.value = (await http.get<TaskDetail>(`${API}/tasks/${encodeURIComponent(name)}`)).data } catch (e) { error.value = errorMessage(e) }
}, { immediate: true })

// 运行记录
const COLUMNS = ['运行', '模型', '开始', '得分', '计入', '用时', '输入 token', '输出 token', '报错']
const rows = computed<SheetRow[]>(() => (detail.value?.jobs ?? []).flatMap(j => j.trials.map(t => ({ j, t })))
  .sort((a, b) => (b.t.started_at ?? '').localeCompare(a.t.started_at ?? '')).map(({ j, t }) => ({
  运行: `[${t.trial.split('__').pop()}](${runPath(props.task, j.job, t.trial)})`,
  模型: j.model,
  开始: fmtTime(t.started_at),
  得分: fmtReward(t.reward),
  计入: !t.finished ? '' : t.counted ? '✓' : t.valid ? '超出 5 次' : `作废：${t.void_reason}`,
  用时: fmtDuration(t.agent_seconds),
  '输入 token': t.input_tokens ? formatChineseCompactNumber(t.input_tokens) : '',
  '输出 token': t.output_tokens ? formatChineseCompactNumber(t.output_tokens) : '',
  报错: t.exception || (t.finished ? '' : '运行中'),
})))
const TIPS = {
  运行: 'Harbor 给每次尝试起的编号，点进去看录屏、逐步过程、判分和交付文件',
  得分: '判分脚本给的 reward（0–1）；中途报错没跑到判分的为空',
  计入: '✓ 计入均分：甲方口径每个模型 5 次，取最早的 5 次有效运行；超时也照常计入。作废的是渠道零输出、卡死、报错这类拿不到结果的运行',
  用时: 'agent 从开始到结束（含等模型回复）的时间',
  '输入 token': '整次运行累计送给模型的 token，含缓存命中',
  报错: 'agent 中途异常的类型（AgentTimeoutError 是超过题包时限，本地测试通融跑完、照常计分）；没写就是正常跑完',
}
const grid = ref<InstanceType<typeof SheetGrid> | null>(null)

// 题面里的输入文件
const inputName = ref('')
const inputView = ref<FileView | null>(null)
async function openInput(name: string) {
  inputName.value = name
  inputView.value = null
  try { inputView.value = (await http.get<FileView>(`${API}/tasks/${encodeURIComponent(props.task)}/inputs/${encodeURIComponent(name)}`)).data } catch (e) {
    inputView.value = { kind: 'text', text: `读取失败：${errorMessage(e)}` }
  }
}

// 题包文件：目录树（可切冰柱图）+ 预览，目录和关键文件写明在 Harbor 里各管什么
const tree = ref<[string, number][]>([])
watch([tab, () => props.task], async ([t]) => {
  if (t !== 'files') return
  tree.value = []
  try { tree.value = (await http.get<[string, number][]>(`${API}/tasks/${encodeURIComponent(props.task)}/tree`)).data } catch (e) { error.value = errorMessage(e) }
}, { immediate: true })
const DIR_NOTES = {
  environment: '运行环境：agent 所在的主容器（Dockerfile），有仿真站的题另起一个站点容器（docker-compose.yaml）',
  'environment/site': '仿真站：仿造的目标网站，单独跑在站点容器里，agent 只能经 localhost:8080 访问，读不到这里的代码和种子数据',
  'environment/site/static': '仿真站前端页面',
  'environment/input_files': '交给 agent 的输入文件，容器里在 /app/input_files',
  tests: '判分：agent 跑完后才放进容器，agent 看不到',
  'tests/wheels': '判分脚本用的离线安装包（判分时不联网）',
  solution: '参考解：出题时写好的标准做法，照着做一遍应该得 1.00，不到说明题目本身有错',
}
const FILE_NOTES = {
  'instruction.md': '题面：发给 agent 的任务说明',
  'task.toml': '题目元数据：描述、限时、网络白名单、资源配额、交付目录',
  'environment/Dockerfile': 'agent 主容器镜像',
  'environment/base.Dockerfile': '主容器的基础镜像',
  'environment/docker-compose.yaml': '把仿真站容器和主容器接到同一网络',
  'environment/site/app.py': '仿真站后端：接口路径和字段按真实网站抓包仿制',
  'environment/site/seed.json': '仿真站的全部数据（种子），启动时读进内存',
  'environment/site/Dockerfile': '仿真站容器镜像',
  'tests/test.sh': '判分入口',
  'tests/checks.py': '判分脚本：开头写着各考点和分值',
  'tests/expected.json': '标准答案',
  'solution/solve.sh': '参考解入口',
  'solution/solve.py': '参考解：按正确思路调仿真站接口、产出交付文件',
}

// 仿真站：后端按需起题包自带的站点容器；没就绪先回 building（建镜像）/ starting，隔两秒再问。开着页签每分钟发心跳，闲置 30 分钟后端会回收
const site = ref<{ port: number; entry: string } | null>(null)
const siteError = ref('')
const siteBuilding = ref(false)
const siteUrl = computed(() => (site.value ? `${location.protocol}//${location.hostname}:${site.value.port}${site.value.entry}` : ''))
type SiteState = { status: 'ready' | 'building' | 'starting'; port?: number; entry: string }
let siteRun = 0
let beatTimer: number | undefined
function stopSite() {
  siteRun++
  window.clearInterval(beatTimer)
  beatTimer = undefined
}
async function startSite(reset = false) {
  stopSite()
  const run = siteRun
  const url = `${API}/tasks/${encodeURIComponent(props.task)}/site`
  site.value = null
  siteError.value = ''
  siteBuilding.value = false
  try {
    for (let first = true; run === siteRun; first = false) {
      const r = (await http.post<SiteState>(url, null, { params: first && reset ? { reset: true } : {} })).data
      if (run !== siteRun) return
      if (r.status === 'ready' && r.port) {
        site.value = { port: r.port, entry: r.entry }
        siteBuilding.value = false
        // 不看页面是否可见：仿真站常在「新标签打开」里操作，本页这时在后台
        beatTimer = window.setInterval(() => { http.post(`${url}/heartbeat`).catch(() => {}) }, 60_000)
        return
      }
      siteBuilding.value = r.status === 'building'
      await new Promise((resolve) => setTimeout(resolve, 2000))
    }
  } catch (e) { if (run === siteRun) siteError.value = errorMessage(e) }
}
watch([tab, () => props.task], ([t]) => { if (t === 'site') startSite(); else stopSite() }, { immediate: true })
onBeforeUnmount(stopSite)
</script>

<template>
  <section class="task-page">
    <div v-if="error" class="status" role="status">加载失败：{{ error }}</div>
    <template v-else-if="detail">
      <header class="head">
        <h2>{{ detail.family }}<small :title="detail.path">{{ detail.version ? `${detail.version} · ` : '' }}{{ detail.name }}{{ detail.current ? '' : ' · 历史版本' }}{{ detail.retired ? ` · 停用：${detail.retired}` : '' }}</small></h2>
        <p class="desc">{{ detail.description }}</p>
      </header>
      <nav class="tabs">
        <RouterLink v-for="t in TABS" :key="t.key" :to="taskPath(task, t.key)" :class="{ on: tab === t.key }">{{ t.name }}</RouterLink>
      </nav>

      <TaskOverview v-if="tab === ''" :detail="detail" />

      <FileBrowser v-else-if="tab === 'files' && tree.length" :slug="task" :tree="tree" :embedded="{}" local :en="false" markdown initial="instruction.md"
        :api-base="`${API}/tasks/${encodeURIComponent(task)}/files`" :notes="FILE_NOTES" :dir-notes="DIR_NOTES" />

      <div v-else-if="tab === 'files'" class="status">读取题包…</div>

      <TaskChecks v-else-if="tab === 'checks'" :task="task" :since="detail.since" />

      <template v-else-if="tab === 'runs'">
        <div v-if="!rows.length" class="status">还没有测评记录</div>
        <template v-else>
          <div class="bar"><button type="button" class="btn" @click="grid?.downloadXlsx(`${task}-运行记录.xlsx`, '运行记录')">下载 xlsx</button></div>
          <SheetGrid ref="grid" :model-value="rows" :columns="COLUMNS" read-only :link-columns="{ 运行: '' }" :header-tips="TIPS" :bar-columns="['得分']" />
        </template>
      </template>

      <div v-else-if="tab === 'spec'" class="spec">
        <div class="md"><MarkdownRenderer :markdown="detail.instruction" sanitize /></div>
        <template v-if="detail.credentials">
          <h3>后台账号</h3>
          <pre class="cred">{{ detail.credentials.trim() }}</pre>
        </template>
        <h3>输入文件</h3>
        <div class="inputs">
          <button v-for="f in detail.inputs" :key="f" type="button" :class="{ on: f === inputName }" @click="openInput(f)">{{ f }}</button>
        </div>
        <FilePreview v-if="inputView" :view="inputView" :name="inputName" />
      </div>

      <div v-else class="site">
        <div v-if="!detail.has_site" class="status">这道题没有仿真站</div>
        <div v-else-if="siteError" class="status">仿真站启动失败：{{ siteError }}</div>
        <div v-else-if="!site" class="status">{{ siteBuilding ? "正在构建仿真站镜像…" : "正在启动仿真站…" }}</div>
        <template v-else>
          <div class="site-bar">
            <pre class="cred inline">{{ detail.credentials.trim() }}</pre>
            <a :href="siteUrl" target="_blank" rel="noopener">新标签打开</a>
            <button type="button" class="link" title="仿真站数据在内存里，操作改动了数据后可以重启回到出题时的初始状态" @click="startSite(true)">恢复初始数据</button>
          </div>
          <iframe :key="siteUrl" :src="siteUrl" class="frame" title="仿真站" />
        </template>
      </div>
    </template>
    <div v-else class="status" role="status">正在加载题目…</div>
  </section>
</template>

<style scoped>
.task-page { margin-top: 10px; }
.status { padding: 16px 0; color: #525252; }
.head h2 { margin: 0; font-size: 18px; font-weight: 600; }
.head h2 small { margin-left: 8px; color: #a3a3a3; font-size: 12px; font-weight: 400; }
.desc { max-width: 900px; margin: 4px 0 0; color: #525252; font-size: 13px; line-height: 1.6; }
.tabs { display: flex; gap: 2px; margin: 10px 0 10px; }
.tabs a { padding: 3px 10px; border-radius: 4px; color: #737373; text-decoration: none; font-size: 13px; }
.tabs a:hover { color: #111; }
.tabs a.on { background: #f0f0f0; color: #111; }
.bar { margin-bottom: 8px; }
.btn { padding: 3px 10px; border: 1px solid #d4d4d4; border-radius: 4px; background: #fff; color: #333; font: inherit; font-size: 13px; cursor: pointer; }
.btn:hover { border-color: #999; }
.spec { max-width: 900px; }
.spec h3 { margin: 18px 0 6px; font-size: 15px; font-weight: 600; }
.md { line-height: 1.75; }
.cred { margin: 0; padding: 6px 10px; border-radius: 4px; background: #fafafa; font: 12px/1.6 ui-monospace, Menlo, monospace; white-space: pre-wrap; }
.cred.inline { padding: 2px 8px; }
.inputs { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 8px; }
.inputs button { padding: 3px 10px; border: 1px solid #e5e5e5; border-radius: 4px; background: #fff; color: #333; font: inherit; font-size: 13px; cursor: pointer; }
.inputs button.on { border-color: #999; }
.link { padding: 0; border: 0; background: none; color: var(--el-color-primary, #409eff); font: inherit; cursor: pointer; }
.site-bar { display: flex; align-items: flex-start; gap: 14px; margin-bottom: 8px; font-size: 13px; }
.frame { display: block; width: 100%; height: calc(100vh - 260px); min-height: 480px; border: 1px solid #e5e5e5; border-radius: 4px; background: #fff; }
</style>
