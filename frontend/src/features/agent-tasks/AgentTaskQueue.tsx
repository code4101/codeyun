import React, { forwardRef, useEffect, useId, useImperativeHandle, useRef, useState, useSyncExternalStore } from 'react'
import type { AccountSession } from '@/features/account/accountSession'
import { createAgentTaskQueue, MAX_PLANNER_PARALLEL, type TaskAction } from './agentTaskQueueState'
import {
  PLANNER_LABELS, attemptsText, dependencyText, errorText, executorLabel,
  sortTasks, stateLabel, taskActions, timeText, waitReasonText, type AgentTask, type PlannerBackend,
} from './agentTaskModel'
import './agentTaskQueue.css'

export interface AgentTaskQueueHandle {
  reload: () => Promise<void>
}

interface Props {
  documentId?: string | null
  account?: AccountSession | null
}

const unsubscribeNothing = () => () => {}
const generationZero = () => 0
function storedToken() {
  try { return localStorage.getItem('token') } catch { return null }
}

export const AgentTaskQueue = forwardRef<AgentTaskQueueHandle, Props>(function AgentTaskQueue({ account, documentId }, ref) {
  const generation = useSyncExternalStore(account?.subscribe ?? unsubscribeNothing, account?.getGeneration ?? generationZero)
  return <QueuePane ref={ref} key={generation} account={account} generation={generation} documentId={documentId ?? null} />
})

type Queue = ReturnType<typeof createAgentTaskQueue>
type State = ReturnType<Queue['getSnapshot']>

const QueuePane = forwardRef<AgentTaskQueueHandle, { account?: AccountSession | null; generation: number; documentId: string | null }>(
  function QueuePane({ account, generation, documentId }, ref) {
    const id = useId()
    const root = useRef<HTMLDivElement>(null)
    const [view, setView] = useState<'tasks' | 'settings'>('tasks')
    const [queue] = useState(() => {
      const token = storedToken()
      return createAgentTaskQueue(`agent-queue:${id}`, documentId, () =>
        account ? account.getGeneration() === generation : storedToken() === token)
    })
    const state = useSyncExternalStore(queue.subscribe, queue.getSnapshot)
    const tasks = sortTasks(state.tasks.filter(task => state.scope === 'all' || String(task.documentId ?? '') === documentId))
    const activeCount = state.tasks.filter(task => taskActions(task).cancel).length

    useImperativeHandle(ref, () => ({ reload: queue.reload }), [queue])
    useEffect(() => {
      queue.start()
      const observer = typeof IntersectionObserver === 'undefined' ? undefined : new IntersectionObserver(
        entries => queue.setPaneVisible(entries.some(entry => entry.isIntersecting)),
      )
      if (root.current) observer?.observe(root.current)
      return () => { observer?.disconnect(); queue.stop() }
    }, [queue])
    useEffect(() => { queue.setDocument(documentId) }, [documentId, queue])
    useEffect(() => {
      if (view === 'settings' && state.form.backend === 'ollama' && state.modelList.status === 'idle') void queue.loadModels()
    }, [view, state.form.backend, state.modelList.status, queue])

    return <div ref={root} className="agent-queue">
      <div className="queue-tabs" role="tablist" aria-label="任务队列视图">
        <button id={`${id}-tasks`} type="button" role="tab" aria-selected={view === 'tasks'} aria-controls={`${id}-panel`}
          onClick={() => setView('tasks')}>任务队列{activeCount ? ` ${activeCount}` : ''}</button>
        <button id={`${id}-settings`} type="button" role="tab" aria-selected={view === 'settings'} aria-controls={`${id}-panel`}
          onClick={() => setView('settings')}>规划设置</button>
        <span className="queue-meta">规划：{PLANNER_LABELS[state.settings.backend] ?? state.settings.backend} · 并行 {state.settings.maxParallel}</span>
      </div>
      {state.error && <p role="alert">{state.error}</p>}
      <div id={`${id}-panel`} className="queue-body" role="tabpanel" aria-labelledby={`${id}-${view}`}>
        {view === 'tasks' ? <>
          <div className="queue-filter">
            {documentId && <>
              <label><input type="radio" name={`scope:${id}`} value="document" checked={state.scope === 'document'}
                onChange={() => queue.setScope('document')} /> 当前文档</label>
              <label><input type="radio" name={`scope:${id}`} value="all" checked={state.scope === 'all'}
                onChange={() => queue.setScope('all')} /> 全部</label>
            </>}
            <button type="button" onClick={() => void queue.reload()}>刷新</button>
          </div>
          {state.loaded && !state.canExecute && <p className="muted">当前账号只能查看。提交、取消、重试和重新规划需要本机管理员权限。</p>}
          {state.loaded && !tasks.length && !state.error && <p className="muted">暂无任务。在文档中提交对话后，任务会显示在这里。</p>}
          {!state.loaded && <p className="muted" role="status">正在读取任务队列…</p>}
          {tasks.map(task => <TaskCard key={task.id} task={task} state={state} act={queue.act} />)}
        </> : <PlannerForm state={state} queue={queue} radioName={`planner:${id}`} />}
      </div>
    </div>
  },
)

const actions: Array<[TaskAction, string]> = [['retry', '重试'], ['replan', '重新规划'], ['cancel', '取消']]

