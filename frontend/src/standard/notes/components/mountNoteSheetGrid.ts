import { createPinia, disposePinia } from 'pinia'
import { createApp, h, shallowRef } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import NoteSheetWorkspace from './NoteSheetWorkspace.vue'
import type { NoteSheetGridEvents, NoteSheetGridHandle, NoteSheetGridProps } from './noteSheetGridContract'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

/** The shared grid owns cell edits, drafts, undo and acknowledged server saves. */
export async function mountNoteSheetGrid(
  host: HTMLElement,
  props: NoteSheetGridProps,
  events: NoteSheetGridEvents,
  { account, navigation, route }: ReactRouteServices,
  navigate: (path: string) => void,
  signal: AbortSignal,
) {
  const history = createMemoryHistory()
  const router = createRouter({ history, routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }] })
  try {
    await router.replace(route.fullPath)
    signal.throwIfAborted()
  } catch (error) {
    history.destroy()
    throw error
  }
  let syncingLocation = false
  router.beforeEach(to => {
    if (syncingLocation) return true
    navigate(navigation.resolve(to.fullPath))
    return false
  })
  const sheet = shallowRef(props)
  const editor = shallowRef<InstanceType<typeof NoteSheetWorkspace> | null>(null)
  const pinia = createPinia()
  const app = createApp({ render: () => h(NoteSheetWorkspace, {
    ...sheet.value, ...events, ref: editor, defaultHeightMode: 'fill', runtimeHeightMode: 'fill',
  }) })
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.use(pinia)
  app.use(router)
  app.mount(host)
  const handle: NoteSheetGridHandle = {
    async flush() { await editor.value?.flush() },
    async rename(title) {
      if (!editor.value || editor.value.isLoading) throw new Error('工作表正在加载，请稍后重试')
      await editor.value.renameWorksheetTitle(title)
    },
    configure() { if (editor.value?.canEditConfig) editor.value.openSheetSettings() },
    definedNames() { if (editor.value?.canEditConfig) void editor.value.openDefinedNamesDialog() },
    hideEmptyColumns() { if (editor.value?.canEditConfig) editor.value.hideEmptyColumns() },
    detectOptionFilters() { if (editor.value?.canEditConfig) editor.value.detectAndSetOptionFilters() },
  }
  return {
    ...handle,
    update(props: NoteSheetGridProps, fullPath: string) {
      sheet.value = props
      if (router.currentRoute.value.fullPath !== fullPath) {
        syncingLocation = true
        void router.replace(fullPath).finally(() => { syncingLocation = false })
      }
    },
    dispose() {
      app.unmount()
      disposePinia(pinia)
      history.destroy()
    },
  }
}
