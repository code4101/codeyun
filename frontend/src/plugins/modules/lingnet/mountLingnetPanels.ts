import { ElLoading } from 'element-plus'
import { createApp, defineAsyncComponent, h, shallowRef } from 'vue'
import { contextMenuDirective } from '@/directives/contextMenu'
import { API_KEY, createApi } from '@lingnet/api'
import { useCategories } from '@lingnet/chat/feedback'
import { MARKDOWN_EDITOR } from '@lingnet/markdownEditing'
import { SESSION_DOCUMENT_PANELS } from '@lingnet/sessionDocumentPanels'
import { sessionDocumentPanels } from './mountSessionDocumentPanels'
import { sessionAuxiliaryPanels } from './mountSessionAuxiliaryPanels'
import { conversationPanels } from './mountConversationPanels'
import type { LingnetHostApi } from './lingnetHostApi'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

const Sessions = defineAsyncComponent(() => import('@lingnet/SessionsPanel.vue'))
const editor = defineAsyncComponent(() => import('@/components/VuePlateEditorHost'))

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
  const app = createApp({ render() {
    const { active, hash } = state.value
    return h('section', { class: 'lingnet-panel', hidden: !active }, [h(Sessions, { active, routeHash: hash, onNavigate: navigateHash })])
  } })
  app.provide(API_KEY, { ...createApi(api.binding), ...api })
  app.provide(MARKDOWN_EDITOR, editor)
  app.provide(SESSION_DOCUMENT_PANELS, {
    ...sessionDocumentPanels(api, signal), ...sessionAuxiliaryPanels(api, signal), ...conversationPanels(api, signal),
  })
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  const unsubscribe = api.subscribeFeedbackCategories(() => {
    void app.runWithContext(() => useCategories().reload()).catch(() => {})
  })
  return {
    update: (next: LingnetPanelsState) => { if (!signal.aborted) state.value = next },
    unmount: () => { unsubscribe(); app.unmount() },
  }
}
