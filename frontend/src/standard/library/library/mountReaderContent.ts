import { createPinia, disposePinia } from 'pinia'
import { computed, createApp, h, shallowReactive, shallowRef, watch } from 'vue'
import { createMemoryHistory, createRouter, routeLocationKey, routerKey, type RouteLocationRaw } from 'vue-router'
import { contextMenuDirective } from '@/directives/contextMenu'
import { libraryReaderTheme } from '@/features/reader/readerTheme'
import { dockWindowLayoutItems, executeDockWindowCommand } from '@/components/editor-workspace/workspaceMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import ReaderDocumentHost from './ReaderDocumentHost.vue'
import { bindReaderPresentation, readerPresentationKey } from './readerPresentation'
import { readerCentralViewContext, type ReaderSettingsMount } from './readerWorkspaceContext'
import type { ReaderContextMenuRequest } from './useReaderContextMenu'
import type { ReaderImmersion } from './readerImmersion'
import type { ReaderWorkspaceController } from './createReaderWorkspace'
import { createReaderWorkspaceVueView, readerWorkspaceKey } from './useReaderWorkspace'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

const routePlaceholder = { render: () => null }

/** Mount only the document, shelf and dock surfaces that still use Vue. */
export async function mountReaderContent(host: HTMLElement, { account, navigation, route }: ReactRouteServices,
  workspace: ReaderWorkspaceController, immersion: ReaderImmersion, signal: AbortSignal) {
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
  const mounted = shallowRef<ReadonlySet<string>>(new Set())
  const shelfTarget = shallowRef<HTMLElement | null>(null)
  const headerTarget = shallowRef<HTMLElement | null>(null)
  const settingsTarget = shallowRef<ReaderSettingsMount | null>(null)
  const contextMenu = shallowRef<ReaderContextMenuRequest | null>(null)
  const workspaceView = createReaderWorkspaceVueView(workspace)
  const reader = shallowRef(workspace.getSnapshot())
  const stopWorkspace = workspace.subscribe(() => { reader.value = workspace.getSnapshot() })
  const { presentation, stop } = bindReaderPresentation(immersion)
  const app = createApp({ render: () => h(ReaderDocumentHost, {
    mounted: mounted.value, target: shelfTarget.value,
    readerScope: reader.value.owner,
  }) })
  app.provide(accountSessionKey, account)
  app.provide(routerKey, { ...resolver, push: navigate('push'), replace: navigate('replace') })
  app.provide(routeLocationKey, routeView as unknown as typeof resolver.currentRoute.value)
  app.provide(readerPresentationKey, presentation)
  app.provide(readerWorkspaceKey, workspaceView)
  app.directive('context-menu', contextMenuDirective)
  app.use(pinia)
  app.provide(readerCentralViewContext, {
    shelfActive: computed(() => reader.value.shelfActive), target: shelfTarget, header: headerTarget,
    settings: settingsTarget, contextMenu,
  })
  const tabs = computed(() => reader.value.state.tabs)
  const snapshot = computed(() => ({
    tabs: tabs.value,
    active: reader.value.state.active,
    owner: reader.value.owner,
    shelfOpen: reader.value.shelfOpen,
    shelfActive: reader.value.shelfActive,
    settingsOpen: reader.value.settingsOpen,
    settingsActive: reader.value.settingsActive,
    header: headerTarget.value,
    settings: settingsTarget.value,
    contextMenu: contextMenu.value && { request: contextMenu.value, actions: contextMenu.value.readActions() },
    windowItems: dockWindowLayoutItems(workspace.dock.getSnapshot().layout),
    theme: libraryReaderTheme.value,
  }))
  app.mount(host)

  return {
    getSnapshot: () => snapshot.value,
    subscribe: (listener: () => void) => watch(snapshot, listener),
    resolve: (target: RouteLocationRaw) => resolver.resolve(target).href,
    syncRoute,
    setMounted: (keys: ReadonlySet<string>) => { mounted.value = keys },
    workspace,
    setTheme: (theme: typeof libraryReaderTheme.value) => { libraryReaderTheme.value = theme },
    closeContextMenu: () => { contextMenu.value = null },
    windowCommand: (id: string) => executeDockWindowCommand(workspace.dock, id),
    dispose() {
      app.unmount()
      stop()
      stopWorkspace()
      workspaceView.dispose()
      disposePinia(pinia)
    },
  }
}

export type ReaderContent = Awaited<ReturnType<typeof mountReaderContent>>
export type ReaderSnapshot = ReturnType<ReaderContent['getSnapshot']>
