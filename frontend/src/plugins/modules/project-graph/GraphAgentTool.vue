<script setup lang="ts">
import { computed, ref } from 'vue'
import { agentTime as time, useGraphAgentState, type AgentRequest } from './graphAgentState'
const props = defineProps<{ documentId: string; request: AgentRequest; canOrganize?: boolean; organizing?: boolean; organize?: () => Promise<{ changed: boolean; organized: number; skipped: number }> }>()
const emit = defineEmits<{ reload: [] }>()
const view = ref<'tasks' | 'settings'>('tasks')
const organizationMessage = ref('')
async function organizeDocument() {
  if (!props.canOrganize || props.organizing || !props.organize) return
  organizationMessage.value = ''
  try {
    const result = await props.organize()
    organizationMessage.value = `${result.changed ? `已整理 ${result.organized} 条` : '文档已整齐，无需修改'}${result.skipped ? `；保留 ${result.skipped} 条待执行 AI 任务` : ''}`
  } catch (reason) { organizationMessage.value = reason instanceof Error ? reason.message : String(reason) }
}
const enabled = ref(false), interval = ref(1)
const { state, error, busy, action } = useGraphAgentState(props, result => { enabled.value = result.enabled; interval.value = result.intervalMinutes })
const activeCount = computed(() => (state.value?.tasks ?? []).filter((task: any) => !['completed', 'superseded'].includes(task.state)).length)
const labels: Record<string, string> = { queued: '待执行', running: '处理中', retry_wait: '自动恢复中', applying: '正在回写', completed: '已完成', superseded: '已归档', blocked: '执行受阻', conflict: '等待正文稳定后自动续接' }
const errors: Record<string, string> = { api_error: '应用 API 异常', authentication_error: '应用凭据已过期或认证失败，请在该应用更新登录配置', configuration_error: '应用配置与运行时不兼容', permission_denied: '应用拒绝了工具权限', invalid_reply: '应用未返回有效完成报告', missing_cli: '未找到本机应用', timeout: '本次执行超时', blocked: 'Agent 报告尚未完成任务' }
function progressText(value: string) {
  try { const reply = JSON.parse(value); if (reply.outcome && reply.summary) return [reply.summary, reply.details].filter(Boolean).join('\n') } catch { /* Native progress may be ordinary text. */ }
  return value
}
function taskMeta(task: any) {
  return `${time(task.updatedAt)}${task.retryCount || task.generation ? ` · 重试 ${task.retryCount}/3 · 接力 ${task.generation}/1` : ''}`
}
async function save() {
  await action('', 'PUT', { enabled: enabled.value, intervalMinutes: interval.value, nodeIds: state.value?.nodeIds ?? [] })
}
defineExpose({ busy, enabled: computed(() => !!state.value?.enabled), scan: () => action('/scan') })
</script>
<template>
  <div class="agent-tool">
    <div class="organization-action"><button type="button" :disabled="!canOrganize || organizing" @click="organizeDocument">{{ organizing ? '正在整理…' : '整理当前文档' }}</button><span v-if="organizationMessage" role="status">{{ organizationMessage }}</span><span v-else class="muted">{{ canOrganize ? '按编号收拢详情，可撤销' : '需选中文档并进入编辑模式' }}</span></div>
    <div class="agent-tabs" role="tablist"><button role="tab" :aria-selected="view === 'tasks'" @click="view = 'tasks'">任务{{ activeCount ? ` ${activeCount}` : '' }}</button><button role="tab" :aria-selected="view === 'settings'" @click="view = 'settings'">配置</button><span class="agent-status" :class="{ on: state?.enabled }" :title="`下次巡检 ${time(state?.nextScanAt)}`">{{ state?.enabled ? `运行中 · 每 ${state.intervalMinutes} 分钟` : '未开启' }}</span></div>
    <p v-if="error || state?.lastError" role="alert">{{ error || state.lastError }}</p>
    <div v-if="view === 'tasks'" class="agent-body" role="tabpanel">
      <p v-if="state?.waitingSources" class="muted">{{ state.waitingSources }} 处正文等待稳定 {{ state.settleSeconds ?? 60 }} 秒，继续编辑会重新计时。</p>
      <p v-if="!state?.tasks?.length" class="muted">尚无任务。正文稳定后自动执行；普通中断自动恢复，完成并回写前保留 @。</p>
      <article v-for="task in state?.tasks ?? []" :key="task.id">
        <div><strong>{{ task.nodeTitle }}</strong><span :class="`state-${task.state}`">{{ task.recoveryScheduled ? '等待自动恢复' : (labels[task.state] ?? task.state) }} · {{ task.application }}</span></div>
        <p v-if="task.summary">{{ task.summary }}</p>
        <p v-if="task.resolution" class="muted">{{ task.resolution }}</p>
        <p v-if="task.recoveryScheduled && task.recoverAt" class="muted">下次恢复 {{ time(task.recoverAt) }}</p>
        <p v-if="task.error" role="alert">{{ errors[task.error] ?? task.error }}</p>
        <details v-if="task.sessionId || (task.state !== 'completed' && task.progress) || task.sessions?.length"><summary class="muted">{{ taskMeta(task) }} · 会话与进度</summary><p v-if="task.sessionId">会话 <code>{{ task.sessionId }}</code></p><pre v-if="task.state !== 'completed' && task.progress">{{ progressText(task.progress) }}</pre><ul v-if="task.sessions?.length"><li v-for="(attempt, index) in task.sessions" :key="index">{{ time(attempt.at) }} · {{ attempt.sessionId || '未创建会话' }} · {{ errors[attempt.error] ?? attempt.error }}</li></ul></details>
        <p v-else class="muted">{{ taskMeta(task) }}</p>
        <button v-if="task.state === 'blocked' && !task.recoveryScheduled" :disabled="busy || !state?.enabled" @click="action(`/tasks/${task.id}/retry`)">修复原因后重试</button>
      </article>
    </div>
    <div v-else class="agent-body" role="tabpanel">
      <form @submit.prevent="save">
        <label><input v-model="enabled" type="checkbox"> 开启此图的 GAI（Graph AI）</label>
        <label>检测周期 <input v-model.number="interval" aria-label="检测周期（分钟）" type="number" min="1" max="1440" required> 分钟</label>
        <button :disabled="busy">保存</button>
      </form>
      <p class="muted">按整分钟巡检；正文连续稳定 {{ state?.settleSeconds ?? 60 }} 秒后执行，编辑会重新计时。排队启动前再次核对正文。关闭后停止发现新任务，已开始的任务继续完成。</p>
      <p v-if="state?.nodeIds?.length">当前仅检测指定的 {{ state.nodeIds.length }} 个节点。</p>
      <dl><div><dt>上次巡检</dt><dd>{{ time(state?.lastScanAt) }}</dd></div><div><dt>下次巡检</dt><dd>{{ time(state?.nextScanAt) }}</dd></div></dl>
      <p class="muted">@cc 调用 Claude Code，@cx 调用 Codex，兼容旧写法 @claude、@codex；@opencode 调用 OpenCode。沿用应用的默认模型配置。仅本机管理员可为自己独占编辑的图开启自动执行。</p>
      <button @click="emit('reload')">读取最新图与回复</button>
    </div>
  </div>
