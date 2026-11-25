import api from '@/api'
import { normalizeNote, type NoteNode } from '@/api/noteModel'
import {
  DEFAULT_PLANNER_SETTINGS, submitWithStableKey,
  type AgentTask, type AgentTaskList, type PlannerModels, type PlannerSettings, type SubmitDraftBody,
} from '@/features/agent-tasks/agentTaskModel'

/** Owner-global agent task pool. Contract: /api/agent-tasks (backend task_pool). */
const base = '/agent-tasks'

export async function listAgentTasks(documentId?: string | number | null, signal?: AbortSignal): Promise<AgentTaskList> {
  const { data } = await api.get(`${base}/`, { signal, params: documentId != null && documentId !== '' ? { documentId: String(documentId) } : {} })
  return {
    tasks: Array.isArray(data?.tasks) ? data.tasks : [],
    settings: { ...DEFAULT_PLANNER_SETTINGS, ...(data?.settings ?? {}) },
    canExecute: data?.canExecute === true,
  }
}
export async function getAgentTask(taskId: string): Promise<AgentTask> {
  const { data } = await api.get(`${base}/${encodeURIComponent(taskId)}`)
  return data.task
}
/** Explicit draft submission; the stable key is the draft id (see agentTaskModel). */
/** `document` is null when an idempotent replay finds it unreadable; the task still exists. */
export async function submitConversationDraft(body: SubmitDraftBody): Promise<{ task: AgentTask | null; document: NoteNode | null }> {
  return submitWithStableKey(body, async payload => {
    const { data } = await api.post(`${base}/submit`, payload, { timeout: 30000 })
    return { task: data?.task ?? null, document: data?.document ? normalizeNote(data.document) : null }
  })
}
export async function getPlannerSettings(): Promise<PlannerSettings> {
  const { data } = await api.get(`${base}/planner-settings`)
  return { ...DEFAULT_PLANNER_SETTINGS, ...data }
}
export async function savePlannerSettings(settings: PlannerSettings): Promise<PlannerSettings> {
  const { data } = await api.put(`${base}/planner-settings`, {
    backend: settings.backend, ollamaModel: settings.ollamaModel, maxParallel: settings.maxParallel,
  })
  return { ...DEFAULT_PLANNER_SETTINGS, ...data }
}
export async function listPlannerModels(signal?: AbortSignal): Promise<PlannerModels> {
  const { data } = await api.get(`${base}/planner-models`, { signal, timeout: 20000 })
  return { models: Array.isArray(data?.models) ? data.models : [], defaultModel: String(data?.defaultModel ?? '') }
}
export async function agentTaskAction(taskId: string, action: 'retry' | 'cancel' | 'replan', expectedVersion?: number): Promise<AgentTask> {
  const { data } = await api.post(`${base}/${encodeURIComponent(taskId)}/${action}`, expectedVersion == null ? {} : { expectedVersion })
  return data.task
}
