import { API_KEY, createApi } from '@lingnet/api'
import { createChatAttachmentsApi } from '@lingnet/chatAttachmentsApi'
import ChatView from '@lingnet/chat/ChatView.vue'
import type { MessageAction, MessageActionRequest } from '@lingnet/chat/messageActions'
import { SESSION_DOCUMENT_PANELS } from '@lingnet/sessionDocumentPanels'
import { createApp, h, provide, shallowRef, type InjectionKey } from 'vue'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { AccountSession } from '@/features/account/accountSession'
import { createLingnetBinding } from '@/plugins/modules/lingnet/lingnetBinding'
import { conversationPanels } from '@/plugins/modules/lingnet/mountConversationPanels'
import type { PaperChatSession, PaperChatSnapshot } from './paperChatSession'
import '@/directives/contextMenu.css'
import 'element-plus/theme-chalk/base.css'

function createPaperChatApi(account: AccountSession, signal: AbortSignal) {
  const binding = createLingnetBinding(account, signal)
  return { ...createApi(binding), ...createChatAttachmentsApi(binding, signal) }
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

/** Adapts Lingnet's shared conversation renderer to the React paper panel. */
export function mountPaperReading(
  host: HTMLElement,
  account: AccountSession,
  session: PaperChatSession,
  initial: ViewProps,
  signal: AbortSignal,
) {
  signal.throwIfAborted()
  const api = createPaperChatApi(account, signal)

  const props = shallowRef(initial)
  const chat = shallowRef<ConversationView | null>(null)
  const app = createApp({
    setup() {
      provide(API_KEY, api)
      return () => {
        const { state, actions, onAction, onDrag } = props.value
        if (!state.info) return null
        return h(ChatView, {
          ref: chat, key: state.revision, info: state.info, sessionId: state.selection.id,
          cwd: state.cwd, embedded: true, messageActions: actions,
          onMessageAction: onAction, onMessageActionDrag: onDrag, onSession: session.register, onChanged: session.refresh,
        })
      }
    },
  })
  // The shared chat consumes these slots independently. Paper has no session sidebar.
  app.provide(SESSION_DOCUMENT_PANELS as InjectionKey<ReturnType<typeof conversationPanels>>,
    conversationPanels(api, signal, () => account.getSnapshot().user?.id))
  app.directive('context-menu', contextMenuDirective)
  app.mount(host)
  return {
    update(next: ViewProps) { props.value = next },
    quote(text: string, source: string) { void chat.value?.addQuote({ text: text.slice(0, 4000), source }) },
    unmount() { app.unmount() },
  }
}
