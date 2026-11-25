import { createPinia, disposePinia } from 'pinia'
import { createApp, h } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { useNoteStore, type NoteProgramRule } from '@/api/notes'
import { useDockLayout } from '@/components/docking/useDockLayout'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { AccountSession } from '@/features/account/accountSession'
import type { RouteNavigation } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import CalendarNotes from '../../notes/center/CalendarNotes.vue'
import NoteWorkspaceDock from '../../notes/center/NoteWorkspaceDock.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

const tabId = 'chat-data-calendar'
const sourceRules: NoteProgramRule[] = [
  {
    action: 'filter',
    matcher: { kind: 'field', field: 'custom_fields.wechat_daily_source', op: 'eq', value: 'mf:v4_db_storage' },
  },
]

/** The shared calendar and note details still exchange state through Vue injection. */
export async function mountChatCalendar(
  host: HTMLElement,
  account: AccountSession,
  navigation: RouteNavigation,
  fullPath: string,
  signal: AbortSignal,
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }],
  })
  await router.replace(fullPath)
  signal.throwIfAborted()
  router.beforeEach(to => {
    navigation.push(to.fullPath)
    return false
  })

  const pinia = createPinia()
  const app = createApp({
    setup() {
      const dock = useDockLayout('codeyun.chat-data.dock', [
        { id: 'details', title: '节点正文', icon: 'document', position: 'right' },
      ])
      useNoteStore().ensureVirtualTab({ id: tabId, label: '聊天数据', type: 'calendar', closable: false })
      return () => h(NoteWorkspaceDock, { dock, activeTabId: tabId }, {
        default: () => h(CalendarNotes, {
          tabId,
          active: true,
          allowCreate: false,
          lifecycleSignal: signal,
          showLingnetWorkload: false,
          dataFilterRules: sourceRules,
          fixedViewFilterRules: sourceRules,
        }),
      })
    },
  })
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.use(pinia)
  app.use(router)
  app.mount(host)
  return () => {
    app.unmount()
    disposePinia(pinia)
  }
}
