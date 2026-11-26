import { API_KEY, createApi } from '@lingnet/api'
import ChatView from '@lingnet/chat/ChatView.vue'
import SessionPicker from '@lingnet/SessionPicker.vue'
import type { MessageAction, MessageActionRequest } from '@lingnet/chat/messageActions'
import { createPinia, disposePinia } from 'pinia'
import { createApp, h, provide, shallowRef, type CSSProperties } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { http, readStoredToken } from '@/api/httpErrors'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import type { PaperChatSession, PaperChatSnapshot } from './paperChatSession'
import '@/directives/contextMenu.css'

export function createPaperChatApi() {
  return createApi({ http, authHeaders: () => ({ Authorization: `Bearer ${readStoredToken()}` }) })
}

interface ConversationView {
  addQuote(quote: { text: string; source: string }): Promise<void>
}

interface ViewProps {
  state: PaperChatSnapshot
  actions: MessageAction[]
  onAction(request: MessageActionRequest): void
  onDrag(request: MessageActionRequest | null): void
}

const headerStyle: CSSProperties = { padding: '6px', borderBottom: '1px solid #f3f4f6' }

/** Adapts only Lingnet's shared conversation renderer and selector to the React paper panel. */
export async function mountPaperReading(
  host: HTMLElement,
  { account, route, navigation }: ReactRouteServices,
  api: ReturnType<typeof createPaperChatApi>,
  session: PaperChatSession,
  initial: ViewProps,
  signal: AbortSignal,
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }],
  })
  await router.replace(route.fullPath)
  signal.throwIfAborted()
  router.beforeEach(to => {
    navigation.push(to.fullPath)
    return false
  })

  const props = shallowRef(initial)
  const chat = shallowRef<ConversationView | null>(null)
  const app = createApp({
    setup() {
      provide(API_KEY, api)
      return () => {
        const { state, actions, onAction, onDrag } = props.value
        if (!state.info) return null
        return [
          h('header', { style: headerStyle }, h(SessionPicker, {
            groups: state.groups, backends: state.backends, newAi: state.selection.ai,
            value: state.selection.id ? `${state.selection.ai}/${state.selection.id}` : '',
            onPick: session.pick, onNew: session.startNew,
          })),
          h('div', { class: 'paper-lingnet-conversation' }, h(ChatView, {
            ref: chat, key: state.revision, info: state.info, sessionId: state.selection.id,
            cwd: state.cwd, embedded: true, messageActions: actions,
            onMessageAction: onAction, onMessageActionDrag: onDrag, onSession: session.register, onChanged: session.refresh,
          })),
        ]
      }
    },
  })
  const pinia = createPinia()
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.use(pinia)
  app.use(router)
  app.mount(host)
  return {
    update(next: ViewProps) { props.value = next },
    quote(text: string, source: string) { void chat.value?.addQuote({ text: text.slice(0, 4000), source }) },
    unmount() { app.unmount(); disposePinia(pinia) },
  }
}
