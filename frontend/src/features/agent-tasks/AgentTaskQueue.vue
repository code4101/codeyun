<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { agentTaskAction, listAgentTasks, listPlannerModels, savePlannerSettings } from '@/api/agentTasks'
import { publishDocumentAgentStatus } from '@/components/rich-text/documentAgentStatus'
import {
  DEFAULT_PLANNER_SETTINGS, PLANNER_LABELS, attemptsText, dependencyText, errorText, executorLabel, requestErrorText,
  sortTasks, stateLabel, taskActions, timeText, waitReasonText, type AgentTask, type PlannerBackend, type PlannerSettings,
} from './agentTaskModel'

/** Owner-global agent task queue and planner settings. Not tied to a graph:
 * pgraph docks it and the standalone document page opens it in a drawer.
 * `documentId` only adds a "current document" filter. Polling is display
 * only and pauses while the pane or the page is hidden; the backend
 * supervises work regardless of the browser. */
const props = defineProps<{ documentId?: string | null }>()
const POLL_MS = 4000
const MAX_PARALLEL = 8 // Backend range 1..8, default 2.
const root = ref<HTMLElement>()
const view = ref<'tasks' | 'settings'>('tasks')
const scope = ref<'all' | 'document'>(props.documentId ? 'document' : 'all')
const tasks = ref<AgentTask[]>([])
const canExecute = ref(false)
const loaded = ref(false)
const error = ref('')
const pending = ref(new Set<string>())
const actionErrors = ref<Record<string, string>>({})
const settings = ref<PlannerSettings>({ ...DEFAULT_PLANNER_SETTINGS })
const form = ref<PlannerSettings>({ ...DEFAULT_PLANNER_SETTINGS })
const settingsDirty = ref(false)
const saving = ref(false)
const settingsMessage = ref('')
const models = ref<string[]>([])
const defaultModel = ref('')
const modelsState = ref<'idle' | 'loading' | 'ready' | 'error'>('idle')
const modelsError = ref('')

const visibleTasks = computed(() => sortTasks(scope.value === 'document' && props.documentId
  ? tasks.value.filter(task => String(task.documentId ?? '') === String(props.documentId)) : tasks.value))
const activeCount = computed(() => tasks.value.filter(task => taskActions(task).cancel).length)
// The saved model stays selectable (never silently replaced) until the endpoint confirms it.
const unlistedModel = computed(() => !!form.value.ollamaModel && !models.value.includes(form.value.ollamaModel))
const savedModelMissing = computed(() => form.value.backend === 'ollama' && unlistedModel.value && modelsState.value === 'ready')

let timer: ReturnType<typeof setTimeout> | undefined
let observer: IntersectionObserver | undefined
let paneVisible = true, disposed = false, generation = 0
const pageVisible = () => document.visibilityState === 'visible'
function schedule() {
  clearTimeout(timer)
  timer = undefined
  if (!disposed && paneVisible && pageVisible()) timer = setTimeout(() => void load(), POLL_MS)
}
// Settings read by a GET that started before (or during) a save are stale.
let settingsEpoch = 0
/** `全部` is the owner-global queue; `当前文档` asks the server for that document only. */
async function load() {
  const current = ++generation, epoch = settingsEpoch
  try {
    const result = await listAgentTasks(scope.value === 'document' && props.documentId ? props.documentId : null)
    if (disposed || current !== generation) return
    tasks.value = result.tasks
    canExecute.value = result.canExecute
    if (!saving.value && epoch === settingsEpoch) {
      settings.value = result.settings
      if (!settingsDirty.value) form.value = { ...result.settings }
    }
    publishDocumentAgentStatus('agent-queue', result.tasks.filter(task => task.conversationId && task.roundId) as never)
    error.value = ''
  } catch (reason) {
    if (!disposed && current === generation) error.value = requestErrorText(reason, '读取任务队列失败')
  } finally {
    if (!disposed && current === generation) { loaded.value = true; schedule() }
  }
}
function onVisibility() { if (pageVisible() && paneVisible) void load(); else schedule() }
onMounted(() => {
  document.addEventListener('visibilitychange', onVisibility)
  if (typeof IntersectionObserver !== 'undefined' && root.value) {
    observer = new IntersectionObserver(entries => {
      const next = entries.some(entry => entry.isIntersecting)
      if (next === paneVisible) return
      paneVisible = next
      if (next) void load(); else schedule()
    })
    observer.observe(root.value)
  }
  void load()
})
onBeforeUnmount(() => {
  disposed = true
  clearTimeout(timer)
  observer?.disconnect()
  document.removeEventListener('visibilitychange', onVisibility)
  publishDocumentAgentStatus('agent-queue', [])
})
watch([() => props.documentId, scope], ([id]) => { if (!id && scope.value !== 'all') { scope.value = 'all'; return } void load() })

