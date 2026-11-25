import { createPinia, disposePinia } from 'pinia'
import { createApp, h, shallowRef } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { ElLoading } from 'element-plus'
import { contextMenuDirective } from '@/directives/contextMenu'
import { accountSessionKey } from '@/store/userStore'
import type { AccountSession } from '@/features/account/accountSession'
import type { RouteNavigation } from '@/router/reactRoute'
import type { GraphWorkspaceChrome, GraphWorkspaceHandle } from './workspaceChrome'
import GraphWorkspace from './GraphWorkspace.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export async function mountGraphWorkspace(element: HTMLElement, account: AccountSession, navigation: RouteNavigation,
  initialPath: string, signal: AbortSignal, report: (state: GraphWorkspaceChrome) => void,
): Promise<GraphWorkspaceHandle> {
  const placeholder = { render: () => null }
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/notes/project-graph', name: 'ProjectGraphPlayground', meta: { supportsContentOnly: true }, component: placeholder },
    { path: '/:pathMatch(.*)*', component: placeholder },
  ] })
  const replace = router.replace.bind(router)
  await replace(initialPath)
  signal.throwIfAborted()
  const workspace = shallowRef<{ prepareNavigation: () => Promise<boolean>; synchronizeDocument: () => Promise<void> } | null>(null)
  let forwarded = ''
  router.replace = async location => {
    if (signal.aborted) return
    const failure = await replace(location)
    if (!signal.aborted && !failure) {
      forwarded = router.currentRoute.value.fullPath
      navigation.replace(forwarded)
    }
    return failure
  }

  const pinia = createPinia()
  const app = createApp({ render: () => h(GraphWorkspace, { ref: workspace, signal, report }) })
  app.use(pinia)
  app.use(router)
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(element)
  return {
    async prepareNavigation(path) {
      if (path === forwarded) { forwarded = ''; return true }
      const target = router.resolve(path)
      const current = router.currentRoute.value
      if (target.path === current.path && target.query.doc === current.query.doc) return true
      return await workspace.value?.prepareNavigation() ?? true
    },
    async setLocation(path) {
      if (signal.aborted || path === router.currentRoute.value.fullPath) return
      await replace(path)
      if (!signal.aborted) await workspace.value?.synchronizeDocument()
    },
    unmount() { app.unmount(); disposePinia(pinia) },
  }
}
