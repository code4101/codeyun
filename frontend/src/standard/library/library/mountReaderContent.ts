import { createPinia, disposePinia } from 'pinia'
import { computed, createApp, h, shallowReactive, shallowRef, watch } from 'vue'
import { createMemoryHistory, createRouter, routeLocationKey, routerKey, type RouteLocationRaw } from 'vue-router'
import { contextMenuDirective } from '@/directives/contextMenu'
import { libraryReaderTheme } from '@/features/reader/readerTheme'
import { dockWindowMenuItems, executeDockWindowCommand } from '@/components/editor-workspace/workspaceMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey, useUserStore } from '@/store/userStore'
import ReaderDocumentHost from './ReaderDocumentHost.vue'
import { readerPresentationKey } from './readerPresentation'
import { readerCentralViewContext, type ReaderSettingsMount } from './readerWorkspaceContext'
import type { ReaderContextMenuRequest } from './useReaderContextMenu'
import { readerTabKey } from './readerWorkspaceState'
import { createReaderImmersion } from './readerImmersion'
import { useReaderWorkspace } from './useReaderWorkspace'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

const routePlaceholder = { render: () => null }

/** Mount only the document, shelf and dock surfaces that still use Vue. */
export async function mountReaderContent(root: HTMLElement, host: HTMLElement, { account, navigation, route }: ReactRouteServices, signal: AbortSignal) {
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
  const immersion = createReaderImmersion(shallowRef(root))
  const app = createApp({ render: () => h(ReaderDocumentHost, {
    mounted: mounted.value, target: shelfTarget.value,
    readerScope: owner.value,
  }) })
  app.provide(accountSessionKey, account)
  app.provide(routerKey, { ...resolver, push: navigate('push'), replace: navigate('replace') })
  app.provide(routeLocationKey, routeView as unknown as typeof resolver.currentRoute.value)
  app.provide(readerPresentationKey, immersion)
  app.directive('context-menu', contextMenuDirective)
  app.use(pinia)
  const [workspace, user] = app.runWithContext(() => [useReaderWorkspace(pinia), useUserStore(pinia)] as const)
  const owner = computed(() => user.isAuthenticated ? user.user?.id ?? 'pending' : 'guest')
  app.provide(readerCentralViewContext, {
    shelfActive: computed(() => workspace.shelfActive), target: shelfTarget, header: headerTarget,
    settings: settingsTarget, contextMenu,
  })
  const tabs = computed(() => workspace.state.tabs.map(tab => ({ ...tab })))
  const snapshot = computed(() => ({
    tabs: tabs.value,
    active: workspace.state.active,
    owner: owner.value,
    ready: workspace.ready,
    shelfOpen: workspace.shelfOpen,
    shelfActive: workspace.shelfActive,
    settingsOpen: workspace.settingsOpen,
    settingsActive: workspace.settingsActive,
    header: headerTarget.value,
    settings: settingsTarget.value,
    contextMenu: contextMenu.value && { request: contextMenu.value, actions: contextMenu.value.readActions() },
    windowItems: dockWindowMenuItems(workspace.dock),
    theme: libraryReaderTheme.value,
    immersive: immersion.active.value,
    controlsExpanded: immersion.controlsExpanded.value,
    pageLayout: immersion.layout.value,
    status: immersion.status.value,
    turn: immersion.turn.value,
  }))
  function wheel(event: WheelEvent) {
    const kind = workspace.state.tabs.find(tab => readerTabKey(tab) === workspace.state.active)?.kind
    if (kind === 'pdf' || kind === 'ebook') immersion.wheel(event)
  }
  app.mount(host)
  immersion.mount()
  root.addEventListener('wheel', wheel, { capture: true, passive: false })
  root.addEventListener('pointerdown', immersion.dismiss, true)

  return {
    getSnapshot: () => snapshot.value,
    subscribe: (listener: () => void) => watch(snapshot, listener),
    resolve: (target: RouteLocationRaw) => resolver.resolve(target).href,
    syncRoute,
    setMounted: (keys: ReadonlySet<string>) => { mounted.value = keys },
    workspace,
    immersion,
    setTheme: (theme: typeof libraryReaderTheme.value) => { libraryReaderTheme.value = theme },
    closeContextMenu: () => { contextMenu.value = null },
    windowCommand: (id: string) => executeDockWindowCommand(workspace.dock, id),
    dispose() {
      root.removeEventListener('wheel', wheel, true)
      root.removeEventListener('pointerdown', immersion.dismiss, true)
      app.unmount()
      immersion.dispose()
      disposePinia(pinia)
    },
  }
}

export type ReaderContent = Awaited<ReturnType<typeof mountReaderContent>>
export type ReaderSnapshot = ReturnType<ReaderContent['getSnapshot']>