async function act(task: AgentTask, action: 'retry' | 'cancel' | 'replan') {
  if (pending.value.has(task.id)) return
  pending.value = new Set(pending.value).add(task.id)
  const { [task.id]: _, ...rest } = actionErrors.value
  actionErrors.value = rest
  try {
    const updated = await agentTaskAction(task.id, action, task.version)
    tasks.value = tasks.value.map(item => item.id === updated.id ? updated : item)
  } catch (reason) {
    actionErrors.value = { ...actionErrors.value, [task.id]: requestErrorText(reason, '操作失败') }
  } finally {
    const next = new Set(pending.value); next.delete(task.id); pending.value = next
    void load()
  }
}

function editSettings() { settingsDirty.value = true; settingsMessage.value = '' }
function chooseBackend(value: PlannerBackend) {
  form.value = { ...form.value, backend: value }
  editSettings()
  if (value === 'ollama' && modelsState.value === 'idle') void loadModels()
}
/** Models come only from the endpoint; a failure leaves the selection untouched. */
async function loadModels() {
  modelsState.value = 'loading'
  modelsError.value = ''
  try {
    const result = await listPlannerModels()
    models.value = result.models
    defaultModel.value = result.defaultModel
    modelsState.value = 'ready'
  } catch (reason) {
    modelsState.value = 'error'
    modelsError.value = requestErrorText(reason, '读取 Ollama 模型失败')
  }
}
watch(view, value => { if (value === 'settings' && form.value.backend === 'ollama' && modelsState.value === 'idle') void loadModels() })
async function saveSettings() {
  if (saving.value) return
  saving.value = true
  settingsMessage.value = ''
  try {
    const maxParallel = Math.min(MAX_PARALLEL, Math.max(1, Math.round(Number(form.value.maxParallel) || 1)))
    settings.value = await savePlannerSettings({ ...form.value, maxParallel })
    settingsEpoch += 1
    form.value = { ...settings.value }
    settingsDirty.value = false
    settingsMessage.value = '已保存'
  } catch (reason) { settingsMessage.value = requestErrorText(reason, '保存失败') }
  finally { saving.value = false }
  void load()
}
function resetSettings() { form.value = { ...settings.value }; settingsDirty.value = false; settingsMessage.value = '' }
function progressText(value?: string | null) {
  if (!value) return ''
  try { const reply = JSON.parse(value); if (reply.summary) return [reply.summary, reply.details].filter(Boolean).join('\n') } catch { /* Plain text progress. */ }
  return value
}
defineExpose({ reload: load, activeCount })
</script>
<template>
  <div ref="root" class="agent-queue">
    <div class="queue-tabs" role="tablist">
      <button type="button" role="tab" :aria-selected="view === 'tasks'" @click="view = 'tasks'">任务队列{{ activeCount ? ` ${activeCount}` : '' }}</button>
      <button type="button" role="tab" :aria-selected="view === 'settings'" @click="view = 'settings'">规划设置</button>
      <span class="queue-meta">规划：{{ PLANNER_LABELS[settings.backend] ?? settings.backend }} · 并行 {{ settings.maxParallel }}</span>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <div v-if="view === 'tasks'" class="queue-body" role="tabpanel">
      <div class="queue-filter">
        <label v-if="documentId"><input v-model="scope" type="radio" value="document"> 当前文档</label>
        <label v-if="documentId"><input v-model="scope" type="radio" value="all"> 全部</label>
        <button type="button" @click="load()">刷新</button>
      </div>
      <p v-if="loaded && !canExecute" class="muted">当前账号只能查看；提交、取消、重试和重新规划需要本机管理员权限。</p>
      <p v-if="loaded && !visibleTasks.length" class="muted">暂无任务。在文档中新建对话，编辑问题后点“提交”即加入队列。</p>
      <p v-else-if="!loaded" class="muted">正在读取任务队列…</p>
      <article v-for="task in visibleTasks" :key="task.id" :class="`state-${task.state}`">
        <div class="task-head">
          <strong>{{ task.title || '未命名任务' }}</strong>
          <span class="task-state">{{ stateLabel(task.state) }}</span>
        </div>
        <p class="muted">{{ executorLabel(task.executor) }} · {{ attemptsText(task) }} · 更新于 {{ timeText(task.updatedAt) }}</p>
        <p v-if="task.waitReason" class="task-wait">{{ waitReasonText(task.waitReason) }}</p>
        <p v-if="dependencyText(task, tasks)" class="muted">依赖：{{ dependencyText(task, tasks) }}</p>
        <p v-if="task.state === 'retry_wait' && task.retryAt" class="muted">下次重试 {{ timeText(task.retryAt) }}</p>
        <p v-if="task.attentionReason" role="alert">{{ task.attentionReason }}</p>
        <p v-if="task.error" role="alert">{{ errorText(task.error) }}</p>
        <p v-if="task.summary">{{ task.summary }}</p>
        <details v-if="task.sessionId || task.progress || task.attempts?.length">
          <summary class="muted">会话、进度与尝试记录</summary>
          <p v-if="task.sessionId">会话 <code>{{ task.sessionId }}</code></p>
          <pre v-if="task.progress && task.state !== 'completed'">{{ progressText(task.progress) }}</pre>
          <ul v-if="task.attempts?.length">
            <li v-for="(attempt, index) in task.attempts" :key="index">{{ timeText(attempt.at) }} · {{ attempt.sessionId || '未创建会话' }}{{ attempt.error ? ` · ${errorText(attempt.error)}` : '' }}</li>
          </ul>
        </details>
        <div v-if="canExecute && (taskActions(task).cancel || taskActions(task).retry || taskActions(task).replan)" class="task-actions">
          <button v-if="taskActions(task).retry" type="button" :disabled="pending.has(task.id)" @click="act(task, 'retry')">重试</button>
          <button v-if="taskActions(task).replan" type="button" :disabled="pending.has(task.id)" @click="act(task, 'replan')">重新规划</button>
          <button v-if="taskActions(task).cancel" type="button" :disabled="pending.has(task.id)" @click="act(task, 'cancel')">取消</button>
          <span v-if="pending.has(task.id)" class="muted">处理中…</span>
        </div>
        <p v-if="actionErrors[task.id]" role="alert">{{ actionErrors[task.id] }}</p>
      </article>
    </div>
    <div v-else class="queue-body" role="tabpanel">
      <form @submit.prevent="saveSettings">
        <fieldset :disabled="!canExecute || saving">
          <legend>规划模型</legend>
          <label v-for="value in (['cc', 'codex', 'ollama'] as PlannerBackend[])" :key="value">
            <input type="radio" name="planner-backend" :value="value" :checked="form.backend === value" @change="chooseBackend(value)"> {{ PLANNER_LABELS[value] }}
          </label>
        </fieldset>
        <fieldset v-if="form.backend === 'ollama'" :disabled="!canExecute || saving">
          <legend>Ollama 模型</legend>
          <div class="model-row">
            <select v-model="form.ollamaModel" aria-label="Ollama 模型" @change="editSettings">
              <option value="">{{ defaultModel ? `服务默认（${defaultModel}）` : '服务默认' }}</option>
              <option v-if="unlistedModel" :value="form.ollamaModel">{{ form.ollamaModel }}{{ modelsState === 'ready' ? '（端点未列出）' : '' }}</option>
              <option v-for="model in models" :key="model" :value="model">{{ model }}</option>
            </select>
            <button type="button" :disabled="modelsState === 'loading'" @click="loadModels">{{ modelsState === 'loading' ? '读取中…' : '刷新模型' }}</button>
          </div>
          <p v-if="modelsState === 'error'" role="alert">{{ modelsError }}；已保留当前选择，不会改用其他模型。</p>
          <p v-else-if="savedModelMissing" role="alert">已保存的模型不在端点列表中，规划将报错而不会自动替换。</p>
        </fieldset>
        <label class="parallel">最多并行任务 <input v-model.number="form.maxParallel" type="number" min="1" :max="MAX_PARALLEL" :disabled="!canExecute || saving" @input="editSettings"></label>
        <div class="settings-actions">
          <button type="submit" :disabled="!canExecute || saving || !settingsDirty">{{ saving ? '正在保存…' : '保存' }}</button>
          <button v-if="settingsDirty" type="button" :disabled="saving" @click="resetSettings">还原</button>
          <span v-if="settingsMessage" role="status">{{ settingsMessage }}</span>
        </div>
      </form>
      <p class="muted">规划模型只负责拆分与排序任务，与每轮提交时选择的执行者（Claude Code / Codex）相互独立。默认使用 Claude Code；改用 Codex 或 Ollama 需在此手动选择，读取失败时不会自动回退。</p>
      <p v-if="!canExecute" class="muted">仅本机管理员可修改规划设置。</p>
    </div>
  </div>