</template>
<style scoped>
.agent-tool{display:flex;flex-direction:column;min-height:0;height:100%;font-size:12px;color:var(--reader-text)}
.organization-action{display:flex;align-items:center;gap:8px;padding:6px 10px}.organization-action button{font:inherit;background:var(--reader-panel);color:inherit;border:1px solid var(--reader-border);border-radius:4px;padding:3px 8px;cursor:pointer;flex:none;white-space:nowrap}.organization-action button:disabled{opacity:.5;cursor:default}.organization-action span{min-width:0;overflow-wrap:anywhere}
.agent-status{margin-left:auto;align-self:center;min-width:0;padding:0 4px;color:var(--reader-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.agent-status.on{color:#7fbf8a}
.agent-tabs{display:flex;border-bottom:1px solid var(--reader-border);padding:0 6px}.agent-tabs button{flex:none;background:none;border:0;border-bottom:2px solid transparent;color:var(--reader-muted);padding:5px 10px;cursor:pointer;font:inherit}.agent-tabs button[aria-selected=true]{color:var(--reader-text);border-bottom-color:currentColor}
.agent-body{flex:1;min-height:0;overflow:auto;padding:4px 10px 10px}
.agent-tool p{line-height:1.45;overflow-wrap:anywhere;margin:2px 0}.agent-tool .muted{color:var(--reader-muted)}.agent-tool [role=alert]{color:#df917e;padding:0 10px;margin:4px 0}.agent-body [role=alert]{padding:0}
.agent-tool article{border-bottom:1px solid var(--reader-border);padding:6px 0}.agent-tool article>div{display:flex;justify-content:space-between;gap:8px;align-items:baseline}.agent-tool article>div span{flex:none;color:var(--reader-muted)}.agent-tool .state-blocked,.agent-tool .state-conflict{color:#df917e}.agent-tool .state-running,.agent-tool .state-applying{color:#7fa8d8}
.agent-tool form{display:flex;flex-direction:column;gap:8px;align-items:flex-start;margin:8px 0}.agent-tool label{display:flex;align-items:center;gap:6px}.agent-tool input[type=number]{width:60px}
.agent-body button,.agent-tool input{font:inherit;background:var(--reader-panel);color:inherit;border:1px solid var(--reader-border);padding:3px 8px;border-radius:4px}.agent-body button{cursor:pointer}.agent-body button:disabled{opacity:.5;cursor:default}
.agent-tool dl{margin:8px 0}.agent-tool dl>div{display:flex;gap:12px}.agent-tool dt{color:var(--reader-muted)}.agent-tool dd{margin:0}
.agent-tool code{user-select:all;overflow-wrap:anywhere}.agent-tool pre{white-space:pre-wrap;max-height:180px;overflow:auto;margin:2px 0}.agent-tool details{margin-top:2px}.agent-tool summary{cursor:pointer;line-height:1.45}.agent-tool ul{margin:4px 0;padding-left:16px}
</style>
