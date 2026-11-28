import type { LingnetApi } from '@lingnet/apiClient'
import { createChatSession, type ChatSessionEnvironment, type ChatViewEmit, type ChatViewProps } from '@lingnet/chat/chatSessionController'
import type { MessageExcerpts } from '@lingnet/chat/messageItemState'
import type { LingnetUiFeedback } from '@lingnet/uiFeedbackTypes'
import { createWorkspaceState } from '@/utils/workspaceState'
import { createChatWorkspace } from './LingnetChatWorkspace'
import type { lingnetPortalBatch } from './lingnetPortalBatch'

interface ChatPaneOptions {
  api: LingnetApi
  uiFeedback: LingnetUiFeedback
  signal: AbortSignal
  batch: ReturnType<typeof lingnetPortalBatch>
  getUserId(): number | undefined
  emit: ChatViewEmit
}

/** List optional fields so that updating a retained pane can also clear them. */
function chatProps(props: ChatViewProps) {
  const { info, sessionId, draftId, draftFolder, child, runId, cwd, embedded, defaults, readonly, messageActions } = props
  return { info, sessionId, draftId, draftFolder, child, runId, cwd, embedded, defaults, readonly, messageActions }
}

/** The host owns selection. Each pane owns its subscriptions and waits for React to commit before measuring. */
export function mountReactChatPane(host: HTMLElement, initial: ChatViewProps, options: ChatPaneOptions, excerpts?: MessageExcerpts) {
  const { api, uiFeedback, signal, getUserId, batch } = options
  const scope = createWorkspaceState()
  const props = scope.record(chatProps(initial))
  const excerptView = scope.cell(excerpts)
  const mountHandlers: Array<() => void> = []
  const activateHandlers: Array<() => void> = []
  const deactivateHandlers: Array<() => void> = []
  const disposeHandlers: Array<() => void> = []
  let active = false
  let disposed = false

  const emit: ChatViewEmit = (...event) => { if (!disposed && !signal.aborted) options.emit(...event) }
  const afterRender = async () => {
    await scope.afterUpdate()
    await batch.afterCommit()
  }
  const watchSource = ((...args: Parameters<ChatSessionEnvironment['watch']>) => {
    const [source, changed, options] = args
    let immediate = options?.immediate
    return scope.watch(source, (value, previous, onCleanup) => {
      const old = immediate ? undefined : previous
      immediate = false
      changed(value, old, onCleanup)
    }, { ...options, phase: options?.flush === 'post' ? 'afterRender' : options?.flush })
  }) as ChatSessionEnvironment['watch']
  const environment: ChatSessionEnvironment = {
    api, uiFeedback, ref: scope.deepCell, shallowRef: scope.cell, computed: scope.computed, watch: watchSource,
    onMounted: callback => { mountHandlers.push(callback) },
    onActivated: callback => { activateHandlers.push(callback) },
    onDeactivated: callback => { deactivateHandlers.push(callback) },
    onBeforeUnmount: callback => { disposeHandlers.push(callback) },
    nextTick: afterRender, afterTranscriptRender: afterRender,
  }
  const chat = createChatSession(props, emit, environment)
  const workspace = createChatWorkspace(props, chat, environment, {
    api, uiFeedback, signal, getUserId, emit, excerpts: () => excerptView.value ?? null,
  })
  scope.watchEffect(() => batch.set(host, workspace.render()))
  mountHandlers.forEach(callback => callback())

  return {
    handle: { appendText: chat.appendText, addQuote: chat.addQuote, jumpToMessage: chat.jumpToMessage },
    update(next: ChatViewProps, excerpts?: MessageExcerpts) {
      Object.assign(props, chatProps(next))
      excerptView.value = excerpts
    },
    activate() {
      if (active || disposed) return
      active = true
      activateHandlers.forEach(callback => callback())
    },
    deactivate() {
      if (!active || disposed) return
      active = false
      deactivateHandlers.forEach(callback => callback())
    },
    dispose() {
      if (disposed) return
      disposed = true
      workspace.dispose()
      disposeHandlers.forEach(callback => callback())
      scope.dispose()
      batch.remove(host)
    },
  }
}