</template>
<style scoped>
.agent-queue{display:flex;flex-direction:column;min-height:0;height:100%;font-size:12px;color:var(--reader-text)}
.queue-tabs{display:flex;border-bottom:1px solid var(--reader-border);padding:0 6px}.queue-tabs button{flex:none;background:none;border:0;border-bottom:2px solid transparent;color:var(--reader-muted);padding:5px 10px;cursor:pointer;font:inherit}.queue-tabs button[aria-selected=true]{color:var(--reader-text);border-bottom-color:currentColor}
.queue-meta{margin-left:auto;align-self:center;min-width:0;padding:0 4px;color:var(--reader-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.queue-body{flex:1;min-height:0;overflow:auto;padding:4px 10px 10px}
.queue-filter{display:flex;align-items:center;gap:10px;padding:4px 0}.queue-filter button{margin-left:auto}
.agent-queue p{line-height:1.45;overflow-wrap:anywhere;margin:2px 0}.agent-queue .muted{color:var(--reader-muted)}.agent-queue [role=alert]{color:#df917e;margin:4px 0}.agent-queue>[role=alert]{padding:0 10px}
.agent-queue article{border-bottom:1px solid var(--reader-border);padding:6px 0}
.task-head{display:flex;justify-content:space-between;gap:8px;align-items:baseline}.task-head strong{min-width:0;overflow-wrap:anywhere}.task-state{flex:none;color:var(--reader-muted)}
.state-running .task-state,.state-verifying .task-state{color:#7fa8d8}.state-failed .task-state,.state-needs_attention .task-state{color:#df917e}.state-completed .task-state{color:#7fbf8a}
.task-wait{color:var(--reader-text)}
.task-actions,.settings-actions,.model-row{display:flex;align-items:center;gap:6px;margin-top:4px;flex-wrap:wrap}
.agent-queue button,.agent-queue input,.agent-queue select{font:inherit;background:var(--reader-panel);color:inherit;border:1px solid var(--reader-border);padding:3px 8px;border-radius:4px}
.agent-queue button{cursor:pointer}.agent-queue button:disabled{opacity:.5;cursor:default}
.queue-tabs button{border:0;border-bottom:2px solid transparent;border-radius:0;padding:5px 10px}
.agent-queue input[type=radio]{padding:0}
.agent-queue form{display:flex;flex-direction:column;gap:8px;align-items:flex-start;margin:8px 0}
.agent-queue fieldset{border:1px solid var(--reader-border);border-radius:4px;padding:6px 10px;margin:0;display:flex;flex-direction:column;gap:4px;min-width:0;max-width:100%}
.agent-queue legend{color:var(--reader-muted);padding:0 4px}
.agent-queue label{display:flex;align-items:center;gap:6px}.parallel input{width:60px}
.agent-queue select{max-width:240px}
.agent-queue code{user-select:all;overflow-wrap:anywhere}.agent-queue pre{white-space:pre-wrap;max-height:180px;overflow:auto;margin:2px 0}.agent-queue details{margin-top:2px}.agent-queue summary{cursor:pointer;line-height:1.45}.agent-queue ul{margin:4px 0;padding-left:16px}
</style>
