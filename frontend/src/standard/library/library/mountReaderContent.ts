import { createPinia, disposePinia } from 'pinia'
import { createApp, h, shallowReactive, shallowRef } from 'vue'
import { createMemoryHistory, createRouter, routeLocationKey, routerKey, type RouteLocationRaw } from 'vue-router'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import ReaderDocumentHost from './ReaderDocumentHost.vue'
import type { ReaderWorkspaceController } from './createReaderWorkspace'
import { createReaderWorkspaceVueView, readerWorkspaceKey } from './useReaderWorkspace'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

const routePlaceholder = { render: () => null }

/** Only the bookshelf still uses a Vue host. Document routes load their React views directly. */
export async function mountReaderContent(host: HTMLElement, { account, navigation, route }: ReactRouteServices,
  workspace: ReaderWorkspaceController, signal: AbortSignal) {
  const resolver = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/reader', name: 'ReaderWorkspace', component: routePlaceholder, meta: { defaultUi: 1, supportsContentOnly: true } },
      { path: '/notes/library', name: 'PdfDocumentLibrary', component: routePlaceholder, meta: { supportsContentOnly: true } },
    ],
  })
  const syncRoute = (fullPath: string) => resolver.replace(fullPath)
  await syncRoute(route.fullPath)
  signal.throwIfAborted()
  const navigate = (action: 'push' | 'replace') => (target: RouteLocationRaw) => {
    const { fullPath } = resolver.resolve(target)
    if (fullPath !== resolver.currentRoute.value.fullPath) navigation[action](fullPath)
    return Promise.resolve()
  }
  const routeView = shallowReactive(Object.fromEntries(Object.keys(resolver.currentRoute.value).map(key => [key, undefined])))
  for (const key of Object.keys(routeView) as (keyof typeof resolver.currentRoute.value)[]) {
    Object.defineProperty(routeView, key, { get: () => resolver.currentRoute.value[key] })
  }

  const pinia = createPinia()
  const shelfTarget = shallowRef<HTMLElement | null>(null)
  const workspaceView = createReaderWorkspaceVueView(workspace)
  const reader = shallowRef(workspace.getSnapshot())
  const stopWorkspace = workspace.subscribe(() => { reader.value = workspace.getSnapshot() })
  const app = createApp({ render: () => h(ReaderDocumentHost, {
    target: shelfTarget.value, readerScope: reader.value.owner,
  }) })
  app.provide(accountSessionKey, account)
  app.provide(routerKey, { ...resolver, push: navigate('push'), replace: navigate('replace') })
  app.provide(routeLocationKey, routeView as unknown as typeof resolver.currentRoute.value)
  app.provide(readerWorkspaceKey, workspaceView)
  app.directive('context-menu', contextMenuDirective)
  app.use(pinia)
  app.mount(host)

  return {
    syncRoute,
    setTarget: (target: HTMLElement | null) => { shelfTarget.value = target },
    dispose() {
      app.unmount()
      stopWorkspace()
      workspaceView.dispose()
      disposePinia(pinia)
    },
  }
}

export type LegacyReaderContent = Awaited<ReturnType<typeof mountReaderContent>>
