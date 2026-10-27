import { onBeforeUnmount, ref, watch } from 'vue'
import { publishDocumentAgentStatus } from '../../../components/rich-text/documentAgentStatus'

export type AgentRequest = (id: string, path?: string, method?: string, body?: unknown) => Promise<any>

export const agentTime = (seconds?: number) => seconds ? new Date(seconds * 1000).toLocaleString('zh-CN', { hour12: false }) : '—'

/** Polls one graph's Agent state; the settings and task log windows share it without sharing UI. */
export function useGraphAgentState(props: { documentId: string; request: AgentRequest }, onHydrate?: (state: any) => void) {
  const state = ref<any>(null), error = ref(''), busy = ref(false)
  let disposed = false, timer: number | undefined, generation = 0, hydrated = false
  async function load() {
    const id = props.documentId, requestGeneration = generation
    try {
      const result = await props.request(id)
      if (disposed || id !== props.documentId || requestGeneration !== generation) return
      state.value = result
      publishDocumentAgentStatus(id, result.tasks ?? [])
      if (!hydrated) { onHydrate?.(result); hydrated = true }
      error.value = ''
    } catch (e) { if (!disposed && requestGeneration === generation) error.value = String(e) }
    finally { if (!disposed && requestGeneration === generation) { clearTimeout(timer); timer = window.setTimeout(() => void load(), 2500) } }
  }
  watch(() => props.documentId, () => { generation++; clearTimeout(timer); hydrated = false; state.value = null; void load() }, { immediate: true })
  onBeforeUnmount(() => { disposed = true; clearTimeout(timer) })
  async function action(path: string, method = 'POST', body: unknown = {}) {
    busy.value = true
    try {
      await props.request(props.documentId, path, method, body)
      clearTimeout(timer); await load()
    } catch (e) { error.value = String(e) }
    finally { busy.value = false }
  }
  return { state, error, busy, action }
}
