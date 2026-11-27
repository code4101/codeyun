import { createApp, defineAsyncComponent, h, shallowRef } from 'vue'
import { contextMenuDirective } from '@/directives/contextMenu'
import { API_KEY, createApi } from '@lingnet/api'
import { useCategories } from '@lingnet/chat/feedback'
import { SESSION_DOCUMENT_PANELS } from '@lingnet/sessionDocumentPanels'
import { UI_FEEDBACK } from '@lingnet/uiFeedback'
import { sessionDocumentPanels } from './mountSessionDocumentPanels'
import { sessionAuxiliaryPanels } from './mountSessionAuxiliaryPanels'
import { conversationPanels } from './mountConversationPanels'
import { chatWorkspaceView } from './mountChatWorkspace'
import { sessionDock } from './mountSessionDock'
import { createLingnetUiFeedback } from './lingnetUiFeedback'
import type { LingnetHostApi } from './lingnetHostApi'
import '@/directives/contextMenu.css'

export interface LingnetPanelsState {
  active: boolean
  hash: string
}

export function mountLingnetPanels(
  host: HTMLElement,
  api: LingnetHostApi,
  signal: AbortSignal,
  initial: LingnetPanelsState,
  navigateHash: (hash: string, replace: boolean) => void,
) {
  const state = shallowRef(initial)
  const uiFeedback = createLingnetUiFeedback(signal)
  const Sessions = defineAsyncComponent(() => import('./mountSessionsWorkspace').then(module => module.sessionsWorkspaceView(signal)))
  const app = createApp({ render() {
    const { active, hash } = state.value
    return h('section', { class: 'lingnet-panel', hidden: !active }, [h(Sessions, { active, routeHash: hash, onNavigate: navigateHash })])
  } })
  const chatApi = { ...createApi(api.binding), ...api }
  app.provide(API_KEY, chatApi)
  app.provide(UI_FEEDBACK, uiFeedback)
  app.provide(SESSION_DOCUMENT_PANELS, {
    ...sessionDocumentPanels(api, signal), ...sessionAuxiliaryPanels(api, signal), ...conversationPanels(chatApi, signal, api.getUserId),
    sessionDock: sessionDock(signal),
    chatView: chatWorkspaceView(signal),
  })
  app.directive('context-menu', contextMenuDirective)
  app.mount(host)
  const unsubscribe = api.subscribeFeedbackCategories(() => {
    void app.runWithContext(() => useCategories().reload()).catch(() => {})
  })
  return {
    update: (next: LingnetPanelsState) => { if (!signal.aborted) state.value = next },
    unmount: () => { unsubscribe(); uiFeedback.dispose(); app.unmount() },
  }
}
