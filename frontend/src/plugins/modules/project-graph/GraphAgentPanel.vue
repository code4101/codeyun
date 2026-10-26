<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
const props = defineProps<{ documentId: string; request: (id: string, path?: string, method?: string, body?: unknown) => Promise<any> }>()
const emit = defineEmits<{ close: []; reload: [] }>()
const enabled = ref(false), interval = ref(1), state = ref<any>(null), error = ref(''), busy = ref(false)
let disposed = false, timer: number | undefined, generation = 0, hydrated = false
const labels: Record<string, string> = { queued: '待执行', running: '处理中', retry_wait: '等待恢复', applying: '正在回写', completed: '已完成', blocked: '需要处理', conflict: '提问已改变，待合并' }
const errors: Record<string, string> = { api_error: '应用 API 异常', authentication_error: '应用凭据已过期或认证失败，请在该应用更新登录配置', configuration_error: '应用配置与运行时不兼容', permission_denied: '应用拒绝了工具权限', invalid_reply: '应用未返回有效完成报告', missing_cli: '未找到本机应用', timeout: '本次执行超时', blocked: 'Agent 报告尚未完成任务' }
function progressText(value: string) {
  try { const reply = JSON.parse(value); if (reply.outcome && reply.summary) return [reply.summary, reply.details].filter(Boolean).join('\n') } catch { /* Native progress may be ordinary text. */ }
  return value
}
const time = (seconds?: number) => seconds ? new Date(seconds * 1000).toLocaleString('zh-CN', { hour12: false }) : '—'
async function load(initial = false) {
  const id = props.documentId, requestGeneration = generation
  try {
    const result = await props.request(id)
    if (disposed || id !== props.documentId || requestGeneration !== generation) return
    state.value = result
    if (initial || !hydrated) { enabled.value = result.enabled; interval.value = result.intervalMinutes; hydrated = true }
    error.value = ''
  } catch (e) { if (!disposed && requestGeneration === generation) error.value = String(e) }
  finally { if (!disposed && requestGeneration === generation) { clearTimeout(timer); timer = window.setTimeout(() => void load(), 2500) } }
}
watch(() => props.documentId, () => { generation++; clearTimeout(timer); hydrated = false; state.value = null; void load(true) }, { immediate: true })
onBeforeUnmount(() => { disposed = true; clearTimeout(timer) })
async function action(path: string, method = 'POST', body: unknown = {}) {
  busy.value = true
  try {
    await props.request(props.documentId, path, method, body)
    clearTimeout(timer); await load()
  } catch (e) { error.value = String(e) }
  finally { busy.value = false }
}
async function save() {
  await action('', 'PUT', { enabled: enabled.value, intervalMinutes: interval.value, nodeIds: state.value?.nodeIds ?? [] })
}
</script>
<template>
  <div class="agent-backdrop" @click.self="emit('close')">
    <section class="agent-panel" role="dialog" aria-modal="true" aria-labelledby="agent-title">
      <header><h2 id="agent-title">AI Agent</h2><button aria-label="关闭 AI Agent" @click="emit('close')">×</button></header>
      <p>发现 @claude、@codex、@opencode 后，调用对应本机应用。沿用应用的默认模型配置。仅本机管理员可为自己独占编辑的图开启自动执行。</p>
      <form @submit.prevent="save">
        <label><input v-model="enabled" type="checkbox"> 开启此图的 AI Agent</label>
        <label>检测周期 <input v-model.number="interval" aria-label="检测周期（分钟）" type="number" min="1" max="1440" required> 分钟</label>
        <button :disabled="busy || !state" type="submit">保存设置</button>
      </form>
      <p>按整分钟对齐。关闭后停止发现新任务，已开始的任务继续完成。</p>
      <p v-if="state?.nodeIds?.length">当前仅检测指定的 {{ state.nodeIds.length }} 个节点。</p>
      <dl><div><dt>下次巡检</dt><dd>{{ time(state?.nextScanAt) }}</dd></div><div><dt>上次巡检</dt><dd>{{ time(state?.lastScanAt) }}</dd></div></dl>
      <div class="agent-actions"><button :disabled="busy || !state?.enabled" @click="action('/scan')">立即检测</button><button @click="emit('reload')">读取最新图与回复</button></div>
      <p v-if="error || state?.lastError" role="alert">{{ error || state.lastError }}</p>
      <p v-if="!state?.tasks?.length">尚无任务。完成并回写前保留 @；API 异常会沿原会话重试 3 次，再接力到新会话。</p>
      <article v-for="task in state?.tasks ?? []" :key="task.id">
        <div><strong>{{ task.nodeTitle }}</strong><span>{{ labels[task.state] ?? task.state }} · {{ task.application }}</span></div>
        <p v-if="task.summary">{{ task.summary }}</p>
        <p v-if="task.sessionId">会话 <code>{{ task.sessionId }}</code></p>
        <p v-else>等待应用返回会话 ID</p>
        <p>最近更新 {{ time(task.updatedAt) }}</p>
        <p v-if="task.retryCount || task.generation">原会话重试 {{ task.retryCount }}/3 · 新会话接力 {{ task.generation }}/1</p>
        <p v-if="task.error" role="alert">{{ errors[task.error] ?? task.error }}</p>
        <details v-if="(task.state !== 'completed' && task.progress) || task.sessions?.length"><summary>处理进度与恢复记录</summary><pre v-if="task.state !== 'completed'">{{ progressText(task.progress) }}</pre><ul><li v-for="(attempt, index) in task.sessions" :key="index">{{ time(attempt.at) }} · {{ attempt.sessionId || '未创建会话' }} · {{ errors[attempt.error] ?? attempt.error }}</li></ul></details>
        <button v-if="['blocked', 'conflict'].includes(task.state)" :disabled="busy || !state?.enabled" @click="action(`/tasks/${task.id}/retry`)">续接处理</button>
      </article>
    </section>
  </div>
</template>
<style scoped>
.agent-backdrop{position:fixed;inset:0;z-index:80;background:#0007;display:flex;align-items:center;justify-content:center}.agent-panel{background:var(--reader-content);color:var(--reader-text);border:1px solid var(--reader-border);border-radius:10px;padding:20px;width:min(720px,92vw);max-height:85vh;overflow:auto;font-size:13px}.agent-panel header,.agent-panel article>div{display:flex;justify-content:space-between;gap:12px;align-items:center}.agent-panel h2{margin:0}.agent-panel form,.agent-actions{display:flex;gap:14px;align-items:center;flex-wrap:wrap}.agent-panel label{display:flex;align-items:center;gap:6px}.agent-panel input[type=number]{width:65px}.agent-panel p{line-height:1.6;overflow-wrap:anywhere}.agent-panel button,.agent-panel input{font:inherit;background:var(--reader-panel);color:inherit;border:1px solid var(--reader-border);padding:5px 9px;border-radius:4px}.agent-panel button{cursor:pointer}.agent-panel button:disabled{opacity:.5;cursor:default}.agent-panel dl>div{display:flex;gap:16px}.agent-panel dd{margin:0}.agent-panel article{border-top:1px solid var(--reader-border);margin-top:16px;padding-top:12px}.agent-panel code{user-select:all;overflow-wrap:anywhere}.agent-panel pre{white-space:pre-wrap;max-height:180px;overflow:auto}.agent-panel [role=alert]{color:#df917e}
</style>
