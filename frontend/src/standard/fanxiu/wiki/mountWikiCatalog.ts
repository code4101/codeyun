import { createPinia, disposePinia } from 'pinia'
import { createApp, h } from 'vue'
import { createMemoryHistory, createRouter, type RouteLocationRaw } from 'vue-router'
import { ElLoading } from 'element-plus'
import { contextMenuDirective } from '@/directives/contextMenu'
import { accountSessionKey } from '@/store/userStore'
import type { ReactRouteServices } from '@/router/reactRoute'
import type { WikiCatalogActions, WikiCatalogSnapshot } from './wikiCatalogContract'
import WikiCatalog from './page.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export async function mountWikiCatalog(
  host: HTMLElement,
  account: ReactRouteServices['account'],
  navigation: ReactRouteServices['navigation'],
  initialPath: string,
  signal: AbortSignal,
  publish: (snapshot: WikiCatalogSnapshot, actions: WikiCatalogActions) => void,
) {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/:pathMatch(.*)*', component: { render: () => null } },
  ] })
  const replace = router.replace.bind(router)
  await replace(initialPath)
  signal.throwIfAborted()

  function forward(method: 'push' | 'replace', target: RouteLocationRaw) {
    const preserveHash = typeof target === 'object' && !('hash' in target)
    const destination = preserveHash ? { ...target, hash: router.currentRoute.value.hash } : target
    if (!signal.aborted) navigation[method](router.resolve(destination as RouteLocationRaw).fullPath)
    return Promise.resolve(undefined)
  }
  router.push = target => forward('push', target)
  router.replace = target => forward('replace', target)

  const pinia = createPinia()
  const app = createApp({ render: () => h(WikiCatalog, { signal, publish }) })
  app.use(pinia)
  app.use(router)
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return {
    setLocation: (path: string) => { if (!signal.aborted) void replace(path) },
    unmount: () => { app.unmount(); disposePinia(pinia) },
  }
}
