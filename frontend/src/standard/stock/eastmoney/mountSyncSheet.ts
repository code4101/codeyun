import { createPinia, disposePinia } from 'pinia'
import { createApp, h, shallowRef, watch } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import NoteSheetWorkspace from '../../notes/components/NoteSheetWorkspace.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export interface SyncSheetProps {
  workbookId: number
  sheetId: number
  emptyText: string
}

/** Keep Vue and the grid runtime behind the first available workbook tab. */
export async function mountSyncSheet(
  host: HTMLElement,
  props: SyncSheetProps,
  { account, navigation, route }: ReactRouteServices,
  signal: AbortSignal,
  onSettingsDenied: () => void,
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }],
  })
  await router.replace(route.fullPath)
  signal.throwIfAborted()
  // The workbook uses router injection for its login and return actions.
  router.beforeEach(to => {
    navigation.push(to.fullPath)
    return false
  })

  const editor = shallowRef<InstanceType<typeof NoteSheetWorkspace> | null>(null)
  const pinia = createPinia()
  const loaded = shallowRef(false)
  let pendingSettings = false
  function openPendingSettings() {
    if (!pendingSettings || !loaded.value || signal.aborted || !editor.value || editor.value.isLoading) return
    pendingSettings = false
    if (editor.value.canEditConfig) editor.value.openSheetSettings()
    else onSettingsDenied()
  }
  const app = createApp({ render: () => h(NoteSheetWorkspace, {
    ...props, ref: editor, class: 'eastmoney-sheet-workspace', defaultHeightMode: 'content', showSheetMenu: false,
    onSheetSync() { loaded.value = true },
  }) })
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.use(pinia)
  app.use(router)
  app.mount(host)
  const stopWatching = watch([loaded, () => editor.value?.isLoading], openPendingSettings, { flush: 'post' })
  return {
    openSettings() {
      pendingSettings = true
      openPendingSettings()
    },
    dispose() {
      stopWatching()
      app.unmount()
      disposePinia(pinia)
    },
  }
}
