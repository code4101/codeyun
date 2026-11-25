import { agentTaskAction, listAgentTasks, listPlannerModels, savePlannerSettings } from '@/api/agentTasks'
import axios from 'axios'
import { publishDocumentAgentStatus } from '@/components/rich-text/documentAgentStatus'
import {
  DEFAULT_PLANNER_SETTINGS, requestErrorText, taskActions, type AgentTask, type PlannerSettings,
} from './agentTaskModel'

export const AGENT_QUEUE_POLL_MS = 4000
export const MAX_PLANNER_PARALLEL = 8
export type TaskAction = 'retry' | 'cancel' | 'replan'

type Scope = 'all' | 'document'

interface QueueState {
  scope: Scope
  tasks: readonly AgentTask[]
  canExecute: boolean
  loaded: boolean
  error: string
  pending: ReadonlySet<string>
  actionErrors: Readonly<Record<string, string>>
  settings: PlannerSettings
  form: PlannerSettings
  dirty: boolean
  saving: boolean
  settingsMessage: string
  modelList: {
    status: 'idle' | 'loading' | 'ready' | 'error'
    models: string[]
    defaultModel: string
    error: string
  }
}

/** One queue surface. Scope changes cancel its reads and the account fence rejects stale responses. */
export function createAgentTaskQueue(source: string, initialDocument: string | null, currentAccount: () => boolean) {
  let state: QueueState = {
    scope: initialDocument ? 'document' : 'all', tasks: [], canExecute: false, loaded: false,
    error: '', pending: new Set(), actionErrors: {}, settings: { ...DEFAULT_PLANNER_SETTINGS },
    form: { ...DEFAULT_PLANNER_SETTINGS }, dirty: false, saving: false, settingsMessage: '',
    modelList: { status: 'idle', models: [], defaultModel: '', error: '' },
  }
  const listeners = new Set<() => void>()
  let documentId = initialDocument
  let mounted = false
  let lifetime = 0
  let settingsEpoch = 0
  let scopeEpoch = 0
  let paneVisible = true
  let timer: ReturnType<typeof setTimeout> | undefined
  let read: AbortController | undefined
  let modelRead: AbortController | undefined

  function change(patch: Partial<QueueState>) {
    state = { ...state, ...patch }
    for (const listener of listeners) listener()
  }

  const live = () => mounted && currentAccount()
  const visible = () => paneVisible && document.visibilityState === 'visible'
  const stillMounted = (epoch: number) => live() && epoch === lifetime

  function schedule() {
    clearTimeout(timer)
    if (live() && visible()) timer = setTimeout(() => { void reload() }, AGENT_QUEUE_POLL_MS)
  }

  async function reload() {
    if (!live()) return
    clearTimeout(timer)
    read?.abort()
    const request = new AbortController()
    read = request
    const current = () => live() && read === request && !request.signal.aborted
    const epoch = settingsEpoch
    try {
      const result = await listAgentTasks(state.scope === 'document' ? documentId : null, request.signal)
      if (!current()) return
      const settings = !state.saving && epoch === settingsEpoch ? result.settings : state.settings
      change({ tasks: result.tasks, canExecute: result.canExecute, error: '', loaded: true, settings,
        form: state.dirty || state.saving ? state.form : { ...settings } })
      publishDocumentAgentStatus(source, result.tasks.flatMap(task => task.conversationId && task.roundId ? [{
        conversationId: task.conversationId, roundId: task.roundId, state: task.state, recoveryScheduled: task.recoveryScheduled,
      }] : []))
    } catch (reason) {
      if (!current()) return
      const status = axios.isAxiosError(reason) ? reason.response?.status : undefined
      if (status === 401 || status === 403) {
        change({ tasks: [], canExecute: false })
        publishDocumentAgentStatus(source, [])
      }
      change({ error: requestErrorText(reason, '读取任务队列失败'), loaded: true })
    } finally {
      if (current()) {
        read = undefined
        schedule()
      }
    }
  }

  function onVisibility() {
    if (live() && visible()) void reload()
    else schedule()
  }

  function start() {
    if (mounted) return
    mounted = true
    lifetime += 1
    paneVisible = true
    document.addEventListener('visibilitychange', onVisibility)
    onVisibility()
  }

  function stop() {
    if (!mounted) return
    mounted = false
    clearTimeout(timer)
    read?.abort()
    modelRead?.abort()
    modelRead = undefined
    document.removeEventListener('visibilitychange', onVisibility)
    publishDocumentAgentStatus(source, [])
  }

  function setPaneVisible(value: boolean) {
    if (paneVisible === value) return
    paneVisible = value
    onVisibility()
  }

  function selectScope(scope: Scope) {
    scopeEpoch += 1
    read?.abort()
    change({ scope, tasks: [], loaded: false, error: '', actionErrors: {} })
    publishDocumentAgentStatus(source, [])
    onVisibility()
  }

  function setDocument(next: string | null) {
    if (documentId === next) return
    documentId = next
    if (state.scope === 'document') selectScope(next ? 'document' : 'all')
  }

  function setScope(scope: Scope) {
    if (state.scope !== scope && (scope === 'all' || documentId)) selectScope(scope)
  }

  async function act(task: AgentTask, action: TaskAction) {
    if (!live() || !state.canExecute || !taskActions(task)[action] || state.pending.has(task.id)) return
    if (!state.tasks.some(item => item.id === task.id && item.version === task.version)) return
    const epoch = lifetime
    const scope = scopeEpoch
    const actionErrors = { ...state.actionErrors }
    delete actionErrors[task.id]
    change({ pending: new Set(state.pending).add(task.id), actionErrors })
    try {
      const updated = await agentTaskAction(task.id, action, task.version)
      if (stillMounted(epoch) && scope === scopeEpoch) {
        change({ tasks: state.tasks.map(item => item.id === updated.id ? updated : item) })
      }
    } catch (reason) {
      if (stillMounted(epoch) && scope === scopeEpoch) {
        change({ actionErrors: { ...state.actionErrors, [task.id]: requestErrorText(reason, '操作失败') } })
      }
    } finally {
      if (stillMounted(epoch)) {
        const pending = new Set(state.pending)
        pending.delete(task.id)
        change({ pending })
        await reload()
      }
    }
  }

  async function loadModels() {
    if (!live() || modelRead) return
    const request = new AbortController()
    modelRead = request
    const current = () => live() && modelRead === request && !request.signal.aborted
    change({ modelList: { ...state.modelList, status: 'loading', error: '' } })
    try {
      const result = await listPlannerModels(request.signal)
      if (current()) change({ modelList: { ...result, status: 'ready', error: '' } })
    } catch (reason) {
      if (current()) change({ modelList: { ...state.modelList, status: 'error',
        error: requestErrorText(reason, '读取 Ollama 模型失败') } })
    } finally {
      if (modelRead === request) modelRead = undefined
    }
  }

  function editSettings(patch: Partial<PlannerSettings>) {
    if (!live() || !state.canExecute || state.saving) return
    change({ form: { ...state.form, ...patch }, dirty: true, settingsMessage: '' })
  }

  async function saveSettings() {
    if (!live() || !state.canExecute || !state.dirty || state.saving) return
    const epoch = lifetime
    settingsEpoch += 1
    const maxParallel = Math.min(MAX_PLANNER_PARALLEL, Math.max(1, Math.round(Number(state.form.maxParallel) || 1)))
    change({ saving: true, settingsMessage: '' })
    try {
      const settings = await savePlannerSettings({ ...state.form, maxParallel })
      if (stillMounted(epoch)) change({ settings, form: { ...settings }, dirty: false, settingsMessage: '已保存' })
    } catch (reason) {
      if (stillMounted(epoch)) change({ settingsMessage: requestErrorText(reason, '保存失败') })
    } finally {
      if (stillMounted(epoch)) {
        settingsEpoch += 1
        change({ saving: false })
        await reload()
      }
    }
  }

  function resetSettings() {
    if (!state.saving) change({ form: { ...state.settings }, dirty: false, settingsMessage: '' })
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    start, stop, reload, setDocument, setPaneVisible, setScope, act, loadModels, editSettings, saveSettings, resetSettings,
  }
}