function progressText(value: string) {
  try {
    const reply = JSON.parse(value)
    if (reply.summary) return [reply.summary, reply.details].filter(Boolean).join('\n')
  } catch { /* Progress can also be simple text. */ }
  return value
}

function TaskCard({ task, state, act }: { task: AgentTask; state: State; act: Queue['act'] }) {
  const allowed = taskActions(task)
  const options = state.canExecute ? actions.filter(([action]) => allowed[action]) : []
  const dependencies = dependencyText(task, state.tasks)
  const pending = state.pending.has(task.id)
  return <article className={`state-${task.state}`}>
    <div className="task-head"><strong>{task.title || '未命名任务'}</strong><span className="task-state">{stateLabel(task.state)}</span></div>
    <p className="muted">{executorLabel(task.executor)} · {attemptsText(task)} · 更新于 {timeText(task.updatedAt)}</p>
    {task.waitReason && <p className="task-wait">{waitReasonText(task.waitReason)}</p>}
    {dependencies && <p className="muted">依赖：{dependencies}</p>}
    {task.state === 'retry_wait' && task.retryAt && <p className="muted">下次重试 {timeText(task.retryAt)}</p>}
    {task.attentionReason && <p role="alert">{task.attentionReason}</p>}
    {task.error && <p role="alert">{errorText(task.error)}</p>}
    {task.summary && <p>{task.summary}</p>}
    {Boolean(task.sessionId || task.progress || task.attempts?.length) && <details>
      <summary className="muted">会话、进度与尝试记录</summary>
      {task.sessionId && <p>会话 <code>{task.sessionId}</code></p>}
      {task.progress && task.state !== 'completed' && <pre>{progressText(task.progress)}</pre>}
      {Boolean(task.attempts?.length) && <ul>{task.attempts?.map((attempt, index) =>
        <li key={index}>{timeText(attempt.at)} · {attempt.sessionId || '未创建会话'}{attempt.error ? ` · ${errorText(attempt.error)}` : ''}</li>,
      )}</ul>}
    </details>}
    {options.length > 0 && <div className="task-actions">
      {options.map(([action, label]) => <button key={action} type="button" disabled={pending} onClick={() => void act(task, action)}>{label}</button>)}
      {pending && <span className="muted" role="status">处理中…</span>}
    </div>}
    {state.actionErrors[task.id] && <p role="alert">{state.actionErrors[task.id]}</p>}
  </article>
}

const backends: PlannerBackend[] = ['cc', 'codex', 'ollama']

function PlannerForm({ state, queue, radioName }: { state: State; queue: Queue; radioName: string }) {
  const { form, modelList, saving, canExecute, dirty, settingsMessage } = state
  const unlisted = Boolean(form.ollamaModel && !modelList.models.includes(form.ollamaModel))
  return <>
    <form onSubmit={event => { event.preventDefault(); void queue.saveSettings() }}>
      <fieldset disabled={!canExecute || saving}>
        <legend>规划模型</legend>
        {backends.map(backend => <label key={backend}>
          <input type="radio" name={radioName} value={backend} checked={form.backend === backend}
            onChange={() => queue.editSettings({ backend })} /> {PLANNER_LABELS[backend]}
        </label>)}
      </fieldset>
      {form.backend === 'ollama' && <fieldset disabled={!canExecute || saving}>
        <legend>Ollama 模型</legend>
        <div className="model-row">
          <select aria-label="Ollama 模型" value={form.ollamaModel} onChange={event => queue.editSettings({ ollamaModel: event.currentTarget.value })}>
            <option value="">{modelList.defaultModel ? `服务默认（${modelList.defaultModel}）` : '服务默认'}</option>
            {unlisted && <option value={form.ollamaModel}>{form.ollamaModel}{modelList.status === 'ready' ? '（端点未列出）' : ''}</option>}
            {modelList.models.map(model => <option key={model} value={model}>{model}</option>)}
          </select>
          <button type="button" disabled={modelList.status === 'loading'} onClick={() => void queue.loadModels()}>
            {modelList.status === 'loading' ? '读取中…' : '刷新模型'}
          </button>
        </div>
        {modelList.status === 'error' ? <p role="alert">{modelList.error}。已保留当前选择，不会改用其他模型。</p>
          : unlisted && modelList.status === 'ready' && <p role="alert">已保存的模型不在端点列表中，规划将报错而不会自动替换。</p>}
      </fieldset>}
      <label className="parallel">最多并行任务 <input type="number" min="1" max={MAX_PLANNER_PARALLEL}
        value={form.maxParallel || ''} disabled={!canExecute || saving}
        onChange={event => queue.editSettings({ maxParallel: Number(event.currentTarget.value) })} /></label>
      <div className="settings-actions">
        <button type="submit" disabled={!canExecute || saving || !dirty}>{saving ? '正在保存…' : '保存'}</button>
        {dirty && <button type="button" disabled={saving} onClick={queue.resetSettings}>还原</button>}
        {settingsMessage && <span role="status">{settingsMessage}</span>}
      </div>
    </form>
    <p className="muted">规划模型负责拆分与排序任务。每轮执行者在提交时选择。默认规划模型为 Claude Code，可手动选择 Codex 或 Ollama。</p>
    {!canExecute && <p className="muted">仅本机管理员可修改规划设置。</p>}
  </>
}
