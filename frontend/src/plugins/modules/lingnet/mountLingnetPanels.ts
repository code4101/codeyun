import { createApi } from '@lingnet/apiClient'
import { getFeedbackCategories } from '@lingnet/chat/feedbackState'
import { createLingnetUiFeedback } from './lingnetUiFeedback'
import type { LingnetHostApi } from './lingnetHostApi'
import '@/directives/contextMenu.css'

export interface LingnetPanelsState {
  active: boolean
  hash: string
}

export async function mountLingnetPanels(
  host: HTMLElement,
  api: LingnetHostApi,
  signal: AbortSignal,
  initial: LingnetPanelsState,
  navigateHash: (hash: string, replace: boolean) => void,
) {
  const { mountSessionsWorkspace } = await import('./mountSessionsWorkspace')
  signal.throwIfAborted()
  const uiFeedback = createLingnetUiFeedback(signal)
  const chatApi = { ...createApi(api.binding), ...api }
  const workspace = mountSessionsWorkspace(host, initial, { api, chatApi, uiFeedback, signal, navigateHash })
  const unsubscribe = api.subscribeFeedbackCategories(() => {
    void getFeedbackCategories(chatApi).reload().catch(() => {})
  })
  return {
    update: (next: LingnetPanelsState) => { if (!signal.aborted) workspace.update(next) },
    unmount() {
      unsubscribe()
      uiFeedback.dispose()
      workspace.unmount()
    },
  }
}
