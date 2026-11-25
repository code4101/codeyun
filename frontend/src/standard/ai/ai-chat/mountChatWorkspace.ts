import { createPinia, disposePinia } from 'pinia'
import { createApp, h } from 'vue'
import type { AccountSession } from '@/features/account/accountSession'
import { accountSessionKey } from '@/store/userStore'
import ChatWorkspace from './ChatWorkspace.vue'
import type { ChatWorkspaceActions, ChatWorkspaceSnapshot } from './workspaceContract'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountChatWorkspace(
  host: HTMLElement,
  historyHost: HTMLElement,
  account: AccountSession,
  signal: AbortSignal,
  update: (snapshot: ChatWorkspaceSnapshot, actions: ChatWorkspaceActions) => void,
) {
  const pinia = createPinia()
  const owner = account.getSnapshot().user?.id ?? 'anonymous'
  const app = createApp({ render: () => h(ChatWorkspace, { historyHost, owner, signal, update }) })
  app.provide(accountSessionKey, account)
  app.use(pinia)
  app.mount(host)
  return () => { app.unmount(); disposePinia(pinia) }
}
