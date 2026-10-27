/** Presentation-only task signals. They never enter document content/history. */
export interface DocumentAgentStatus {
  conversationId: string
  roundId: string
  state: string
  recoveryScheduled?: boolean
}
const sources = new Map<string, DocumentAgentStatus[]>()
const listeners = new Set<(tasks: DocumentAgentStatus[]) => void>()
export function publishDocumentAgentStatus(source: string, tasks: DocumentAgentStatus[]) {
  sources.set(source, tasks.filter(task => !!task.conversationId && !!task.roundId).map(task => ({
    conversationId: task.conversationId, roundId: task.roundId, state: task.state,
    recoveryScheduled: !!task.recoveryScheduled,
  })))
  const all = [...sources.values()].flat()
  for (const listener of listeners) listener(all)
}
export function subscribeDocumentAgentStatus(listener: (tasks: DocumentAgentStatus[]) => void) {
  listeners.add(listener)
  listener([...sources.values()].flat())
  return () => { listeners.delete(listener) }
}
